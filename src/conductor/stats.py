"""`conductor stats`: a scoreboard read from a project's event log (docs/stats.md).

Read-only: one pass over `events.db`, nothing written, no new events. Plain text, kept near
2 KB so a planner's `read(what="stats")` costs little.
"""

from __future__ import annotations

import os
import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from .events import Event, EventLog
from .spend import PARTS
from .util import now, parse_stamp

WEEKS = 4
SESSIONS_SHOWN = 6
KINDS_SHOWN = 5          # per week; the rest are summed as `other`
FEATURE = "feature"
# Signal files the MCP server writes (`actions.write_signal`: a six-digit counter); the
# bridge's are `planner-<YYYYMMDD-HHMMSS>.signal`. MCP requests are named `…-mcp<SS><n>`.
MCP_SIGNAL = re.compile(r"^signals/planner-\d{8}-\d{6}-\d{6}\.signal$")
NAME_BACK = re.compile(r"(?:^|_)(\d{2,4})(?=_|$)")        # `post_fix_278`: a number in the slug
FOLLOWUP = re.compile(r"(?:^|_)follow_?ups?(?=_|$)")


@dataclass
class Run:
    """One finished item: its last `finish`, with what the log says about its run."""
    item: str
    finish: Event
    kind: str                   # `feature` (no template) or the template's name
    model: str
    hours: float | None
    cost: float
    asks: int = 0
    defaults: int = 0
    spend: dict | None = None   # 186: `spend.breakdown`, the stage's added; None when unrecorded


@dataclass
class Session:
    number: int | str
    ts: str
    counts: Counter = field(default_factory=Counter)


def week_of(ts: str | datetime) -> datetime:
    dt = parse_stamp(ts) if isinstance(ts, str) else ts
    day = dt.astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    return day - timedelta(days=day.weekday())


def short_model(model: str | None) -> str:
    return (model or "unrecorded").removeprefix("claude-")


def _real(value) -> bool:
    """A report line that says something: not missing, empty or `none`."""
    return bool(value) and str(value).strip().lower() not in ("none", "null", "n/a", "-")


def runs(events: list[Event], since: datetime) -> list[Run]:
    first_start: dict[str, Event] = {}
    model: dict[str, str] = {}
    stage_cost: Counter = Counter()
    stage_spend: dict[str, dict] = {}
    asks: Counter = Counter()
    defaults: Counter = Counter()
    finishes: dict[str, Event] = {}
    for ev in events:
        if not ev.item:
            continue
        if ev.kind in ("start", "stage"):
            first_start.setdefault(ev.item, ev)
            if ev.detail.get("model"):
                model.setdefault(ev.item, ev.detail["model"])
        elif ev.kind == "staged":
            stage_cost[ev.item] += float(ev.detail.get("cost_usd") or 0)
            if ev.detail.get("spend"):
                stage_spend[ev.item] = ev.detail["spend"]
        elif ev.kind == "ask":
            asks[ev.item] += 1
        elif ev.kind == "default":
            defaults[ev.item] += 1
        elif ev.kind == "finish":
            finishes[ev.item] = ev
    out = []
    for item, fin in finishes.items():
        if parse_stamp(fin.ts) < since:
            continue
        start = first_start.get(item)
        hours = (parse_stamp(fin.ts) - parse_stamp(start.ts)).total_seconds() / 3600 if start else None
        out.append(Run(item, fin, fin.detail.get("template") or FEATURE,
                       short_model(fin.detail.get("model") or model.get(item)), hours,
                       float(fin.detail.get("cost_usd") or 0) + stage_cost[item], asks[item], defaults[item],
                       _add_spend(fin.detail.get("spend"), stage_spend.get(item))))
    return out


def _add_spend(a: dict | None, b: dict | None) -> dict | None:
    """A finish's spend plus its stage's; None when the finish has none (a stage alone is
    not the item's whole spend)."""
    if not a or not b:
        return a or None
    out = {"usd": {k: a["usd"].get(k, 0) + b["usd"].get(k, 0) for k in PARTS}}
    for key in ("sub_usd", "unpriced_usd"):
        if key in a or key in b:
            out[key] = a.get(key, 0) + b.get(key, 0)
    return out


def _shares(sp: dict) -> list[float] | None:
    """An item's dollar shares: input, output, cache read, cache write, then subagents."""
    usd = [float(sp["usd"].get(k) or 0) for k in PARTS]
    total = sum(usd) + float(sp.get("unpriced_usd") or 0)
    if total <= 0:
        return None
    return [u / total for u in usd] + [float(sp.get("sub_usd") or 0) / total]


SHARE_NAMES = ("in", "out", "read", "write", "sub")


def token_lines(done: list[Run], week_keys: list[datetime], wk) -> list[str]:
    """Per week: the dollar share by token part over the items that recorded it, then the
    median feature item's shares (186; watches, many and cheap, would set the median)."""
    out = []
    for w in week_keys:
        rs = [r for r in done if week_of(r.finish.ts) == w]
        got = [(r, s) for r in rs if r.spend and (s := _shares(r.spend))]
        if not got:
            out.append(f"  {wk(w)}  {'nothing finished' if not rs else f'unrecorded ({len(rs)} items)'}")
            continue
        cost = sum(r.cost for r, _ in got)
        whole = [sum(r.cost * s[i] for r, s in got) / cost if cost else 0 for i in range(5)]
        feats = [s for r, s in got if r.kind == FEATURE]
        pct = lambda v: f"{round(100 * v)}%"
        med = " ".join(pct(statistics.median(s[i] for s in feats)) for i in range(5)) if feats else "-"
        out.append(f"  {wk(w)}  {len(got)} of {len(rs)}, ${cost:.0f}: "
                   + " ".join(f"{n} {pct(v)}" for n, v in zip(SHARE_NAMES, whole))
                   + f"; median feature {med}")
    return out


def _is_safety(kind: str) -> str | None:
    if kind == "bug_hunt":
        return "bug hunts"
    if kind.endswith("cleanup") and kind != "disk_cleanup":
        return "cleanups"
    return None


def yield_lines(done: list[Run], week_keys: list[datetime], wk) -> list[str]:
    """Per week: bug hunts' and cleanups' dollars per finding fixed (their `findings:` header
    line) and the diff review's totals (each report's `Diff review:` line) (186)."""
    out = []
    for w in week_keys:
        rs = [r for r in done if week_of(r.finish.ts) == w]
        parts = []
        for label in ("bug hunts", "cleanups"):
            group = [r for r in rs if _is_safety(r.kind) == label]
            if not group:
                continue
            counted = [r for r in group if r.finish.detail.get("findings")]
            found = sum(r.finish.detail["findings"][0] for r in counted)
            fixed = sum(r.finish.detail["findings"][1] for r in counted)
            cost = sum(r.cost for r in counted)
            per = f", ${cost / fixed:.0f}/fix" if fixed else ""
            miss = f" ({len(group) - len(counted)} unrecorded)" if counted and len(counted) < len(group) else ""
            parts.append(f"{label} {len(group)}: {found} found {fixed} fixed{per}{miss}" if counted
                         else f"{label} {len(group)} unrecorded")
        dr = [r.finish.detail["diff_review"] for r in rs if r.finish.detail.get("diff_review")]
        if dr:
            tot = [sum(d[i] for d in dr) for i in range(3)]
            none = sum(d[0] == 0 for d in dr)
            parts.append(f"diff review {len(dr)} items: {tot[0]} found {tot[1]} fixed {tot[2]} rejected, "
                         f"found nothing {round(100 * none / len(dr))}%")
        out.append(f"  {wk(w)}  " + ("; ".join(parts) if parts else "nothing recorded"))
    return out


def friction_lines(done: list[Run], week_keys: list[datetime], wk) -> list[str]:
    """Per week: the share of items whose `friction:` cost passed the bar (187:
    `report_header.judge_friction`), then their minutes summed, the executors' own rough
    estimates; lines naming friction with no minutes (older reports) are counted apart."""
    out = []
    for w in week_keys:
        rs = [r for r in done if week_of(r.finish.ts) == w]
        if not rs:
            out.append(f"  {wk(w)}  nothing finished")
            continue
        over = [r for r in rs if r.finish.detail.get("friction_over")]
        mins = sum(int(r.finish.detail.get("friction_min") or 0) for r in over)
        bare = sum(1 for r in rs if _real(r.finish.detail.get("friction")) and r.finish.detail.get("friction_min") is None)
        line = f"  {wk(w)}  {round(100 * len(over) / len(rs))}% over the bar ({len(over)} of {len(rs)})"
        if over:
            line += f", ~{mins} min summed (rough)"
        if bare:
            line += f"; {bare} without minutes"
        out.append(line)
    return out


# Conductor's own prompts: `tools/prompts.py done` puts the session's dollars on the ledger's
# `done` (or `stopped`) line (`[$12.34, 2026-12-17]`); the ledger is this checkout's, git-ignored,
# or `$CONDUCTOR_LEDGER` (the test suite's) (186).
LEDGER = Path(__file__).resolve().parents[2] / "prompts" / "ledger.md"
LEDGER_COST = re.compile(r" (?:done|stopped) \S+ .*\[\$([\d.]+), (\d{4}-\d{2}-\d{2})\]")


def conductor_lines(week_keys: list[datetime], wk, ledger: Path | None = None) -> list[str]:
    try:
        text = Path(ledger or os.environ.get("CONDUCTOR_LEDGER") or LEDGER).read_text(encoding="utf-8")
    except OSError:
        return []
    by_week: dict[datetime, list[float]] = defaultdict(list)
    for line in text.splitlines():
        if m := LEDGER_COST.search(line):
            by_week[week_of(datetime.strptime(m[2], "%Y-%m-%d").astimezone())].append(float(m[1]))
    got = [f"{wk(w).strip()} ${sum(c):.0f} ({len(c)})" for w in week_keys if (c := by_week.get(w))]
    return ["  " + (", ".join(got) if got else "unrecorded") + (" (earlier weeks unrecorded)" * bool(got and not by_week.get(week_keys[0])))]


def corrections(events: list[Event], since: datetime) -> dict[datetime, list[tuple[str, str]]]:
    """Per week, `(item, why)` for each item queued to fix a finished one. The rule, kept
    cheap and stable: a non-template item queued with `resume_of`, with a `depends_on`
    already finished when it was queued, or whose slug names a finished item's number in its
    repo or says `followup`; and every `land:` begun (a kept red branch put on main)."""
    finished: dict[str, set[str]] = defaultdict(set)      # repo → numbers finished so far
    finished_ids: set[str] = set()
    out: dict[datetime, list[tuple[str, str]]] = defaultdict(list)
    for ev in events:
        if ev.kind == "finish" and ev.item:
            finished_ids.add(ev.item)
            repo, _, name = ev.item.partition("/")
            finished[repo].add(name.split("_", 1)[0])
            continue
        if parse_stamp(ev.ts) < since:
            continue
        if ev.kind == "land" and ev.detail.get("state") == "started":
            out[week_of(ev.ts)].append((ev.item or ev.detail.get("branch", "?"), "land"))
        if ev.kind != "enqueue" or not ev.item or ev.detail.get("template") or ev.detail.get("reordered_from"):
            continue
        repo, _, name = ev.item.partition("/")
        num, _, slug = name.partition("_")
        why = None
        if ev.detail.get("resume_of"):
            why = "resume"
        elif any(d in finished_ids or f"{repo}/{d}" in finished_ids for d in ev.detail.get("depends_on") or []):
            why = "depends"
        elif any(n != num and n.lstrip("0") in {f.lstrip("0") for f in finished[repo]}
                 for n in NAME_BACK.findall(slug)) or FOLLOWUP.search(slug):
            why = "name"
        if why:
            out[week_of(ev.ts)].append((ev.item, why))
    return out


def _via_mcp(ev: Event, path: str = "") -> bool:
    """A write the planner's server made: its event's `via: mcp` (140); before that, only an
    MCP signal file's name or request's `-mcp` told."""
    return (ev.detail.get("via") == "mcp" or bool(path and MCP_SIGNAL.match(path))
            or "-mcp" in str(ev.detail.get("request", "")))


def sessions(events: list[Event], since: datetime, conductor_items: set[str]) -> list[Session]:
    """Planner sessions (a `session:` checkpoint to the next) begun since `since`, with what
    the planner wrote in each, and by which route: `mcp` (the server's tools) or `bridge`
    (the rest). An item `approve:` moved into the queue is counted queued, on neither route."""
    out: list[Session] = []
    signals_seen: set[str] = set()
    approved: set[str] = set()
    for ev in events:
        if ev.kind == "approve" and ev.item:
            approved.add(ev.item)
        if ev.kind == "checkpoint" and ev.detail.get("session"):
            out.append(Session(ev.detail.get("number") or "?", ev.ts))
            signals_seen = set()
            continue
        if not out:
            continue
        c = out[-1].counts
        for p in ev.paths:
            if p.startswith("signals/planner-") and p not in signals_seen:
                signals_seen.add(p)
                c["signals"] += 1
                c["mcp" if _via_mcp(ev, p) else "bridge"] += 1
        route = "mcp" if _via_mcp(ev) else "bridge"
        if ev.kind in ("request", "request_failed"):
            c["requests"] += 1
            c["refused"] += ev.kind == "request_failed"
            c[route] += 1
        elif ev.kind in ("enqueue", "edited") and ev.item not in conductor_items and not ev.detail.get("reordered_from"):
            c["queued" if ev.kind == "enqueue" else "rewrites"] += 1
            if not (ev.kind == "enqueue" and ev.item in approved):
                c[route] += 1
        elif ev.kind in ("amended", "answer") and ev.detail.get("by") == "planner":
            c["amends" if ev.kind == "amended" else "answers"] += 1
            c[route] += 1
        elif ev.kind in ("planner_write", "memory_note"):   # proposed, parked (the server's only; backlog before 185); memory notes
            c["other"] += 1
            c[route] += 1
    return [s for s in out if parse_stamp(s.ts) >= since]


def _hours(h: float) -> str:
    return f"{h:.1f}h" if h < 10 else f"{h:.0f}h"


SESSION_KEYS = (("requests", 4), ("refused", 8), ("signals", 4), ("queued", 7), ("rewrites", 8),
                ("amends", 6), ("answers", 7), ("other", 6), ("mcp", 4), ("bridge", 7))


def _cols(value, fmt: str) -> str:
    return " ".join(f"{value(k):>{w}{fmt}}" for k, w in SESSION_KEYS)


def _median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def report(log: EventLog, project: str, weeks: int = WEEKS, today: datetime | None = None) -> str:
    weeks = max(1, int(weeks))
    this_week = week_of(today or now())
    since = this_week - timedelta(weeks=weeks - 1)
    events = log.query()
    done = runs(events, since)
    # `backlog_draw`: old logs only (the backlog went in 185); weeks back still count its items as conductor's.
    conductor_items = {e.item for e in events if e.kind in ("watch", "retro", "backlog_draw")}
    lines = [f"{project}: stats, {weeks} week{'s' * (weeks > 1)} from Monday {since:%b} {since.day}"]
    week_keys = [since + timedelta(weeks=i) for i in range(weeks)]

    def wk(d: datetime) -> str:
        return f"{d:%b} {d.day:<2}"

    lines.append("")
    lines.append("Items without a template, per week and model:")
    lines.append("  week    model        n  done/part/red  friction slow  median h  median $  asks (timed out)")
    rows = 0
    for w in week_keys:
        by_model: dict[str, list[Run]] = defaultdict(list)
        for r in done:
            if r.kind == FEATURE and week_of(r.finish.ts) == w:
                by_model[r.model].append(r)
        for m, rs in sorted(by_model.items()):
            st = Counter(r.finish.detail.get("status") or "done" for r in rs)
            fr = sum(_real(r.finish.detail.get("friction")) for r in rs)
            sl = sum(_real(r.finish.detail.get("slow")) for r in rs)
            mh = _median([r.hours for r in rs if r.hours is not None])
            mc = _median([r.cost for r in rs])
            lines.append(f"  {wk(w)}  {m:<11} {len(rs):>2}  {st['done']:>4}/{st['partial']}/{st['red']:<6}"
                         f"{round(100 * fr / len(rs)):>6}% {round(100 * sl / len(rs)):>4}%"
                         f"  {_hours(mh) if mh is not None else '-':>8}  {mc:>8.2f}"
                         f"  {sum(r.asks for r in rs):>3} ({sum(r.defaults for r in rs)})")
            rows += 1
    if not rows:
        lines.append("  (none finished)")

    lines.append("")
    lines.append("Spend per week, by kind (share of $; $ and executor hours):")
    for w in week_keys:
        by_kind: dict[str, list[Run]] = defaultdict(list)
        for r in done:
            if week_of(r.finish.ts) == w:
                by_kind[r.kind].append(r)
        total = sum(r.cost for rs in by_kind.values() for r in rs)
        if not by_kind:
            lines.append(f"  {wk(w)}  nothing finished")
            continue
        ranked = sorted(by_kind.items(), key=lambda kv: -sum(r.cost for r in kv[1]))
        if len(ranked) > KINDS_SHOWN:
            ranked = ranked[:KINDS_SHOWN - 1] + [("other", [r for _, rs in ranked[KINDS_SHOWN - 1:] for r in rs])]
        parts = []
        for k, rs in ranked:
            cost = sum(r.cost for r in rs)
            hrs = sum(r.hours or 0 for r in rs)
            share = f"{round(100 * cost / total)}% " if total else ""
            parts.append(f"{k} {share}(${cost:.0f}, {_hours(hrs)})")
        lines.append(f"  {wk(w)}  ${total:.0f}: " + ", ".join(parts))

    lines.append("")
    lines.append("Where the $ went (share by token part: in, out, cache read and write; subagents' share):")
    lines.extend(token_lines(done, week_keys, wk))
    lines.append("")
    lines.append("Yield of the safety work (`findings:` header, `Diff review:` line):")
    lines.extend(yield_lines(done, week_keys, wk))
    lines.append("")
    lines.append("Friction over the bar (`friction: … ~N min`, 15 min and 10% of the item's time; minutes are the executor's estimate):")
    lines.extend(friction_lines(done, week_keys, wk))
    if own := conductor_lines(week_keys, wk):
        lines.append("")
        lines.append("Conductor's own prompts ($ and runs per week, this checkout's ledger):")
        lines.extend(own)

    lines.append("")
    fixes = corrections(events, since)
    queued = Counter(week_of(e.ts) for e in events if e.kind == "enqueue" and e.item
                     and not e.detail.get("template") and not e.detail.get("reordered_from")
                     and parse_stamp(e.ts) >= since)
    lines.append("Corrections (items queued to fix a finished one; the rule: docs/stats.md):")
    for w in week_keys:
        got = fixes.get(w, [])
        whys = Counter(why for _, why in got)
        names = " ".join(i.rsplit("/", 1)[-1].split("_", 1)[0] for i, _ in got)
        detail = f" ({', '.join(f'{k} {v}' for k, v in sorted(whys.items()))}: {names})" if got else ""
        lines.append(f"  {wk(w)}  {len(got)} of {queued[w]} queued{detail}")

    lines.append("")
    sess = sessions(events, since, conductor_items)
    lines.append(f"Planner writes per session (weeks: the mean; then the latest {SESSIONS_SHOWN}; "
                 "by route: mcp, the server's tools; bridge, the rest):")
    if sess:
        lines.append("  week/#   n   req  refused  sig  queued  rewrite  amend  answer  other  mcp  bridge")
        for w in week_keys:
            ss = [s for s in sess if week_of(s.ts) == w]
            if ss:
                lines.append(f"  {wk(w)}  {len(ss):>2} " + _cols(lambda k: sum(s.counts[k] for s in ss) / len(ss), ".1f"))
        for s in sess[-SESSIONS_SHOWN:]:
            lines.append(f"  #{str(s.number):<6}    " + _cols(lambda k: s.counts[k], "d"))
    else:
        lines.append("  (none)")
    return "\n".join(lines)
