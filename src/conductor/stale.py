"""A closed or superseded planner session cannot write (docs/stale-sessions.md).

Every write tool of the planner's MCP server carries `session`, the number of the chat's
own session (its start_session heading, `# <Project> session N`): one launcher serves
every linked chat, so that number is the only tie between a write and its chat. A write
from a session that a later one superseded, or that closed out, is refused unless an
`exception: <Matt's words>` signal from that session opened a window in the last
`EXCEPTION_MINUTES`. Reads, `start_session` and `note` are never checked; the file
bridge's writes carry no session and are not checked either.

`opening` is the other side: no new session starts over one that has not closed out, unless
Matt says so (`override`)."""

from __future__ import annotations

import re
from datetime import timedelta

from .events import Event, EventLog
from .request import is_closeout
from .util import clock, now, parse_stamp

EXCEPTION_MINUTES = 30
EXEMPT = ("status", "read", "start_session", "note")      # never checked (memory_note's `read` too)
LINE_RE = re.compile(r"session\s+(\d+)\s*:\s*(.*)", re.S | re.I)    # the server's `exception:` value


def checked(tool: str, args: dict) -> bool:
    """Whether a call is a write the session check applies to."""
    return tool not in EXEMPT and not (tool == "memory_note" and args.get("op") == "read")


def number(args: dict) -> int | None:
    try:
        return int(str(args.get("session")).strip().lstrip("#"))
    except (TypeError, ValueError):
        return None


RESEND = ("send it again with `session` (a top-level argument, as in the tool's schema, never inside `meta`) = "
          "your own session's number, the N in the `# <project> session N` heading your start_session returned.")
MISSING = "not written: `session` is missing or not a number: " + RESEND


def sessions(log: EventLog) -> list[Event]:
    """Every `session:` checkpoint, oldest first."""
    return [e for e in log.query(kinds=["checkpoint"]) if e.detail.get("session")]


def exception_until(log: EventLog, n: int) -> str | None:
    """When session `n`'s newest exception window ends (a stamp), if it is still open."""
    for ev in reversed(log.query(kinds=["exception"])):
        if ev.detail.get("session") == n:
            until = parse_stamp(ev.ts) + timedelta(minutes=EXCEPTION_MINUTES)
            return until.isoformat(timespec="seconds") if until > now() else None
    return None


def closed_by(log: EventLog, cp: Event, end: int | None = None) -> Event | None:
    """The `closeout:` request that closed the session `cp` started, before event `end`."""
    return next((e for e in log.query(kinds=["request"], since_id=cp.id)
                 if (end is None or e.id < end) and is_closeout(e.detail.get("message") or "")), None)


def opening(log: EventLog, project: str, label: str, override) -> tuple[str | None, str]:
    """(why `start_session` may not start one now or None, the new session's label). Sessions
    from before this rule (no `closeout_due` on their checkpoint) hold nothing up."""
    cp = (sessions(log) or [None])[-1]
    if cp is None or not cp.detail.get("closeout_due") or closed_by(log, cp):
        return None, label
    n, words = cp.detail.get("number"), " ".join(str(override or "").split())
    if words:
        return None, f"{label} (over open session {n}, on Matt's word: “{words}”)"
    from .planner_read import session_writes
    writes = (session_writes(log) or ("", []))[1]
    return (f"REFUSED, no session started and nothing written: {project} session {n} is still open. It started "
            f"{clock(cp.ts)} (#{cp.id}); its last write: {writes[-1] if writes else 'none yet'}. A new session starts "
            f"only once the last one has closed out. Tell Matt in one line, naming that session, and wait. Either its "
            f"own chat closes out (its last `edit_state`, with a `message` starting `closeout:`), or, only if Matt's "
            f"latest message in this chat explicitly says to start anyway, call start_session again with "
            f"`override: \"<Matt's words>\"`. Never send it on your own judgment or as a retry."), label


def refusal(log: EventLog, n: int, project: str) -> str | None:
    """None when session `n` may write now, else the refusal's text."""
    cps = sessions(log)
    if not cps:
        return None
    by_n = {e.detail.get("number"): e for e in cps}
    cur = cps[-1]
    cur_n = cur.detail.get("number")
    if n not in by_n or (isinstance(cur_n, int) and n > cur_n):
        return (f"not written: session {n} has not started in {project}. " + RESEND)
    mine = by_n[n]
    later = [e for e in cps if e.id > mine.id]
    end = later[0].id if later else None
    closed = closed_by(log, mine, end)
    if not later and closed is None:
        return None
    if exception_until(log, n):
        return None
    if later:
        why = f"session {n} was superseded: {project} session {cur_n} started {clock(cur.ts)} and is the current session"
    else:
        why = (f"session {n} closed out at {clock(closed.ts)} (#{closed.id}); no later session has started, "
               "so the next chat's start_session opens the current one")
    return (f"REFUSED, not written: {why}. A closed or superseded session does not act. This is not a refusal "
            f"to retry with another form: do not send this write again, in any form. Tell Matt in one line that "
            f"this chat is session {n}, no longer the current one, so its writes were refused, and stop. Only if "
            f"Matt's latest message in this chat explicitly authorizes an exception, send `signal` with the line "
            f"`exception: <Matt's words>`: it opens {EXCEPTION_MINUTES} minutes of writes for session {n}, logged "
            f"and shown in the current session's digest. Never send it on your own judgment or as a retry.")


def parts(value: str) -> tuple[int | None, str]:
    """An `exception:` value's (session, Matt's words): the server writes `session <n>: <words>`."""
    if m := LINE_RE.fullmatch(value.strip()):
        return int(m.group(1)), m.group(2).strip()
    return None, value.strip()


def digest_line(ev: Event) -> str:
    """The line an exception adds to `session.md` and its inbox text."""
    d = ev.detail
    who = f"session {d['session']}" if d.get("session") else "a writer with no session"
    until = clock(parse_stamp(ev.ts) + timedelta(minutes=EXCEPTION_MINUTES))
    return f"exception: {who} writes until {until} on Matt's word: “{d.get('words', '')}”"
