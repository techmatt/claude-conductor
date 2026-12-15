"""Design grace (182): an item that raised a `design: true` question holds its finish (never its
work) for a short window while the planner chat is active, so Matt's answer can still land and be
applied in the item (helium-hustle 349 finished at 8:36am on its default; the answer came at 8:44
and a parked edit undid the default's work). The executor's `Stop` hook (`talk.hook_settings`)
runs `stop_hook`; with no planner activity, at night or once the window passes, it lets the
finish go as before (docs/questions.md, *Design grace*)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace

from . import questions, talk
from .util import stamp, write_text

POLL_SECONDS = 2.0
SETTLE_SECONDS = 15.0       # a question resolved with no mail yet: the daemon's tell is on its way
MARGIN_SECONDS = 120.0      # the hold ends this long before the item's kill at the latest

HELD = ("holding my finish up to {mins:g} min for Matt's answer to design question {ids} "
        "(conductor's design grace: the planner chat is active); the work is done")
LANDED = "design answer landed {mins} min into the grace window: applying it in-item"
PASSED = "design grace passed with no answer: finishing on the default"
APPLY = ("conductor: that came in while your finish was held for design question {ids} (the design "
         "grace window, {mins} min after you stopped). Apply it in this item now, as far as it is in "
         "scope, then update your report: say the answer landed inside the grace window and what it "
         "changed. Then finish as before.")


def seen_file(control: Path) -> Path:
    """Touched by each planner MCP call and each planner write the daemon logs."""
    return Path(control) / ".conductor" / "planner_seen"


def touch_planner(control: Path) -> None:
    try:
        write_text(seen_file(control), stamp() + "\n")
    except OSError:
        pass                            # a marker, never a failure


def planner_age(control: Path, at: float | None = None) -> float | None:
    """Seconds since the planner last read or wrote, or None if never seen."""
    try:
        return (time.time() if at is None else at) - seen_file(control).stat().st_mtime
    except OSError:
        return None


def grace_file(control: Path, item: str) -> Path:
    return talk.revisit_file(control, item).with_suffix(".grace")


def held_questions(control: Path, item: str, since: str) -> list[questions.Question]:
    """The item's open design questions on a taken default, asked in this run."""
    return [q for q in questions.scan(control) if q.item == item and q.design and q.is_open
            and q.default is not None and q.asked >= since]


def _already(control: Path, item: str) -> set[str]:
    try:
        return set(grace_file(control, item).read_text(encoding="utf-8").split())
    except OSError:
        return set()


def stop_hook(control: Path, item: str, grace_minutes: float, active_minutes: float,
              night: tuple[float, float] | None = None, poll: float = POLL_SECONDS,
              clock=time.time, sleep=time.sleep) -> str | None:
    """The `Stop` hook's output: a block carrying the answer when one lands in the window, else
    None (the finish goes ahead). Holds once per question; never at night (`night`: start, end hours)."""
    control = Path(control)
    rec = talk.run_record(control, item)
    if not rec or grace_minutes <= 0:
        return None
    done = _already(control, item)
    held = [q for q in held_questions(control, item, rec.get("started") or "") if q.id not in done]
    if not held:
        return None
    if night:
        from . import nightshift
        if nightshift.night(SimpleNamespace(night_start_hour=night[0], night_end_hour=night[1])):
            return None
    age = planner_age(control, clock())
    if age is None or age > active_minutes * 60:
        return None
    start = clock()
    until = start + grace_minutes * 60
    try:
        from .util import parse_stamp
        until = min(until, parse_stamp(rec["deadline"]).timestamp() - MARGIN_SECONDS)
    except (KeyError, TypeError, ValueError):
        pass
    if until <= start:
        return None
    ids = ", ".join(q.id for q in held)
    marker = grace_file(control, item)
    write_text(marker, " ".join(sorted(done | {q.id for q in held})) + "\n")
    talk.record_progress(control, item, {"note": HELD.format(mins=round((until - start) / 60, 1), ids=ids),
                                         "grace": "held"})
    settled_at = None
    while clock() < until:
        if talk.pending(control, item) and (msgs := talk.take(control, item, "stop")):
            mins = max(0, round((clock() - start) / 60))
            talk.record_progress(control, item, {"note": LANDED.format(mins=mins), "grace": "landed"})
            reason = talk.context_text(msgs) + "\n\n" + APPLY.format(ids=ids, mins=mins)
            return json.dumps({"decision": "block", "reason": reason})
        if not held_questions(control, item, rec.get("started") or ""):
            settled_at = settled_at or clock()          # resolved: wait briefly for the daemon's tell
            if clock() - settled_at >= SETTLE_SECONDS:
                break
        sleep(poll)
    talk.record_progress(control, item, {"note": PASSED, "grace": "passed"})
    return None
