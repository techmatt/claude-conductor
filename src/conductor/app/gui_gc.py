"""Python's cyclic garbage collector, on the GUI thread only.

Automatic collection runs on whichever thread happens to allocate past the threshold. The
app has background threads (`model.TargetProbe`, `stale.Watcher`), and a collection there
that frees a Qt object destroys it off the GUI thread: heap corruption (0xc0000374, Dec 27,
2s after Remove project). So `install` turns automatic collection off and a GUI-thread
timer collects instead, by the same generation thresholds.
"""

from __future__ import annotations

import gc

from PySide6.QtCore import QObject, QTimer

COLLECT_MS = 1000


def collect_due() -> int | None:
    """Collect the oldest generation past its threshold, as the automatic collector would;
    the generation collected, or None. The counts go on while collection is disabled."""
    counts, limits = gc.get_count(), gc.get_threshold()
    if counts[0] <= limits[0]:
        return None
    gen = max(g for g in range(3) if counts[g] > limits[g])
    gc.collect(gen)
    return gen


def install(parent: QObject) -> QTimer:
    """Call on the GUI thread; `parent` (the QApplication) keeps the timer."""
    gc.disable()
    timer = QTimer(parent)
    timer.timeout.connect(collect_due)
    timer.start(COLLECT_MS)
    return timer
