"""The app's flight recorder (`app/blackbox.py`): every way the app ends leaves a line."""

import subprocess
import sys
import textwrap
import threading
from datetime import datetime

import pytest

from conductor.app import blackbox


@pytest.fixture
def armed(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(blackbox.atexit, "register", lambda fn: None)
    monkeypatch.setattr(blackbox.faulthandler, "enable", lambda *a, **k: None)
    path = tmp_path / "app.out.log"
    with open(path, "w", encoding="utf-8") as f:
        blackbox.arm(f, qt=False)
        yield f, path
    monkeypatch.setattr(blackbox, "_stream", None)


def test_stamp_has_seconds_on_a_12_hour_clock():
    assert blackbox.stamp(datetime(2026, 12, 20, 10, 35, 43)) == "10:35:43am Dec 20"
    assert blackbox.stamp(datetime(2026, 12, 20, 0, 5, 1)) == "12:05:01am Dec 20"
    assert blackbox.stamp(datetime(2026, 12, 20, 17, 25, 0)) == "5:25:00pm Dec 20"


def test_start_line_notes_and_uncaught_exceptions_are_written(armed):
    f, path = armed
    blackbox.note("removed project geodes")
    try:
        raise KeyError("boom")
    except KeyError:
        sys.excepthook(*sys.exc_info())
    t = threading.Thread(target=lambda: 1 / 0, name="probe-x")
    t.start()
    t.join()
    text = path.read_text(encoding="utf-8")
    assert "started, pid" in text.splitlines()[0]
    assert "removed project geodes" in text
    assert "uncaught exception:" in text and "KeyError: 'boom'" in text
    assert "uncaught exception in thread probe-x" in text and "ZeroDivisionError" in text


def test_a_real_process_logs_its_exit_and_a_slot_exception(tmp_path):
    """End to end: arm in a fresh interpreter, raise inside a Qt slot, quit: the log has
    the start line, the slot's traceback, the event loop's end and the exit line."""
    script = textwrap.dedent("""
        import os, sys
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PySide6.QtCore import QTimer, qWarning
        from PySide6.QtWidgets import QApplication
        from conductor.app import blackbox
        app = QApplication([])
        blackbox.arm()
        def bad():
            raise RuntimeError("slot failed")
        QTimer.singleShot(0, bad)
        QTimer.singleShot(10, lambda: qWarning("a qt warning"))
        QTimer.singleShot(50, app.quit)
        blackbox.note(f"event loop ended, exit code {app.exec()}")
    """)
    out = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=60)
    err = out.stderr
    assert "started, pid" in err
    assert "RuntimeError: slot failed" in err
    assert "Qt warning: a qt warning" in err
    assert "event loop ended, exit code 0" in err
    assert err.rstrip().endswith("exited")
