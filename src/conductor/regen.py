"""Landing through conflicts in generated files (176, docs/worktrees.md, *Generated files*).

A repo's `regenerate` table names files a command rewrites from the code (helium-hustle's
golden constants: `scripts/set_golden.py` writes them into two test files). Two items that
each change what they pin conflict on those lines when the second rebases onto main, though
neither's work conflicts (helium-hustle 310 and 315 on Dec 9: a red and an emergency each,
which only re-ran the script). When every file a rebase stops on matches `files`:

1. `take_main`: each file gets main's side of every conflicting hunk and both sides' other
   changes (`git merge-file --ours` on the three index stages), so the item's own edits
   elsewhere in a mixed file (new tests beside the constants) stay.
2. `Job`: on a thread, `command` then `test` in the item's worktree (Git Bash, as an
   executor's Bash tool), output to `reports/<repo>__<item>.regen.log`, `minutes` at most.
3. `changed`: what they left changed must all match `files`; the daemon stages those and the
   conflicted ones and continues the rebase.

A failing command or test, a timeout, or a change outside `files` is a rebase conflict (red,
as before). Jobs live in the daemon only: a restart mid-job aborts the stopped rebase and
lands again from the branch, which stops and regenerates anew.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import git, globs, procs
from .util import clock, now


@dataclass
class Regenerate:
    """A repo's `regenerate` table."""
    files: list[str]             # globs of the generated files
    command: str                 # rewrites them from the tree
    test: str = ""               # the project's tests, run after the command
    minutes: float = 30.0        # command and test together; then the tree is killed

    def covers(self, path: str) -> bool:
        return any(globs.matches(path, g) for g in self.files)


def parse(where: str, table) -> Regenerate:
    """A `regenerate` table, checked; ValueError names what is wrong."""
    if not isinstance(table, dict):
        raise ValueError(f"{where} must be a table {{ files = [...], command = \"...\", test = \"...\" }}")
    if unknown := set(table) - {"files", "command", "test", "minutes"}:
        raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
    files = table.get("files")
    if isinstance(files, str):
        files = [files]
    if not isinstance(files, list) or not files or not all(isinstance(f, str) and f for f in files):
        raise ValueError(f"{where}.files must be a list of globs")
    files = [f.replace("\\", "/").lstrip("/") for f in files]
    for f in files:
        if globs.invalid(f):
            raise ValueError(f"{where}.files: {f!r} must be a relative glob inside the repo")
    command, test = table.get("command"), table.get("test", "")
    if not isinstance(command, str) or not command.strip():
        raise ValueError(f"{where}.command must be a shell command string")
    if not isinstance(test, str):
        raise ValueError(f"{where}.test must be a shell command string")
    try:
        minutes = float(table.get("minutes", 30))
        if minutes <= 0:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError(f"{where}.minutes must be a positive number") from None
    return Regenerate(files, command.strip(), test.strip(), minutes)


def take_main(path: Path, files: list[str]) -> str | None:
    """Resolve each conflicted file to main's side of its conflicting hunks, keeping both
    sides' other changes; None, or why it could not (main deleted it)."""
    for f in files:
        out = git.run(path, "checkout-index", "--stage=all", "--temp", "-z", "--", f)
        names = out.split("\0")[0].split("\t")[0].split(" ")
        temps = [path / n for n in names if n != "."]
        try:
            if len(names) != 3:
                return f"{f}: unexpected index stages ({out.strip()[:100]})"
            base, ours, theirs = (None if n == "." else path / n for n in names)
            if ours is None:
                return f"{f}: main deleted it"
            if base is not None and theirs is not None:
                git.run(path, "merge-file", "--ours", "-q", str(ours), str(base), str(theirs), check=False)
            shutil.copyfile(ours, path / f)
        finally:
            for t in temps:
                t.unlink(missing_ok=True)
    return None


def changed(path: Path) -> list[str]:
    """Tracked paths whose work-tree copy differs from the index (conflicted ones included)."""
    return sorted({p for p in git.run(path, "diff", "--name-only", "-z").split("\0") if p})


@dataclass
class Job:
    """`command`, then `test`, in `cwd` on a thread; `result` once done: `{ok, step, exit, seconds}`."""
    spec: Regenerate
    cwd: Path
    log: Path
    result: dict | None = None
    started: float = field(default_factory=time.monotonic)

    def start(self) -> Job:
        self.log.parent.mkdir(parents=True, exist_ok=True)
        self.log.write_bytes(b"")
        threading.Thread(target=self._work, name=f"regen-{self.cwd.name}", daemon=True).start()
        return self

    @property
    def done(self) -> bool:
        return self.result is not None

    def _work(self) -> None:
        deadline = self.started + self.spec.minutes * 60
        result = {"ok": True}
        try:
            for step, command in (("command", self.spec.command), ("test", self.spec.test)):
                if not command:
                    continue
                code = self._run(command, deadline - time.monotonic())
                if code != 0:
                    result = {"ok": False, "step": step, "exit": code,
                              "timed_out": code is None}
                    break
        except Exception as exc:          # noqa: BLE001 - reported as a failure, never kills the daemon
            result = {"ok": False, "step": "start", "error": repr(exc)}
        result["seconds"] = round(time.monotonic() - self.started, 1)
        self.result = result

    def _run(self, command: str, left: float) -> int | None:
        kwargs: dict = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        argv = procs.shell_argv(command)
        with open(self.log, "ab") as out:
            out.write(f"$ {command}   # {clock(now())}\n".encode("utf-8"))
            out.flush()
            if left <= 0:
                return None
            p = subprocess.Popen(argv, shell=isinstance(argv, str), cwd=str(self.cwd), stdin=subprocess.DEVNULL,
                                 stdout=out, stderr=subprocess.STDOUT, env=procs.child_env(), **kwargs)
            try:
                code = p.wait(timeout=left)
            except subprocess.TimeoutExpired:
                procs.kill_tree(p.pid)
                code = None
            out.write(f"# exit {code if code is not None else 'TIMED OUT (killed)'}\n".encode("utf-8"))
        return code


def failure(spec: Regenerate, result: dict) -> str:
    """A failed job in a phrase, for the conflict's reason."""
    if result.get("error"):
        return f"it could not start ({result['error'][:200]})"
    what = f"`{spec.command}`" if result.get("step") == "command" else f"the tests (`{spec.test}`)"
    if result.get("timed_out"):
        return f"{what} ran past {spec.minutes:g} min"
    return f"{what} exited {result.get('exit')}"
