"""What the `wait_for` tool waits on (`ask_server.py`): a path appearing, a pid exiting, or a
line turning up in a log, which a failure line also ends, and either of those with the pid
doing the work (`Worker`; a log `start` opened has its job's without asking). A log nothing
is known to be writing ends the wait after a grace (`Unwritten`). Each target answers two things: `check()`, the text of what
happened or None, and `state()`, how it stands when the wait ends without that."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

from . import procs

READ_BYTES = 1 << 20        # a log is read in steps of this, from where the last check stopped
TAIL_CHARS = 200            # the last line a timed-out wait quotes
TAIL_LINES = 5              # a log's last lines, quoted when its job ended without the line
MISSING_SECONDS = 45.0      # a log not there this long, with no known writer: under one default `every`
# Failure lines, not every "error" (a passing `test ..._is_an_error_not_a_panic ... ok`
# is no failure): a panic, a line starting `error`, `error:` or
# `error[E…]:`, an `XxxError` name, `FAILED`, a line starting `ERROR`, a Python traceback.
FAIL_DEFAULT = (r"\bpanicked\b|^\s*(?i:error)\b|(?<![\w])(?i:error)(?:\[\w+\])?:|\b[A-Z]\w*Error\b"
                r"|\bFAILED\b|^\s*ERROR\b|^Traceback \(most recent call last\)")
FAIL_MARK = "has a failure line"
ADVICE = (" If that line is harmless, call again with a narrower `fail` (\"\" for none): lines already in the log "
          "count, so the same call stops on it again.")
ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")     # color codes, titles, links
# MSVC's helpers outlive a build by minutes: telemetry, and the PDB server kept for the next one.
HELPERS = {"vctip.exe", "mspdbsrv.exe"}
IDLE_SECONDS = 45.0         # under one default `every`, so the second look at an idle leftover ends the wait
IDLE_CPU = 0.1              # CPU seconds in that time that still count as idle


def advice(hit: str) -> str:
    return ADVICE if FAIL_MARK in hit else ""


class PathTarget:
    def __init__(self, path: Path):
        self.path = path

    def check(self) -> str | None:
        return f"{self.path} exists" if self.path.exists() else None

    def state(self) -> str:
        return f"{self.path} does not exist yet"


class PidTarget:
    """`group`: the `start` that made this pid (`procs.spawn_detached(group=True)`). Its job
    has ended once the pid has exited and nothing left of its group works for it: a wrapper
    can exit while its real work runs on, but a build tool's helper (`HELPERS`), or processes
    that together did nothing for `IDLE_SECONDS`, hold no wait."""

    def __init__(self, pid: int, group: procs.Detached | None = None):
        self.pid, self.group = pid, group
        self.created = group.create_time if group else procs.create_time(pid)   # a reused pid is not it
        self._still: tuple[dict, float] | None = None       # what was left when it last did something, and when

    def check(self) -> str | None:
        if procs.alive(self.pid, self.created):
            return None
        left = procs.group_pids(self.group) if self.group else set()
        working = {p for p in left if procs.name(p).lower() not in HELPERS}
        if working and not self._idle(working):
            return None
        return self._ended(left)

    def _idle(self, pids: set[int]) -> bool:
        work, at = procs.work_done(pids), time.monotonic()
        if self._still is None or self._still[0].keys() != work.keys() or any(
                cpu - self._still[0][p][0] > IDLE_CPU or io != self._still[0][p][1] for p, (cpu, io) in work.items()):
            self._still = (work, at)
            return False
        return at - self._still[1] >= IDLE_SECONDS

    def _ended(self, left: set[int]) -> str:
        code = procs.exit_code(self.group) if self.group else None
        out = f"pid {self.pid} has exited" + (f" with code {code}" if code is not None else "")
        if not self.group:
            return out
        if not left:
            return f"{out}, and nothing it started still runs"
        return f"{out}; it left {self._names(left)}, idle, which `stop` ends"

    @staticmethod
    def _names(pids: set[int]) -> str:
        return ", ".join(sorted({procs.name(p) for p in pids}))

    def state(self) -> str:
        if procs.alive(self.pid, self.created):
            return f"pid {self.pid} is still running"
        if self.group and (left := procs.group_pids(self.group)):
            return (f"pid {self.pid} has exited but {len(left)} process(es) it started still run "
                    f"({self._names(left)}); `stop` ends them")
        return self._ended(set())


class LogTarget:
    def __init__(self, path: Path, pattern: re.Pattern, fail: re.Pattern | None = None, start: int = 0):
        self.path, self.pattern, self.fail = path, pattern, fail
        self.offset = start             # bytes read so far; by default earlier lines count, so
        self.partial = b""              # a line written before the call is still found
        self.last = ""

    @property
    def consumed(self) -> int:
        """Bytes through the last line looked at: where a `fresh` call on this log starts."""
        return self.offset - len(self.partial)

    def check(self) -> str | None:
        try:
            with open(self.path, "rb") as fh:
                if os.fstat(fh.fileno()).st_size < self.offset:     # truncated: a relaunch rewrote it
                    self.offset, self.partial = 0, b""
                fh.seek(self.offset)
                while chunk := fh.read(READ_BYTES):
                    base = self.consumed
                    self.offset += len(chunk)
                    *lines, self.partial = (self.partial + chunk).split(b"\n")
                    for raw in lines:
                        base += len(raw) + 1
                        if hit := self._match(raw):
                            self.offset, self.partial = base, b""   # lines after it are unread
                            return hit
        except OSError:
            return None
        if hit := self._match(self.partial):    # a last line with no newline yet
            self.partial = b""
        return hit

    def _match(self, raw: bytes) -> str | None:
        # NULs and a BOM's bad bytes: a UTF-16 log, as a shell redirect can write on Windows.
        line = ANSI.sub("", raw.decode("utf-8", errors="ignore").replace("\x00", "")).rstrip()
        self.last = line or self.last
        if self.pattern.search(line):
            return f"{self.path} has the line: {line[:TAIL_CHARS * 2]}"
        if self.fail and self.fail.search(line):
            return f"{self.path} {FAIL_MARK}: {line[:TAIL_CHARS * 2]}"
        return None

    def state(self) -> str:
        if not self.offset:
            return f"{self.path} has nothing yet, and no line matches"
        try:
            age = f", last written {round(time.time() - self.path.stat().st_mtime)}s ago"
        except OSError:
            age = ""
        return f"no line matches in {self.path} yet ({self.offset:,} bytes{age}; last line: {self.last[-TAIL_CHARS:]})"

    def unmatched(self) -> str:
        """How the log stands once its job has ended: `line` never came, and the last lines."""
        try:
            with open(self.path, "rb") as fh:
                size = fh.seek(0, os.SEEK_END)
                fh.seek(max(0, size - 4096))
                text = fh.read().decode("utf-8", errors="ignore").replace("\x00", "")
            age = round(time.time() - self.path.stat().st_mtime)
        except OSError:
            return f"{self.path} does not exist, so no line matches `line`"
        tail = [ln[:TAIL_CHARS] for raw in text.splitlines() if (ln := ANSI.sub("", raw).rstrip())][-TAIL_LINES:]
        if not tail:
            return f"no line matches `line`: {self.path} is empty"
        return (f"no line matches `line` in {self.path} ({size:,} bytes, last written {age}s ago). Its last lines:\n  "
                + "\n  ".join(tail) + "\n")


class Worker:
    """A path or log target with the process that should produce it: its exit ends the wait.
    `found`: conductor knew it, as the job `start` made for the log; the caller gave no `pid`."""

    def __init__(self, target, pid: PidTarget, found: bool = False):
        self.target, self.pid, self.found = target, pid, found

    def check(self) -> str | None:
        if hit := self.target.check():
            return hit
        if gone := self.pid.check():
            # It may have written the line between the two looks.
            how = self.target.unmatched() if isinstance(self.target, LogTarget) else self.target.state()
            return self.target.check() or f"{'The job writing this log ended: ' if self.found else ''}{gone}, and {how}"
        return None

    def state(self) -> str:
        return f"{self.target.state()}; {self.pid.state()}"


class Unwritten:
    """A log target whose file may never come: `writer()` says whether anything known may still
    write it. Missing for `MISSING_SECONDS` with no writer ends the wait; a log that exists
    never does, however quiet (a shell job may just be slow)."""

    def __init__(self, target: LogTarget, writer):
        self.target, self.writer = target, writer
        self._missing: float | None = None

    def check(self) -> str | None:
        if hit := self.target.check():
            return hit
        if self.target.path.exists():
            self._missing = None
            return None
        at = time.monotonic()
        self._missing = at if self._missing is None else self._missing
        if at - self._missing < MISSING_SECONDS or self.writer() or self.target.path.exists():
            return None
        return (f"{self.target.path} does not exist, and nothing is known to be writing it: no running `start` job or "
                f"subagent, and no background command that names it. Check that its job started (a refused call starts "
                f"nothing) and that the path is right; if a process will write it later, give that `pid` too")

    def state(self) -> str:
        return self.target.state()


class AgentTarget:
    """`agent` alone: only the named subagent (or `any`) finishing ends the wait; the
    server watches the SubagentStop record (`talk.subagents_done`, `named`)."""

    def __init__(self, agent: str):
        self.agent = agent

    def check(self) -> str | None:
        return None

    def state(self) -> str:
        return f"subagent {self.agent} has not finished" if self.agent != "any" else "no subagent has finished"


def named(agent: str | None, rec: dict) -> bool:
    """Is the SubagentStop record `rec` the subagent `agent` names (its id, or a prefix of six
    or more characters either way round; `any`: every one)?"""
    if not agent:
        return False
    if agent == "any":
        return True
    got = str(rec.get("agent_id") or "")
    return bool(got) and (got == agent or (min(len(got), len(agent)) >= 6 and (got.startswith(agent) or agent.startswith(got))))


def _pid(value, groups: dict | None = None) -> tuple[PidTarget | None, str | None]:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None, "`pid` must be a positive whole number"
    return PidTarget(value, (groups or {}).get(value)), None


def log_of(target) -> LogTarget | None:
    target = target.target if isinstance(target, (Worker, Unwritten)) else target
    return target if isinstance(target, LogTarget) else None


def fresh_start(path: Path, read: dict[Path, int]) -> int:
    """Where a `fresh` wait on `path` starts: after the lines an earlier wait on it read
    (`read`), else at its end now; from the top when it has shrunk since (rewritten)."""
    try:
        size = path.stat().st_size
    except OSError:
        return 0
    done = read.get(path)
    return size if done is None else done if done <= size else 0


def target(args: dict, cwd: Path, read: dict[Path, int] | None = None, groups: dict | None = None):
    """The target `wait_for`'s arguments name, and None; or None and what is wrong with them.
    `read`: per log, how far this session's earlier waits read it (for `fresh`); `groups`:
    pid → the `start` that made it (`PidTarget`)."""
    named = [k for k in ("path", "log") if args.get(k) not in (None, "")]
    worker = args.get("pid") not in (None, "")
    agent = args.get("agent")
    if agent is not None and (not isinstance(agent, str) or not agent.strip()):
        return None, "`agent` must be a subagent's id, or \"any\""
    if len(named) > 1 or not (named or worker or agent):
        return None, ("give one of `path` or `log`, or `pid` alone (a `pid` beside either is the process doing "
                      "the work), or `agent` alone")
    if agent and not (named or worker):
        return AgentTarget(agent.strip()), None
    pid, why = _pid(args["pid"], groups) if worker else (None, None)
    if why or not named:
        return pid, why
    value = args[named[0]]
    if not isinstance(value, str):
        return None, f"`{named[0]}` must be a string"
    path = cwd / value                  # an absolute `value` wins
    if named == ["path"]:
        return (Worker(PathTarget(path), pid) if pid else PathTarget(path)), None
    line, fail = args.get("line"), args.get("fail")
    if not isinstance(line, str) or not line:
        return None, "`log` needs `line`, the regular expression to wait for"
    if fail is not None and not isinstance(fail, str):
        return None, "`fail` must be a string"
    fresh = args.get("fresh", False)
    if not isinstance(fresh, bool):
        return None, "`fresh` must be true or false"
    start = fresh_start(path.resolve(), read or {}) if fresh else 0
    try:
        found = LogTarget(path, re.compile(line), re.compile(FAIL_DEFAULT) if fail is None
                          else re.compile(fail) if fail else None, start)
    except re.error as exc:
        return None, f"`line` or `fail` is not a regular expression: {exc}"
    return (Worker(found, pid) if pid else found), None
