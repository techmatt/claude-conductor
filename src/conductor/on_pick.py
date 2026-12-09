"""A picker's `on_pick` command (174, docs/read-picks.md): a manifest may name one shell
command, run in the repo's main checkout after each save, read-only, its output shown with
the picks (`read picks`). Fractal-wallpapers 139 was a blind test whose answer was one script
on the saved choices; the planner could run neither it nor read its key file, so it took
item 141.

- `{choices}` in the command is the saved choices file's absolute path (also the
  `CONDUCTOR_CHOICES` variable). It runs through Git Bash as an executor's Bash tool would.
- It never runs beside what it could disturb: while an item runs in the repo's main checkout
  (`worktrees = false`) or a merge or `land:` holds it, it waits (its output file says so),
  and no merge starts in the repo while it runs (`MergeMixin`). Items in worktrees go on.
- `TIMEOUT` seconds, then its process tree is killed. A failure, a timeout or a wait shows in
  its output file; the picks are saved before it starts and never wait for it.
- A re-save runs it again and replaces the output; a save while it runs queues one more run.
- Pending runs live in the daemon only: a daemon restart drops one not started (the picks stand).

Its output is `picks/<name>.on_pick.txt` (git-ignored, as `picks/` is): a head line, then
what it printed, the first `MAX_OUTPUT` bytes.
"""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import procs
from .util import clock, now, read_text, write_text

TIMEOUT = 120.0
MAX_OUTPUT = 6000
SUFFIX = ".on_pick.txt"


def output_path(control: Path, name: str) -> Path:
    return Path(control) / "picks" / f"{name}{SUFFIX}"


def read_output(control: Path, name: str) -> str | None:
    try:
        return read_text(output_path(control, name))
    except (OSError, UnicodeDecodeError):
        return None


def state(output: str) -> str:
    """An output file's state in a word or two, from its head line: `ran`, `FAILED`, `TIMED OUT`,
    `waiting`, `running`."""
    head = output.split("\n", 1)[0]
    for word, said in (("TIMED OUT", "TIMED OUT"), ("could not start", "FAILED"), ("(FAILED)", "FAILED"),
                       ("` failed:", "FAILED"), ("` waiting since", "waiting"), ("` running since", "running")):
        if word in head:
            return said
    return "ran"


def command_line(command: str, choices: Path) -> str:
    """`command` with `{choices}` filled in (`/` separators; quoted only when it holds a space)."""
    path = choices.resolve().as_posix()
    return command.replace("{choices}", f'"{path}"' if " " in path else path)


@dataclass
class Job:
    name: str
    repo: str
    command: str
    item: str | None


def run(control: Path, repo_root: Path, job: Job, timeout: float = TIMEOUT) -> dict:
    """Run one command to the end (on a worker thread); write its output file; the event detail."""
    choices = Path(control) / "picks" / f"{job.name}.choices.json"
    line = command_line(job.command, choices)
    started, t0 = now(), time.monotonic()
    env = {**procs.child_env(), "CONDUCTOR_CHOICES": str(choices.resolve())}
    kwargs: dict = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    out, code, timed_out, error = b"", None, False, None
    argv = procs.shell_argv(line)
    try:
        p = subprocess.Popen(argv, shell=isinstance(argv, str),
                             cwd=str(repo_root), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, env=env, **kwargs)
        try:
            out, _ = p.communicate(timeout=timeout)
            code = p.returncode
        except subprocess.TimeoutExpired:
            procs.kill_tree(p.pid)
            timed_out = True
            try:
                out, _ = p.communicate(timeout=10)
            except (subprocess.TimeoutExpired, ValueError):
                out = b""
    except OSError as exc:
        error = f"could not start: {exc}"
    secs = time.monotonic() - t0
    text = (out or b"").decode("utf-8", "replace").replace("\r\n", "\n")
    cut = len(text.encode("utf-8")) > MAX_OUTPUT
    if cut:
        text = text.encode("utf-8")[:MAX_OUTPUT].decode("utf-8", "ignore") + "\n…(cut: the first 6000 bytes)"
    if error:
        how = error
    elif timed_out:
        how = f"TIMED OUT after {timeout:g}s (killed)"
    else:
        how = f"exit {code}" + ("" if code == 0 else " (FAILED)")
    head = f"on_pick `{job.command}` ran {clock(started)} in {repo_root.name}: {how}, {secs:.1f}s"
    write_text(output_path(control, job.name), f"{head}\n\n{text.rstrip() or '(no output)'}\n")
    return {"name": job.name, "repo": job.repo, "command": job.command, "exit": code, "timed_out": timed_out,
            "error": error, "seconds": round(secs, 1), "lines": len(text.splitlines()), "cut": cut}


class Runner:
    """The daemon's on_pick commands: `saved(event)` queues one, `poll(busy)` starts what may
    start (`busy(repo)`: why the main checkout is in use, or None) and returns the finished
    ones' event details. One runs per repo at a time; each on its own thread."""

    def __init__(self, control: Path, repos: dict[str, Path], timeout: float = TIMEOUT):
        self.control, self.repos, self.timeout = Path(control), repos, timeout
        self.pending: dict[str, Job] = {}           # name → the next run (a re-save replaces it)
        self.running: dict[str, Job] = {}           # repo → the job running there
        self.waiting: dict[str, str] = {}           # name → the reason written to its output
        self.done: queue.SimpleQueue = queue.SimpleQueue()

    def saved(self, detail: dict, item: str | None) -> None:
        command, name = detail.get("on_pick"), detail.get("name")
        repo = str(detail.get("manifest") or "").partition("/")[0]
        if isinstance(command, str) and command.strip() and isinstance(name, str) and repo in self.repos:
            self.pending[name] = Job(name, repo, command.strip(), item)
            self.waiting.pop(name, None)

    def busy_repo(self, repo: str) -> bool:
        return repo in self.running

    def poll(self, busy: Callable[[str], str | None]) -> list[dict]:
        for name, job in list(self.pending.items()):
            if job.repo in self.running or any(j.name == name for j in self.running.values()):
                continue
            if why := busy(job.repo):
                if self.waiting.get(name) != why:
                    self.waiting[name] = why
                    write_text(output_path(self.control, name),
                               f"on_pick `{job.command}` waiting since {clock(now())}: {why}; it runs once that ends\n")
                continue
            del self.pending[name]
            self.waiting.pop(name, None)
            self.running[job.repo] = job
            write_text(output_path(self.control, name), f"on_pick `{job.command}` running since {clock(now())}\n")
            threading.Thread(target=self._work, args=(job,), name=f"on_pick-{name}", daemon=True).start()
        out = []
        while True:
            try:
                job, detail = self.done.get_nowait()
            except queue.Empty:
                return out
            self.running.pop(job.repo, None)
            out.append({**detail, "item": job.item})

    def _work(self, job: Job) -> None:
        try:
            detail = run(self.control, self.repos[job.repo], job, self.timeout)
        except Exception as exc:        # noqa: BLE001 - a broken run is reported, never kills the daemon
            detail = {"name": job.name, "repo": job.repo, "command": job.command, "error": repr(exc)}
            try:
                write_text(output_path(self.control, job.name), f"on_pick `{job.command}` failed: {exc!r}\n")
            except OSError:
                pass
        self.done.put((job, detail))
