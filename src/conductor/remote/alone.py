"""A farming item with no remote worker joined (docs/remote-workers.md, *Farming alone*): Matt
hears once per item, by a toast, and a line stands in the inbox and `status` until a worker joins.

An item is announced when it launches, if its prompt names the farm (`named`), else when a farm
job of its own is open (`[remote] default = true` gives every item the command, and most never
use it). A worker that leaves mid-item counts too: helium-hustle 537 launched with the laptop
joined, lost it two hours in and farmed four more hours alone. A notice only: nothing holds."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path

from ..util import clock
from . import settings

GRACE_SECONDS = 60.0            # a worker, or the broker, away for less than this is not missed yet
USUAL_SECONDS = 7 * 86400.0     # a machine that won shards this recently is one usually there


def absent(r: settings.Remote) -> str | None:
    """What Matt can do about there being no worker (`_where`), or None while one is joined, or
    was within `GRACE_SECONDS`, or the broker has only just started."""
    from . import joined
    status, fresh, workers = joined(r)
    now, seen = time.time(), [w.get("last_seen") or 0 for w in status.get("workers") or []]
    if workers or now - max(seen, default=0) < GRACE_SECONDS:
        return None
    try:
        if now - (r.state / "broker.json").stat().st_mtime < GRACE_SECONDS:
            return None                          # a joined tab is back within seconds
    except OSError:
        pass
    return where(r, status, fresh)


def where(r: settings.Remote, status: dict, fresh: bool) -> str:
    link = " (the app's Copy worker link button)" if fresh and status.get("url") else ""
    if name := usual(r):
        return f"open the worker page on {name}{link}"
    return "open the worker page" + (f" on another machine{link}" if link else "")


def usual(r: settings.Remote) -> str | None:
    """The machine usually there: the browser worker seen last among those that won shards and
    aren't on the main box, from the broker's saved board: `Work laptop, last here 12:43am`."""
    try:
        board = json.loads((r.state / "board.json").read_text(encoding="utf-8"))
        rows = [w for w in [*(board.get("workers") or []), *(board.get("past") or {}).values()]
                if w.get("kind") == "browser" and w.get("label") and w.get("shards") and not w.get("box")
                and time.time() - (w.get("last_seen") or 0) < USUAL_SECONDS]
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    if not rows:
        return None
    last = max(rows, key=lambda w: w["last_seen"])
    at = datetime.fromtimestamp(last["last_seen"]).astimezone()
    day = "" if at.date() == datetime.now().astimezone().date() else f"{at:%b} {at.day} "
    return f"{last['label']}, last here {day}{clock(at)}"


def _text(item: str, verb: str, do: str) -> str:
    return f"{item} {verb} with no remote worker joined: its farms run on the main box alone; {do} to share them"


def news(control: Path, items: dict[str, bool]) -> dict[str, str]:
    """Of the running `items` (id → told at launch: its prompt names the farm) not announced yet,
    those to announce now, each with its line; "" for one launched with a worker joined, which
    only a farm job of its own can bring back here."""
    r = settings.load(control) if items else None
    if r is None:
        return {}
    from . import joined
    status, _, workers = joined(r)
    if workers:
        return {i: "" for i, named in items.items() if named}
    if (do := absent(r)) is None:
        return {}
    farming = status.get("farming") or []
    return {i: _text(i, "launched to farm" if named else "is farming", do)
            for i, named in items.items() if named or i[:80] in farming}     # a job's item is cut to 80


def standing(control: Path, running: dict[str, dict]) -> list[str]:
    """One line per running item already announced, while still no worker is joined."""
    told = [i for i, rec in running.items() if rec.get("farm_alone")]
    r = settings.load(control) if told else None
    if r is None:
        return []
    from . import joined
    status, fresh, workers = joined(r)
    return [] if workers else [_text(i, "is farming", where(r, status, fresh)) for i in told]
