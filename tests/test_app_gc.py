"""Qt objects are freed on the GUI thread only (`app/gui_gc.py`): Remove project crashed the app."""

import gc
import threading

import pytest
from conftest import app_settings


@pytest.fixture
def collections():
    """The thread of every collection while the test runs; automatic collection back on after."""
    seen: list[threading.Thread] = []

    def on(phase, info):
        if phase == "start":
            seen.append(threading.current_thread())
    gc.callbacks.append(on)
    yield seen
    gc.callbacks.remove(on)
    gc.enable()


def _churn():
    keep = [[] for _ in range(gc.get_threshold()[0] * 20)]
    return len(keep)


def test_a_background_thread_never_collects_and_the_gui_timer_does(qapp, collections):
    from PySide6.QtCore import QObject

    from conductor.app import gui_gc
    owner = QObject()
    timer = gui_gc.install(owner)
    collections.clear()
    kept = []
    t = threading.Thread(target=lambda: (_churn(), kept.extend([] for _ in range(gc.get_threshold()[0] * 2))))
    t.start()
    t.join()
    assert collections == []
    timer.timeout.emit()
    assert collections == [threading.main_thread()]
    timer.stop()


def test_a_removed_project_leaves_no_live_widget_to_the_collector(qapp, env, tmp_path, monkeypatch):
    import shiboken6
    from PySide6.QtCore import QEvent

    from conductor.app import window
    monkeypatch.setattr(window, "confirm", lambda *a, **k: True)
    win = window.MainWindow([env.control], settings=app_settings(tmp_path), tray=False, interval_ms=60_000)
    view = win.views[env.control.resolve()]
    owned = [view, view.events_panel.model] + ([view.remote.panel] if view.remote else [])
    win.remove_current()
    qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not [o for o in owned if shiboken6.isValid(o)]
    win.close()
