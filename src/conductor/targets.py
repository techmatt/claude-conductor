"""Run targets: a project's long-running servers (`[run.<name>]` in conductor.toml),
started on request and opened in the default browser.

    .conductor/run-<name>.json    the process conductor started: pid, create_time, started
    .conductor/run-<name>.log     its stdout and stderr, appended (past 5 MB, moved to `.log.1` at a start)

One process per target. Something other than the target's own recorded process tree on its
port (another project's server, a stray) fails the request with `run_failed` naming it, and
nothing opens. A run request opens the URL at once when the target already answers;
otherwise it starts the process (unless the recorded one is still alive and just not
answering yet; one started from an older command is replaced, and so is one whose repo's HEAD
moved since it started: a merge changed the code it serves), and `poll` opens the URL once the ready URL answers — or logs
`run_failed` with the log's tail when the process dies or `ready_seconds` pass.

Tools (`[tools.<name>]`, the `tool:` signal, the app's Tools menu) run the same way through
`ToolRunner`, on `tool-<name>.json` and `.log`, at below-normal priority. Their events are
the same kinds with `tool: true`. `tool: <name> stop` stops one, and the daemon stops them all when it stops; its restart, or a
crash, leaves them to the next daemon, which finds them by their record.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from . import git, portblocks, procs
from .config import Config, RunTarget
from .util import stamp, write_text

LOG_TAIL_LINES = 20
PROBE_SECONDS = 1.0
FREE_SECONDS = 5.0
JOB_OK, JOB_FAILED = "conductor-job-ok", "conductor-job-failed"     # `job_command`'s last line


def head_of(cwd: Path) -> str | None:
    """HEAD of the repo `cwd` is in; None outside one."""
    try:
        return git.head(cwd) if Path(cwd).is_dir() and git.toplevel(cwd) else None
    except (git.GitError, OSError):
        return None


def state_path(cfg: Config, name: str, prefix: str = "run") -> Path:
    return cfg.state_dir / f"{prefix}-{name}.json"


def log_path(cfg: Config, name: str, prefix: str = "run") -> Path:
    return cfg.state_dir / f"{prefix}-{name}.log"


LOG_CAP = 5_000_000             # a run log past this moves to `<name>.log.1` at the next start


def rotate(log: Path) -> None:
    """Before a start: a log past `LOG_CAP` becomes `<log>.1`, over the one before. One a
    process still writes to can't move (Windows): it waits for a later start."""
    try:
        if log.stat().st_size > LOG_CAP:
            os.replace(log, log.with_name(log.name + ".1"))
    except OSError:
        pass


def answers(url: str, timeout: float = PROBE_SECONDS) -> bool:
    """Does anything answer HTTP at `url`? Any response counts, an error status too."""
    try:
        with urllib.request.urlopen(url, timeout=timeout):
            return True
    except urllib.error.HTTPError:
        return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def ports(cfg: Config) -> set[int]:
    """Every port a run target's or tool's URL names: never handed to an executor."""
    out = set()
    for t in (*cfg.targets.values(), *cfg.tools.values()):
        for url in (t.url, t.ready):
            try:
                if port := urllib.parse.urlsplit(url).port:
                    out.add(port)
            except ValueError:
                pass
    return out


def process(cfg: Config, name: str, prefix: str = "run") -> dict | None:
    """The recorded process of `name`, while it is alive."""
    try:
        rec = json.loads(state_path(cfg, name, prefix).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(rec, dict) and procs.alive(rec.get("pid"), rec.get("create_time")):
        return rec
    return None


def who(cfg: Config, pid: int) -> str:
    """Name the process holding a port: a run target or tool conductor started, in this project
    or another with a port block, else its process name and pid."""
    controls = [(cfg.control, cfg.project)] + [(c, p) for _, c, p in portblocks.held()
                                               if c.resolve() != cfg.control.resolve()]
    for control, project in controls:
        for f in sorted((control / ".conductor").glob("*-*.json")):
            kind, _, name = f.stem.partition("-")
            if kind not in ("run", "tool"):
                continue
            try:
                rec = json.loads(f.read_text(encoding="utf-8"))
                if pid in procs.tree(rec["pid"], rec.get("create_time")):
                    return f"{project}'s {'tool' if kind == 'tool' else 'run target'} {name} (pid {pid})"
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return f"{procs.name(pid)} (pid {pid}), which conductor did not start"


def taken(cfg: Config, t: RunTarget, prefix: str = "run") -> str | None:
    """Why `t` can't count as up or start: something other than its own recorded process tree
    listens on its ready URL's port. None when the port is free or ours, or not on this machine."""
    port = portblocks.local_port(t.ready)
    if port is None or not (pids := procs.listeners(port)):
        return None
    rec = process(cfg, t.name, prefix)
    mine = procs.tree(rec["pid"], rec.get("create_time")) if rec else set()
    if strangers := sorted(pids - mine):
        return f"port {port} is held by {who(cfg, strangers[0])}"
    return None


def job_command(command: list[str] | str) -> str:
    """A job's command through the shell, ending in a line that says how it exited: the
    detached launcher leaves no exit code to read. `( )`, `&&` and `||` mean the same in
    cmd.exe and sh."""
    if not isinstance(command, str):
        words = [procs.resolve(command[0]), *command[1:]]
        command = subprocess.list2cmdline(words) if procs.WINDOWS else shlex.join(words)
    return f"({command}) && echo {JOB_OK} || echo {JOB_FAILED}"


def job_outcome(log: Path, offset: int) -> str | None:
    """`ok` or `failed` from the marker `job_command` appends, in the log past `offset`."""
    try:
        with log.open("rb") as f:
            f.seek(offset)
            text = f.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    for line in reversed(text.splitlines()):
        if line.strip() == JOB_OK:
            return "ok"
        if line.strip() == JOB_FAILED:
            return "failed"
    return None


def status(cfg: Config, t: RunTarget, timeout: float = PROBE_SECONDS) -> str:
    """`up` (our process answers), `starting` (it is alive, not answering yet), `taken`
    (something else holds its port) or `down`. A job: `running` or `idle`, from its record
    alone (its URL is a site that answers whether or not anything runs)."""
    if t.job:
        return "running" if process(cfg, t.name) else "idle"
    if taken(cfg, t):
        return "taken"
    if answers(t.ready, timeout):
        return "up"
    return "starting" if process(cfg, t.name) else "down"


def tool_status(cfg: Config, name: str) -> str:
    """`running` or `down`, from the record alone: the app asks on every refresh, and a
    probe of a closed port costs its whole timeout there."""
    return "running" if process(cfg, name, "tool") else "down"


def log_tail(cfg: Config, name: str, lines: int = LOG_TAIL_LINES, prefix: str = "run") -> str:
    try:
        text = log_path(cfg, name, prefix).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return "\n".join(text.rstrip().splitlines()[-lines:])


@dataclass
class Pending:
    deadline: float
    started: float
    by: str | None
    offset: int = 0                 # a job's log size at its start: its exit marker comes after


class Runner:
    """Carries out run requests. The daemon calls `request` from a signal and `poll`
    every tick, so it never blocks waiting; the CLI calls `poll` until nothing is pending."""
    prefix = "run"
    below_normal = False
    fresh_code = True               # restarted when its repo's HEAD moved since it started

    def __init__(self, cfg: Config, log, opener=None):
        """`opener(url)` opens a URL; default: the default browser (`webbrowser.open`)."""
        self.cfg, self.log, self.opener = cfg, log, opener
        self.pending: dict[str, Pending] = {}

    @property
    def table(self) -> dict[str, RunTarget]:
        return self.cfg.targets

    def target(self, name: str) -> RunTarget:
        if name not in self.table:
            known = ", ".join(sorted(self.table)) or "none"
            raise ValueError(f"run: no target {name!r} in conductor.toml (targets: {known})")
        return self.table[name]

    def _by(self, by: str | None) -> dict:
        return {"by": by} if by else {}

    def _record(self, name: str) -> dict | None:
        return process(self.cfg, name, self.prefix)

    def _log_path(self, name: str) -> Path:
        return log_path(self.cfg, name, self.prefix)

    def request(self, name: str, by: str | None = None) -> None:
        t = self.target(name)
        if t.job:
            self._request_job(t, by)
            return
        if why := taken(self.cfg, t, self.prefix):
            self.pending.pop(name, None)
            self._failed(t, by, f"{why}; nothing was started or opened")
            return
        rec = self._record(name)
        if rec and (moved := self._moved(t, rec)):
            self._kill(name)                # a merge changed its code; it would serve the old
            self.log.append("run_stop", target=name, pid=rec["pid"], note=moved, **self._by(by))
            rec = None
            gone = time.monotonic() + FREE_SECONDS      # its port freed before the new one binds it
            while answers(t.ready, timeout=0.3) and time.monotonic() < gone:
                time.sleep(0.2)
        elif answers(t.ready):
            self.pending.pop(name, None)
            self._open(t, by)
            return
        if name in self.pending:
            return                          # already starting: the open follows when ready
        now = time.monotonic()
        if rec and "command" in rec and rec["command"] != t.command:
            self._kill(name)                # started under an older conductor.toml (a moved port): replaced
            self.log.append("run_stop", target=name, pid=rec["pid"],
                            note="its command changed in conductor.toml; starting the new one", **self._by(by))
            rec = None
        if rec:
            note = f"pid {rec['pid']} is alive but not answering yet; waiting for it"
            self.log.append("run_start", paths=[self.cfg.rel(self._log_path(name))], target=name,
                            pid=rec["pid"], reused=True, note=note, **self._by(by))
        else:
            command = t.command if isinstance(t.command, str) else [procs.resolve(t.command[0]), *t.command[1:]]
            log = self._log_path(name)
            rotate(log)
            try:
                p = procs.spawn_detached(command, t.cwd, log, below_normal=self.below_normal)
            except OSError as exc:
                self._failed(t, by, f"could not start: {exc}")
                return
            write_text(state_path(self.cfg, name, self.prefix), json.dumps({
                "pid": p.pid, "create_time": procs.create_time(p.pid), "started": stamp(),
                "command": t.command, "cwd": str(t.cwd), "head": head_of(t.cwd) if self.fresh_code else None}))
            self.log.append("run_start", paths=[self.cfg.rel(log)], target=name, pid=p.pid,
                            command=t.command, cwd=str(t.cwd), **self._by(by))
        self.pending[name] = Pending(now + t.ready_seconds, now, by)

    def _request_job(self, t: RunTarget, by: str | None) -> None:
        """A job runs its command once; its URL opens when the command succeeds. One still
        running is waited on, never restarted: a merge or an edited command does not cut a
        deploy short."""
        name, log, now = t.name, self._log_path(t.name), time.monotonic()
        offset = log.stat().st_size if log.exists() else 0
        if rec := self._record(name):
            self.log.append("run_start", paths=[self.cfg.rel(log)], target=name, pid=rec["pid"], reused=True,
                            note=f"pid {rec['pid']} is still running"
                                 + ("; its URL opens when it succeeds" if t.url else ""),
                            **self._by(by))
            self.pending.setdefault(name, Pending(now + t.ready_seconds, now, by, offset))
            return
        rotate(log)
        offset = log.stat().st_size if log.exists() else 0
        try:
            p = procs.spawn_detached(job_command(t.command), t.cwd, log, below_normal=self.below_normal)
        except OSError as exc:
            self._failed(t, by, f"could not start: {exc}")
            return
        write_text(state_path(self.cfg, name, self.prefix), json.dumps({
            "pid": p.pid, "create_time": procs.create_time(p.pid), "started": stamp(),
            "command": t.command, "cwd": str(t.cwd), "head": None, "job": True}))
        self.log.append("run_start", paths=[self.cfg.rel(log)], target=name, pid=p.pid,
                        command=t.command, cwd=str(t.cwd), job=True, **self._by(by))
        self.pending[name] = Pending(now + t.ready_seconds, now, by, offset)

    def _poll_job(self, t: RunTarget, p: Pending) -> None:
        name = t.name
        if self._record(name) is not None:
            if time.monotonic() > p.deadline:
                self.pending.pop(name)
                self._failed(t, p.by, f"still running after ready_seconds ({t.ready_seconds:g}); "
                                      "the process is left running")
            return
        self.pending.pop(name)
        state_path(self.cfg, name, self.prefix).unlink(missing_ok=True)
        outcome = job_outcome(self._log_path(name), p.offset)
        if outcome == "ok":
            self.log.append("run_ready", target=name, waited_seconds=round(time.monotonic() - p.started, 1),
                            job=True, **self._by(p.by))
            self._open(t, p.by)
        else:
            self._failed(t, p.by, "the command failed (a non-zero exit); nothing was opened" if outcome
                         else "the process ended without finishing (killed?); nothing was opened")

    def _moved(self, t: RunTarget, rec: dict) -> str | None:
        """Why a live target is stale: its repo's HEAD is not the one it started on."""
        if not self.fresh_code or not (was := rec.get("head")) or not (now := head_of(t.cwd)) or now == was:
            return None
        return f"its repo moved from {was[:9]} to {now[:9]} since it started (a merge): restarting on the new code"

    def stop(self, name: str, by: str | None = None) -> None:
        self.target(name)
        rec = self._kill(name)
        self.log.append("run_stop", target=name, pid=rec["pid"] if rec else None,
                        note="" if rec else "it was not running (nothing conductor started is alive)",
                        **self._by(by))

    def _kill(self, name: str) -> dict | None:
        self.pending.pop(name, None)
        rec = self._record(name)
        if rec:
            procs.kill_tree(rec["pid"])
        state_path(self.cfg, name, self.prefix).unlink(missing_ok=True)
        return rec

    def poll(self) -> None:
        for name, p in list(self.pending.items()):
            t = self.table.get(name)
            if t is None:                   # dropped from conductor.toml meanwhile
                self.pending.pop(name)
                continue
            if t.job:
                self._poll_job(t, p)
            elif why := taken(self.cfg, t, self.prefix):
                self.pending.pop(name)
                self._failed(t, p.by, f"{why}; nothing was opened (conductor's own process, if alive, is left running)")
            elif answers(t.ready):
                self.pending.pop(name)
                waited = round(time.monotonic() - p.started, 1)
                self.log.append("run_ready", target=name, waited_seconds=waited, **self._by(p.by))
                self._open(t, p.by)
            elif self._record(name) is None:
                self.pending.pop(name)
                self._failed(t, p.by, f"the process exited before {t.ready} answered")
            elif time.monotonic() > p.deadline:
                self.pending.pop(name)
                self._failed(t, p.by, f"{t.ready} did not answer within ready_seconds ({t.ready_seconds:g}); "
                                      "the process is left running")

    def _failed(self, t: RunTarget, by: str | None, error: str) -> None:
        self.log.append("run_failed", paths=[self.cfg.rel(self._log_path(t.name))], target=t.name,
                        error=error, log_tail=log_tail(self.cfg, t.name, prefix=self.prefix), **self._by(by))

    def _open(self, t: RunTarget, by: str | None) -> None:
        if not t.url:                       # a job without a url: its run_ready is the whole outcome
            return
        try:
            ok = (self.opener or webbrowser.open)(t.url)
        except Exception as exc:            # noqa: BLE001 - a browser problem is an event, not a crash
            self.log.append("run_failed", target=t.name, error=f"opening {t.url} failed: {exc!r}", **self._by(by))
            return
        self.log.append("run_open", target=t.name, url=t.url, opened=ok is not False, **self._by(by))


class ToolRunner(Runner):
    """A project's tools: a `Runner` below normal priority, gone when the daemon stops."""
    prefix = "tool"
    below_normal = True
    fresh_code = False              # a tool may run in the control folder, which moves every request

    @property
    def table(self) -> dict[str, RunTarget]:
        return self.cfg.tools

    def target(self, name: str) -> RunTarget:
        if name not in self.table:
            known = ", ".join(sorted(self.table)) or "none"
            raise ValueError(f"tool: no tool {name!r} in conductor.toml (tools: {known})")
        return self.table[name]

    def _by(self, by: str | None) -> dict:
        return {**super()._by(by), "tool": True}

    def stop_all(self) -> None:
        """Every tool with a live record, one dropped from conductor.toml since included."""
        for f in sorted(self.cfg.state_dir.glob(f"{self.prefix}-*.json")):
            name = f.stem.removeprefix(f"{self.prefix}-")
            if rec := self._kill(name):
                self.log.append("run_stop", target=name, pid=rec["pid"], note="stopped with the daemon",
                                **self._by(None))
