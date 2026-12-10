"""The night shift's facts, shared by the daemon (`daemon_watch`), the inbox and the digest:
the backlog, the night and its budget, the back-to-back rule, posted ETAs, and whether a
planner session is active (docs/night-shift.md)."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from . import audits, items, picks
from .config import Config
from .events import Event, EventLog
from .items import Item
from .state import View, pick_wait
from .util import clock, now, parse_stamp

# The *Night shift* section's own kinds; the digest's *Other* leaves them out (`inbox.NIGHT_KINDS`, 177).
KINDS = ("backlog_draw", "backlog_sleep", "watch_flag", "watch", "autopilot")

FULL_HOURS = 2.0        # an item declaring `max_hours` at least this is full-length
WATCH = "watch"         # the watch item's template


# ---------------------------------------------------------------- backlog
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
NUMBER_ERROR = "file name must be NNN_name.md"


def parse(path, repo: str) -> Item:
    """A backlog file as an item. Its name needs no number (`bug_sweep.md`, `2_bug_sweep.md`):
    a draw gives it the queue's next one."""
    item = items.parse(path, repo)
    if NAME_RE.fullmatch(path.stem):
        item.errors = [e for e in item.errors if e != NUMBER_ERROR]
    return item


def backlog(cfg: Config) -> dict[str, list[Item]]:
    """Each repo's backlog items, `backlog/<repo>/*.md`, in name order (numbers as numbers)."""
    out = {}
    for repo in cfg.repos:
        files = items.item_files(cfg.path("backlog", repo))
        out[repo] = [parse(p, repo) for p in sorted(files, key=lambda p: items.amend_key(p.stem))]
    return out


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


def full_length(meta: dict) -> bool:
    """A template run (bug hunt, cleanups, audits; never a watch) or a declared `max_hours` of
    2 or more. Only a declared one: the projects' default `max_hours` is 2, which would make
    every item full-length."""
    tmpl = audits.canonical(meta.get("template"))
    return (tmpl is not None and tmpl != WATCH) or float(meta.get("max_hours") or 0) >= FULL_HOURS


def last_full(log: EventLog, repo: str) -> Event | None:
    """The `start` of the repo's latest full-length item (its `enqueue` carries the front-matter)."""
    meta = {e.item: e.detail for e in log.query(kinds=["enqueue"], repo=repo)}
    return next((e for e in reversed(log.query(kinds=["start"], repo=repo))
                 if not e.detail.get("error") and full_length(meta.get(e.item, e.detail))), None)


MATT_BY = ("app", "cli")    # a signal file `by:` these is Matt's own hand


def matt_since(cfg: Config, log: EventLog, start: Event) -> str | None:
    """What Matt did after `start`, or None: a signal file `by: app` or `cli`, or a planner
    write that carries his approval (an approval, a queue write but a draw or a watch, an
    answer, a backlog file written since). A request or any other planner signal
    (`review:`, `reviewed:`, `tell:` …) is bookkeeping and doesn't count."""
    rows = log.conn.execute(
        "SELECT * FROM events WHERE id > ? AND (kind IN ('approve', 'answer', 'enqueue', 'edited') OR "
        "(paths LIKE '[\"signals/%' AND json_extract(detail, '$.by') IN (?, ?))) ORDER BY id",
        (start.id, *MATT_BY)).fetchall()
    conductors = {e.item for e in drawn(log)}
    for ev in map(Event.from_row, rows):
        if ev.kind in ("enqueue", "edited") and (ev.item in conductors or is_watch(ev.detail)):
            continue                    # conductor's own queue writes
        return f"{ev.kind} #{ev.id}"
    since = parse_stamp(start.ts).timestamp()
    for item in (i for queue in backlog(cfg).values() for i in queue):
        try:
            if item.path.stat().st_mtime > since:
                return f"backlog {cfg.rel(item.path)}"
        except OSError:
            continue
    return None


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


def hour(h: float) -> str:
    """A night hour as Matt reads it: 18 → `6pm`."""
    return f"{int(h) % 12 or 12}{'am' if int(h) % 24 < 12 else 'pm'}"


# ---------------------------------------------------------------- autopilot
AUTOPILOT = ("off", "night", "always")      # `always` is the default: the night shift before 40


def autopilot(log: EventLog) -> str:
    """The project's autopilot mode: the last `autopilot` event's, else `always`."""
    ev = log.last("autopilot")
    return ev.detail.get("mode", "always") if ev else "always"


def autopilot_holds(cfg: Config, log: EventLog, at: datetime | None = None) -> str | None:
    """Why autopilot may not start work now (a draw, a watch's tell or draw), or None."""
    mode = autopilot(log)
    if mode == "off":
        return "autopilot is off"
    if mode == "night" and not night(cfg, at):
        return f"autopilot is night only (from {hour(cfg.night_start_hour)})"
    return None


def pick(cfg: Config, log: EventLog, view: View, repo: str, queue: list[Item]) \
        -> tuple[Item | None, list[tuple[str, str]], str | None]:
    """The first of `queue` (a repo's backlog) a draw may take now, else None; why each one
    before it can't go, as (short, long); and why the night's budget is done, if it is."""
    window, budget = night(cfg), cfg.backlog_night_hours
    spent = spent_hours(log, window) if window else 0.0
    if window and spent >= budget:
        why = f"tonight's backlog budget is spent ({spent:.1f}h of {budget:g}h)"
        return None, [("budget", "tonight's budget is spent")], why
    why, over = [], False
    known = view.known()
    for item in queue:
        if item.errors:
            why.append(("invalid", f"{item.name} is invalid"))
            continue
        if waits := [r for r in item.depends_on if view.status_of(items.resolve_ref(r, repo, known) or "") != "done"]:
            why.append((f"waits on {', '.join(waits)}", f"{item.name} waits on {', '.join(waits)}"))
            continue
        if wait := pick_wait(cfg, view, item):
            why.append((f"waits on picker {', '.join(picks.waiting(cfg, view, item.needs_pick))}",
                        f"{item.name} waits on {wait}"))
            continue
        if full_length(item.meta()) and (last := last_full(log, repo)) and not matt_since(cfg, log, last):
            why.append(("back-to-back", f"{item.name} is full-length and nothing came from Matt since "
                                        f"{last.item} (full-length) started"))
            continue
        if window and spent + (hours := item.max_hours or cfg.max_hours) > budget:
            over = True             # the budget is a cap: an item's whole max_hours must fit in it
            why.append(("budget", f"{item.name} may run {hours:g}h, past tonight's budget "
                                  f"({spent:.1f}h of {budget:g}h used)"))
            continue
        return item, why, None
    return None, why, (f"nothing left in the backlog fits tonight's budget ({spent:.1f}h of {budget:g}h used)"
                       if over else None)


def plan(cfg: Config, log: EventLog, view: View) -> str:
    """What autopilot will start next, in a few words for the app's header ('' with no
    backlog): `next: bug_sweep when the queue empties`, `held: back-to-back`."""
    queues = {r: q for r, q in backlog(cfg).items() if q}
    if not queues:
        return ""
    mode = autopilot(log)
    if mode == "off":
        return f"{sum(map(len, queues.values()))} in the backlog, not drawn"
    out = []
    for repo, queue in queues.items():
        item, why, _ = pick(cfg, log, view, repo, queue)
        if item is None:
            text = f"held: {why[0][0] if why else 'nothing eligible'}"
        elif ev := view.red_hold.get(repo) or view.planner_hold.get(repo):
            text = f"held: {repo} queue held ({ev.item})"
        else:
            busy = view.queued.get(repo) or any(r["repo"] == repo and not is_watch(r) for r in view.running.values())
            when = (f" from {hour(cfg.night_start_hour)}" if mode == "night" and not night(cfg)
                    else " when the queue empties" if busy else "")
            text = f"next: {item.name}{when}"
        out.append(f"{repo}: {text}" if len(queues) > 1 else text)
    return " · ".join(out)


def drawn(log: EventLog) -> list[Event]:
    return log.query(kinds=["backlog_draw"])


def spent_hours(log: EventLog, window: tuple[datetime, datetime], at: datetime | None = None) -> float:
    """Executor-hours of backlog items run inside `window` (up to `at`): each drawn item's
    `start` to its `finish`, or to now while it runs."""
    at = at or now()
    lo, hi = window[0], min(window[1], at)
    total = 0.0
    for d in drawn(log):
        start = log.last("start", item=d.item)
        if start is None or start.id < d.id:
            continue
        fin = log.last("finish", item=d.item)
        a, b = max(parse_stamp(start.ts), lo), min(parse_stamp(fin.ts) if fin else at, hi)
        total += max((b - a).total_seconds(), 0) / 3600
    return total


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
    """The inbox's *Night shift* section: each repo's backlog, tonight's budget, and since the
    read mark the draws, the watch's flags, tells and answers, and its reports. Routine
    watches (a launch, a `done` report) are one count line (Word Warriors session 13's digest
    spent ~45 lines on them); any other report is listed. Empty when there is nothing."""
    out = []
    for repo, queue in backlog(cfg).items():
        if queue:
            names = [i.name + (f" (**invalid**: {'; '.join(i.errors)})" if i.errors else
                               " (full-length)" if full_length(i.meta()) else "") for i in queue]
            out.append(f"- backlog `{repo}`: {', '.join(names)}")
    if window := night(cfg):
        used = spent_hours(log, window)
        sleep = log.last("backlog_sleep")
        asleep = sleep is not None and parse_stamp(sleep.ts) >= window[0]
        how = "sleeping" if asleep and str(sleep.detail.get("key", "")).endswith(":budget") else "idle"
        out.append(f"- tonight ({clock(window[0])}–{clock(window[1])}): {used:.1f}h of "
                   f"{cfg.backlog_night_hours:g}h backlog budget used"
                   + (f"; {how} since {clock(sleep.ts)}: {sleep.detail.get('reason')}" if asleep else ""))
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
    if (mode := autopilot(log)) != "always" or out:
        held = autopilot_holds(cfg, log)
        out.insert(0, f"- autopilot: **{mode}**" + (f" ({held}: no draws)" if held else ""))
    return out


def _describe(ev: Event) -> str:
    from .inbox import describe
    return describe(ev)
