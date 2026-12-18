"""The night shift's facts, shared by the daemon (`daemon_watch`), the inbox and the digest:
the night window, item names conductor gives, posted ETAs, and whether a planner session is
active (docs/night-shift.md)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from . import items
from .config import Config
from .events import Event, EventLog
from .state import View
from .util import clock, now, parse_stamp

# The *Night shift* section's own kinds; the digest's *Other* leaves them out (`inbox.NIGHT_KINDS`, 177).
KINDS = ("watch_flag", "watch", "stuck_kill")

WATCH = "watch"         # the watch item's template


# ---------------------------------------------------------------- names
def queue_name(cfg: Config, view: View, repo: str, stem: str) -> str:
    """`stem` (`bug_sweep` or `07_bug_sweep`) as the repo's next item: `NNN_bug_sweep`, NNN one
    past every number queued, running, done or proposed there, padded like the widest of them
    (3 at least). A number the planner picked but had not written yet can still be shared: then
    neither item answers to the bare number (`items.resolve_ref`), and the planner's receipt says so."""
    rest = re.sub(r"^\d+_", "", stem)
    names = [i.split("/", 1)[1] for i in view.known() if i.startswith(repo + "/")]
    names += [p.stem for p in items.item_files(cfg.path("proposed")) if items.front_repo(p) == repo]
    nums = [m.group(1) for n in names if (m := items.NAME_RE.match(n)) and m.group(1).isdigit()]
    width = max([3, *(len(n) for n in nums)])
    return f"{max([0, *(int(n) for n in nums)]) + 1:0{width}d}_{rest}"


def watch_name(view: View, repo: str) -> str:
    """The repo's next watch item, `W<n>_watch`: a series of its own, so a watch never takes
    (or moves) a queue number. Watches named `NNN_watch` before it stay as they are."""
    nums = [int(m.group(1)) for i in view.known() if i.startswith(repo + "/")
            and (m := items.WATCH_RE.match(i.split("/", 1)[1]))]
    return f"W{max([0, *nums]) + 1}_watch"


# ---------------------------------------------------------------- the night
def night(cfg: Config, at: datetime | None = None) -> tuple[datetime, datetime] | None:
    """The night `at` falls in, as (start, end), or None in the day. Hours are local; an end
    hour at or below the start hour ends the next morning (18 → 8)."""
    at = at or now()
    s, e = cfg.night_start_hour, cfg.night_end_hour
    # Naive local wall-clock times, made aware one by one: right across a DST change.
    midnight = at.astimezone().replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0)
    for day in (-1, 0):
        start = (midnight + timedelta(days=day, hours=s)).astimezone()
        end = (midnight + timedelta(days=day + (1 if e <= s else 0), hours=e)).astimezone()
        if start <= at < end:
            return start, end
    return None


# ---------------------------------------------------------------- the watch
def parse_eta(text: str | None, posted: datetime) -> datetime | None:
    """A progress line's `eta` as a time: a clock time (`5:40pm`, `~11:20am`, `17:40`) on the
    day it was posted (the next day if that is well before the posting), or a duration from
    the posting (`25m`, `1h`, `1h30m`); a bracketed source after it (`5:40pm (by rate)`) is
    ignored. None for anything else."""
    t = str(text or "").split("(")[0].strip().lower().lstrip("~").replace(" ", "")
    if m := re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(am|pm)", t):
        hour, minute = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0), int(m.group(2) or 0)
    elif (m := re.fullmatch(r"(\d{1,2}):(\d{2})", t)) and int(m.group(1)) < 24:
        hour, minute = int(m.group(1)), int(m.group(2))
    elif m := re.fullmatch(r"(?:(\d+(?:\.\d+)?)h(?:rs?|ours?)?)?(?:(\d+)m(?:in(?:utes?)?)?)?", t):
        if not (m.group(1) or m.group(2)):
            return None
        hours = float(m.group(1) or 0) + int(m.group(2) or 0) / 60
        return posted + timedelta(hours=hours) if hours <= 24 * 30 else None     # never an overflow
    else:
        return None
    if minute > 59:
        return None
    at = posted.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return at + timedelta(days=1) if at < posted - timedelta(hours=1) else at


def planner_at(log: EventLog) -> datetime | None:
    """When the planner last wrote a signal (`by: planner`) or a request."""
    row = log.conn.execute("SELECT ts FROM events WHERE kind = 'request' OR json_extract(detail, '$.by') = "
                           "'planner' ORDER BY id DESC LIMIT 1").fetchone()
    return parse_stamp(row[0]) if row else None


def is_watch(meta: dict | None) -> bool:
    return (meta or {}).get("template") == WATCH


# ---------------------------------------------------------------- the inbox
def is_watch_act(ev: Event) -> bool:
    """A watch's repair: its tell (`by: watch`) or its answer, listed under *Night shift*."""
    return ev.kind == "watch_answer" or (ev.kind == "tell" and ev.detail.get("by") == WATCH)


def lines(cfg: Config, log: EventLog, view: View, since: int) -> list[str]:
    """The inbox's *Night shift* section: since the read mark the watch's flags, tells and
    answers, its reports and any stuck item it got killed. Routine watches (a launch, a `done`
    report) are one count line (Word Warriors session 13's digest spent ~45 lines on them); any
    other report is listed. Empty when there is nothing."""
    out = []
    rows, watches, acts, latest = [], [], 0, None
    for ev in log.query(since_id=since, kinds=[*KINDS, "finish", "tell", "watch_answer"]):
        if ev.kind == "watch":
            watches.append(ev)
        elif ev.kind == "finish":
            if not is_watch(ev.detail):
                continue
            latest = ev
            if ev.detail.get("status") == "done":
                watches.append(ev)
            else:
                rows.append(f"- {clock(ev.ts)} #{ev.id} watch report {ev.item} **{ev.detail.get('status')}**"
                            + (f" — {ev.paths[0]}" if ev.paths else ""))
        elif ev.kind in ("tell", "watch_answer"):
            if is_watch_act(ev):
                acts += 1
                rows.append(f"- {clock(ev.ts)} #{ev.id} {_describe(ev)}")       # a tell's ends "(by watch)"
        else:
            rows.append(f"- {clock(ev.ts)} #{ev.id} {_describe(ev)}")
    if watches:
        n, span = len({e.item for e in watches}), dict.fromkeys([clock(watches[0].ts), clock(watches[-1].ts)])
        out.append(f"- {n} watch{'es' if n != 1 else ''} ({'–'.join(span)}), "
                   f"{acts} tells/answers" + (f"; latest report {latest.paths[0]}" if latest and latest.paths else ""))
    out += rows
    return out


def _describe(ev: Event) -> str:
    from .inbox import describe
    return describe(ev)
