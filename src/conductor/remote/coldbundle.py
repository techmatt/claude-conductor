"""A cold bundle with a browser joined: farm-seeds' main-box slots wait for it briefly
(161; `docs/farm-seeds.md`, *A cold bundle*). helium-hustle 185's short first proof job ran
~3 min on the main box alone beside a 75 s cold build, so the browser took none of it."""

from __future__ import annotations

import threading
import time

from .record import say

WAIT_SECONDS = 90.0      # the main box waits this long at most


def hold(broker, key: str, settled: threading.Event, ranges: list[tuple[int, int]],
         cancel: threading.Event, wait: float | None = None, patience: float = 0.0) -> float:
    """Wait until `settled` (the bundle ready or failed), `cancel`, or `wait` seconds; only
    while a browser is joined. Returns the seconds waited (0 with no browser, or no broker)."""
    wait, t0 = WAIT_SECONDS if wait is None else wait, time.time()
    try:
        if not broker.call("status", {"key": key}, patience=patience).get("browsers"):
            return 0.0
    except Exception:    # noqa: BLE001 - a broker that won't answer: the main box starts at once
        return 0.0
    say(f"a browser is joined and the wasm bundle for {key[:7]} is building: the main box waits for it "
        f"(at most {wait:.0f} s) before its {len(ranges)} shard(s)")
    while not settled.is_set() and not cancel.is_set() and time.time() - t0 < wait:
        settled.wait(0.25)
    took = time.time() - t0
    say(f"the bundle is {'settled' if settled.is_set() else 'still building'} after {took:.0f} s: the main box starts")
    return took
