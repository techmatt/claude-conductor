"""A daemon's abnormal end made visible, and a tick's optional checks kept from causing one.

A crash that released the lock as a clean stop does would leave no `daemon.json`: the app would
see a daemon stopped on purpose (no toast, no restart), the next start would log no `daemon_died`,
and running items would go on with no watches, hung-wait guard or kill backstop.

- **Optional checks** (`_optional`): an unexpected exception in one is a `warning` naming the check
  and the exception, once per (check, exception type), and the tick goes on. An OSError still takes
  `run_forever`'s recover-in-place path.
- **A crash keeps the lock** (`_release_crashed`): `daemon.json` stays, with `error` (the traceback's
  last line), `error_where` (its innermost frame) and `error_at`. The app reads that as a death and
  restarts it (`app/heartbeat.py`); the next start logs `daemon_died` with the error.
- **The next start says so**: `daemon_start` carries `previous_end` and `previous_error` when the run
  before ended without `daemon_stop`, and the new lock keeps them as `previous`, which `status`, the
  planner's status and the session digest show while that daemon lives (`state.abnormal_end`).
  A death with no recorded error (killed, say) takes the traceback that ends
  `.conductor/daemon.out.log`, if one does.
"""

from __future__ import annotations

import json
import re
import traceback
from datetime import timedelta
from pathlib import Path

from . import memory, winupdate
from .util import clock, duration, now, parse_stamp, stamp, write_text

OUT_TAIL_BYTES = 16 << 10
_EXC_LINE = re.compile(r"^[A-Za-z_][\w.]*(Error|Exception|Exit|Interrupt|Warning)\b.*")


def error_line(exc: BaseException) -> str:
    """`AttributeError: 'str' object has no attribute 'get'`: the traceback's last line."""
    return traceback.format_exception_only(type(exc), exc)[-1].strip()


def error_where(exc: BaseException) -> str | None:
    """`runlog.py:251 open_wait`: the innermost frame of the traceback."""
    tb = traceback.extract_tb(exc.__traceback__)
    return f"{Path(tb[-1].filename).name}:{tb[-1].lineno} {tb[-1].name}" if tb else None


def out_log_error(out_log: Path) -> str | None:
    """The exception line of a traceback that ends `out_log`, else None. Only the very end
    counts: anything printed after a traceback means that run went on."""
    try:
        with open(out_log, "rb") as fh:
            size = fh.seek(0, 2)
            fh.seek(max(0, size - OUT_TAIL_BYTES))
            text = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    while lines and lines[-1].startswith("conductor: "):    # the next daemon's banner (`cmd_run`), printed first
        lines.pop()
    if fault := fault_error(lines):
        return fault
    if not lines or "Traceback (most recent call last):" not in text:
        return None
    last = lines[-1]
    return last if _EXC_LINE.match(last) and not last.startswith((" ", "\t")) else None


_FAULT_HEAD = re.compile(r"^(Windows fatal exception|Fatal Python error): .+")
_FAULT_FRAME = re.compile(r'^\s+File "(?P<file>[^"]+)", line (?P<line>\d+) in (?P<fn>\S+)')


def fault_error(lines: list[str]) -> str | None:
    """A native crash's stack dump (`faulthandler`, `cli.cmd_run`) ending the log: its head line
    and the current thread's innermost frame, `Windows fatal exception: access violation
    (notify.py:40 show)`. Only thread stacks may follow the head, else that run went on."""
    heads = [i for i, ln in enumerate(lines) if _FAULT_HEAD.match(ln)]
    if not heads:
        return None
    i = heads[-1]
    tail = lines[i + 1:]
    if not all(ln.startswith(("Thread 0x", "Current thread 0x", "  ", "Extension modules:", "<no Python frame>"))
               or ln.endswith("(most recent call first):") for ln in tail):
        return None
    cur = next((j for j, ln in enumerate(tail) if ln.startswith("Current thread")), 0)
    frame = next((m for ln in tail[cur:] if (m := _FAULT_FRAME.match(ln))), None)
    where = f" ({Path(frame['file']).name}:{frame['line']} {frame['fn']})" if frame else ""
    return lines[i] + where


class CrashMixin:
    def _init_crash(self) -> None:
        self._optional_failed: set[tuple[str, str]] = set()     # (check, exception type) warned once
        self._crashed = False           # an uncaught exception ends this run: release keeps the lock
        self._prev_end: dict | None = None

    def _optional(self, name: str, fn, *args) -> None:
        """Run one of the tick's optional checks; an exception other than OSError is a
        `warning` once per kind and never ends the tick."""
        try:
            fn(*args)
        except OSError:
            raise                   # run_forever's recover-in-place
        except Exception as exc:    # noqa: BLE001 - an optional check never ends the daemon
            k = (name, type(exc).__name__)
            if k in self._optional_failed:
                return
            self._optional_failed.add(k)
            line, where = error_line(exc), error_where(exc)
            self.log.append("warning", check=name, error=line, where=where,
                            note=f"the {name} check failed: {line}" + (f" ({where})" if where else "")
                            + "; the tick went on (said once per kind of failure)")

    def _release_crashed(self, exc: BaseException) -> None:
        """An uncaught exception ends this daemon: keep `daemon.json`, with the error, so the
        app sees a death and the next start says why."""
        if self._lock is None:
            return
        self._crashed = True
        rec = {**self._lock, "beat": stamp(), "error": error_line(exc), "error_where": error_where(exc),
               "error_at": stamp()}
        self._lock = None
        try:
            write_text(self._lock_file, json.dumps(rec))
        except OSError:
            pass

    def _previous(self, d: dict) -> dict:
        """How the dead daemon's run ended: {ended, error, where} (error None when unknown)."""
        error = d.get("error") or out_log_error(self.cfg.state_dir / "daemon.out.log")
        if not error and (last := d.get("beat") or d.get("started")):     # a native crash leaves no traceback
            error = winupdate.crashed(d.get("pid"), parse_stamp(last) - timedelta(minutes=1),
                                      parse_stamp(last) + timedelta(minutes=5))
        return {"ended": d.get("error_at") or d.get("beat") or d.get("started"), "error": error,
                "where": d.get("error_where") if d.get("error") else None}

    def _log_death(self) -> None:
        """The daemon before this one left its lock: say when it was last alive, how long
        nothing ran, what memory looked like then, what was running, and its error if it had one."""
        d, self._died = self._died, None
        prev = self._prev_end or self._previous(d)
        last = d.get("beat") or d.get("started")
        gap = duration((now() - parse_stamp(last)).total_seconds()) if last else "unknown"
        mem = memory.latest(self.cfg.state_dir)
        running = sorted(f"{p.parent.name}/{p.name.removesuffix('.run.json')}"
                         for p in self.cfg.path("running").glob("*/*.run.json"))
        why = winupdate.why_down(parse_stamp(last), parse_stamp(last) + timedelta(minutes=5)) if last else None
        note = (f"it ended on an error: {prev['error']}" + (f" ({prev['where']})" if prev["where"] else "")
                if prev["error"] else why or "it stopped without logging daemon_stop: killed, or its process tree was")
        self.log.append("daemon_died", pid=d.get("pid"), started=d.get("started"), last_beat=last,
                        last_beat_clock=clock(last) if last else None, gap=gap, running=running,
                        memory={k: mem.get(k) for k in ("at", "level", "commit", "limit", "free")} if mem else None,
                        windows=why, error=prev["error"], where=prev["where"], note=note)

    def _note_previous(self) -> dict:
        """Before `daemon_start`: the previous run's abnormal end, kept in this daemon's lock
        (`previous`) for `status` and the digest. {} after a clean stop."""
        self._prev_end = self._previous(self._died) if self._died else None
        if not self._prev_end:
            return {}
        if self._lock is not None:
            self._lock["previous"] = self._prev_end
            self._beat()
        return {"previous_end": self._prev_end["ended"], "previous_error": self._prev_end["error"]}
