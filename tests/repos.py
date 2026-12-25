"""Git repos for tests, made with as few git calls as can be: each costs ~30ms on Windows, and
more on a loaded box. Shared by this folder's conftest and the remote workers' one."""

import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


def init_repo(path: Path, files: dict[str, str]) -> None:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main", "--template=")    # no sample hooks: these folders are copied
    # Appended, not two `git config` calls.
    with open(path / ".git" / "config", "a", encoding="utf-8", newline="\n") as fh:
        fh.write("[user]\n\tname = test\n\temail = test@example.com\n")
    for name, text in files.items():
        (path / name).write_text(text, encoding="utf-8", newline="\n")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "init")


def copy_repo(templates: Path, path: Path, files: dict[str, str]) -> None:
    """`init_repo`, but the same `files` a second time are a copy of the first repo, kept in
    `templates` (a folder of the test process's own)."""
    made = templates / f"{hash(tuple(files.items())) & 0xffffffffffff:x}"
    if not made.is_dir():
        init_repo(made, files)
    shutil.copytree(made, path, dirs_exist_ok=True)


ANSWERS: dict[tuple, subprocess.CompletedProcess] = {}


@contextmanager
def replayed_git(root: Path, same: str = ""):
    """A fresh daemon's first startup only reads git, and its repos are copies of a template: the
    first such startup of a test process asks git (~10 calls), every later one gets the same
    answers. `same` names the template. An answer that names its folder is never kept."""
    real = subprocess.run

    def run(args, **kw):
        if args[0] != "git" or kw.get("input") is not None:
            return real(args, **kw)
        key = (same, kw.get("text", False), *(str(a).replace(str(root), "<root>") for a in args))
        if key not in ANSWERS:
            done = real(args, **kw)
            if root.name in str(done.stdout):
                return done
            ANSWERS[key] = done
        return ANSWERS[key]

    subprocess.run = run
    try:
        yield
    finally:
        subprocess.run = real
