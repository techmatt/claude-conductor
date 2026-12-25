"""Thin wrappers over the git CLI."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

# git is a console program: started from a process with no console (the app, or a
# daemon the app started under pythonw), each call would open a console window.
NO_WINDOW: dict = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
# Never the caller's stdin. An MCP server's is its JSON-RPC pipe, and a git started from a
# call's thread while the main thread reads it blocks on Windows until a line arrives.
QUIET: dict = {"stdin": subprocess.DEVNULL, **NO_WINDOW}


class GitError(RuntimeError):
    pass


class IndexNotWritten(GitError):
    """A commit landed (HEAD moved) but git could not write the new index after it
    ("repository has been updated, but unable to write new_index file"). Not retried: the
    commit is done; the caller resyncs the index to HEAD."""


# Another process can hold `.git/index` (a `git status` refreshing it) as a commit renames
# its new index into place. These errors mean git could not take or replace the index, so
# it changed nothing it would not redo: tried again briefly.
INDEX_BUSY = ("index.lock", "unable to write new_index", "could not write new index",
              "unable to write new index",
              # A ref is busy the same way. On Windows any process
              # holding `refs/heads/main` open as git renames `main.lock` over it fails the commit
              # with "couldn't set 'refs/heads/main'"; another git holding the ref's lock says
              # "Unable to create '…/main.lock': File exists". Neither moved the ref.
              "couldn't set 'refs/", ".lock': file exists")
LANDED = "repository has been updated"
RETRY_DELAYS = (0.15, 0.3, 0.45)          # four tries, ~0.9 s in all
# Never write the index for a stat refresh (`git status` does, by default): conductor's own
# reads, and every child of conductor's (procs.child_env), so none races a commit.
ENV = {"GIT_EDITOR": "true", "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}


def index_busy(stderr: str) -> bool:
    low = stderr.lower()
    return any(s in low for s in INDEX_BUSY) and LANDED not in low


def run(repo: Path, *args: str, check: bool = True, input: bytes | None = None, retry: bool = True) -> str:
    # GIT_EDITOR: a rebase or merge must never wait on an editor nobody sees.
    # `retry=False`: a caller with its own retries (`worktrees._fast_forward`) tries once.
    for delay in (*RETRY_DELAYS, None) if retry else (None,):
        proc = subprocess.run(
            ["git", "-C", str(repo), *args], input=input, capture_output=True,
            env={**os.environ, **ENV}, **(NO_WINDOW if input is not None else QUIET),
        )
        err = proc.stderr.decode("utf-8", "replace").strip()
        if proc.returncode == 0 or delay is None or not index_busy(err):
            break
        time.sleep(delay)
    if check and proc.returncode != 0:
        cls = IndexNotWritten if LANDED in err.lower() else GitError
        raise cls(f"git {' '.join(args)}: {err}")
    return proc.stdout.decode("utf-8", "replace")


def _holds_git(path: Path) -> bool:
    """`path` is a checkout's own top folder, by what git itself looks for: a `.git` folder with
    HEAD, objects and refs, or a worktree's `.git` file whose folder has a HEAD."""
    dot = path / ".git"
    try:
        if dot.is_file():
            text = dot.read_text(encoding="utf-8")
            return text.startswith("gitdir: ") and (path / text[8:].strip() / "HEAD").is_file()
        return (dot / "HEAD").is_file() and (dot / "objects").is_dir() and (dot / "refs").is_dir()
    except (OSError, UnicodeDecodeError):
        return False


def is_repo(path: Path) -> bool:
    """Asked for every queue head on every tick, so git runs only where a look can't say yes."""
    return _holds_git(path) or path.is_dir() and subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--git-dir"], capture_output=True, **QUIET,
    ).returncode == 0


def head(repo: Path) -> str | None:
    out = run(repo, "rev-parse", "--verify", "-q", "HEAD", check=False).strip()
    return out or None


def symbolic_head(repo: Path) -> str | None:
    out = run(repo, "symbolic-ref", "-q", "HEAD", check=False).strip()
    return out or None


def toplevel(path: Path) -> Path | None:
    """The work tree `path` belongs to, or None outside one."""
    out = run(path, "rev-parse", "--show-toplevel", check=False).strip() if path.is_dir() else ""
    return Path(out).resolve() if out else None


def has_remote(repo: Path) -> bool | None:
    """Whether the repo has any git remote; None when it can't be asked (not a repo)."""
    proc = subprocess.run(["git", "-C", str(repo), "remote"], capture_output=True, **QUIET) \
        if repo.is_dir() else None
    return None if proc is None or proc.returncode != 0 else bool(proc.stdout.strip())


NO_REMOTE = "{repo} has no remote: create its GitHub repo"
# `push = false` leaves merged rounds on one machine, unseen.
PUSH_OFF = ("{repo} has `push = false`: its merged work reaches no remote. Unless that is deliberate, "
            "set `push = true` in conductor.toml (a request)")
# A control folder is expected to have a private remote.
CONTROL_NO_REMOTE = ("the control folder has no remote: in it, `gh repo create {name} --private "
                     "--source . --push`")
_REMOTE_TTL = 60.0
_remote_seen: dict[Path, tuple[float, bool | None]] = {}


def remote_missing(repos: dict[str, Path], ttl: float = _REMOTE_TTL) -> list[str]:
    """Names of repos with no git remote (a repo git can't read is left out). Each answer is
    kept `ttl` seconds: the app asks on every refresh."""
    at, out = time.monotonic(), []
    for name, path in repos.items():
        seen = _remote_seen.get(path)
        if seen is None or at - seen[0] >= ttl:
            seen = _remote_seen[path] = (at, has_remote(path))
        if seen[1] is False:
            out.append(name)
    return out


def refs(repo: Path) -> dict[str, str]:
    out = run(repo, "for-each-ref", "--format=%(refname) %(objectname)")
    return dict(line.split(" ", 1) for line in out.splitlines() if line)


def heads(repo: Path) -> tuple[str | None, str | None, dict[str, str]]:
    """(`symbolic_head`, `head`, `refs`), in one call unless HEAD is detached or unborn."""
    lines = run(repo, "for-each-ref", "--format=%(HEAD)%(refname) %(objectname)").splitlines()
    found = dict(line[1:].split(" ", 1) for line in lines if line)
    branch = next((line[1:].split(" ", 1)[0] for line in lines if line.startswith("*")), None)
    return (branch, found[branch], found) if branch else (symbolic_head(repo), head(repo), found)


def ls_files(repo: Path) -> list[str]:
    return [p for p in run(repo, "ls-files", "-z").split("\0") if p]


def write_tree(repo: Path) -> str | None:
    out = run(repo, "write-tree", check=False).strip()
    return out or None


def index_matches(repo: Path, tree: str) -> bool | None:
    """Does the index hold exactly `tree`'s content? Read-only (no lock, no refresh write):
    a stat-only rewrite of the index by another process is never a difference. None when git
    can't say."""
    proc = subprocess.run(["git", "-C", str(repo), "diff-index", "--cached", "--quiet", tree, "--"],
                          capture_output=True, env={**os.environ, **ENV}, **QUIET)
    return {0: True, 1: False}.get(proc.returncode)


def tracked_status(repo: Path) -> str:
    """Porcelain status of tracked files only (untracked files are not a change)."""
    return run(repo, "status", "--porcelain=v1", "--untracked-files=no")


def rev(repo: Path, ref: str) -> str | None:
    out = run(repo, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}", check=False).strip()
    return out or None


def is_ancestor(repo: Path, a: str, b: str) -> bool:
    return subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", a, b],
                          capture_output=True, **QUIET).returncode == 0


def changed_files(repo: Path, before: str, after: str) -> list[str]:
    """Files that differ between two commits (renames as delete + add)."""
    out = run(repo, "diff", "--name-only", "--no-renames", "-z", before, after)
    return [p for p in out.split("\0") if p]


def ignores(repo: Path, rel: str) -> bool:
    """Does git ignore `rel` in `repo` (its `.gitignore`s or `info/exclude`)?"""
    return subprocess.run(["git", "-C", str(repo), "check-ignore", "-q", rel],
                          capture_output=True, **QUIET).returncode == 0


ignored = ignores          # the name stays for its callers


def ignore_locally(repo: Path, folder: str, link: bool = False) -> bool:
    """Make sure git ignores `folder/` in `repo`: unless a rule already does, add it to the
    clone's `info/exclude` (never committed, shared by every worktree). True when added.
    `link`: `folder` is a link to a folder (a worktree's `shared` junction), which git sees
    as no folder, so the rule is `/<folder>`, no trailing slash."""
    if ignored(repo, folder if link else f"{folder}/x"):
        return False
    common = repo / run(repo, "rev-parse", "--git-common-dir").strip()   # relative in a main checkout
    exclude = common / "info" / "exclude"
    exclude.parent.mkdir(parents=True, exist_ok=True)
    text = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
    with exclude.open("a", encoding="utf-8", newline="\n") as f:
        f.write(("" if not text or text.endswith("\n") else "\n") + f"/{folder}{'' if link else '/'}\n")
    return True


def rebase_in_progress(worktree: Path) -> bool:
    gitdir = Path(run(worktree, "rev-parse", "--absolute-git-dir").strip())
    return (gitdir / "rebase-merge").exists() or (gitdir / "rebase-apply").exists()


def commits_between(repo: Path, before: str | None, after: str | None) -> list[tuple[str, str]]:
    return [(sha, subject) for sha, _, subject in commits_dated(repo, before, after)]


def commits_dated(repo: Path, before: str | None, after: str | None) -> list[tuple[str, str, str]]:
    """(sha, committer time in ISO form, subject), newest first, at most 50."""
    if not after or before == after:
        return []
    spec = [f"{before}..{after}"] if before else [after]
    out = run(repo, "log", "--format=%H %cI %s", "-n", "50", *spec, check=False)
    return [(*line.split(" ", 2), "")[:3] for line in out.splitlines() if line]
