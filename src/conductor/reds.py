"""Reds no longer red (196, docs/inbox.md): the inbox's Red shows only what is red now."""

from __future__ import annotations

from . import request
from .config import Config
from .events import Event, EventLog
from .util import clock


def failed_targets(cfg: Config, ev: Event) -> set[str]:
    """A `request_failed`'s targets: its own `targets`, else (older events) its `.failed` folder's."""
    if targets := ev.detail.get("targets"):
        return set(targets)
    name = ev.detail.get("request") or ""
    return request.listed_targets(cfg.control / "requests" / (name + request.FAILED_SUFFIX)) if name else set()


def cleared(cfg: Config, log: EventLog, events: list[Event]) -> dict[int, Event]:
    """Reds among `events` no longer red, each with the event that cleared it: a `memory_critical`
    once a later `memory` event is back under critical, a `request_failed` once a later request
    on one of its files applied."""
    out: dict[int, Event] = {}
    if crit := [e for e in events if e.kind == "memory_critical"]:
        downs = log.query(kinds=["memory"], since_id=crit[0].id)
        for e in crit:
            if down := next((m for m in downs if m.id > e.id), None):
                out[e.id] = down
    if fails := [e for e in events if e.kind == "request_failed"]:
        applied = log.query(kinds=["request"], since_id=fails[0].id)
        for e in fails:
            files = failed_targets(cfg, e)
            if ok := next((r for r in applied if r.id > e.id and files & set(r.detail.get("targets") or [])), None):
                out[e.id] = ok
    return out


def line(cleared: dict[int, Event]) -> str:
    """The inbox header's one line naming each cleared red and what cleared it."""
    def one(i: int) -> str:
        by = cleared[i]
        what, how = (("memory critical", f"memory {by.detail.get('level')}") if by.kind == "memory"
                     else ("request failed", "a later request on its file applied"))
        return f"#{i} {what}, cleared {clock(by.ts)} by #{by.id} ({how})"
    return "Cleared reds: " + "; ".join(one(i) for i in sorted(cleared)) + "."
