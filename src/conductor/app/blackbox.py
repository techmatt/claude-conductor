"""The app's flight recorder: every way it can end leaves a line in its output.

The app's stdout and stderr are its log (`.conductor/app.out.log` of the first control
folder when it was started detached). `arm` writes a start line, then: a native crash's
stack (`faulthandler`), any uncaught Python exception with its traceback (main thread,
other threads, and Qt slots, which PySide6 hands to `sys.excepthook`), Qt's own warnings
and fatal errors, and an exit line from `atexit`. `note` adds a breadcrumb (a project
removed, a quit asked for). A start line with no exit line after it means the process
was killed from outside (Task Manager, `restart_all`'s kill) or died natively: the
`faulthandler` stack, if any, says which.
"""

from __future__ import annotations

import atexit
import faulthandler
import os
import sys
import threading
import traceback
from datetime import datetime

_stream = None


def stamp(at: datetime | None = None) -> str:
    """`10:35:43am Dec 20`: seconds, since a crash and its cause can be moments apart."""
    at = at or datetime.now()
    return f"{at.hour % 12 or 12}:{at.minute:02d}:{at.second:02d}{'am' if at.hour < 12 else 'pm'} {at:%b} {at.day}"


def note(text: str) -> None:
    """One line, `app: <time> <text>`, flushed at once (the next moment may be a crash)."""
    s = _stream or sys.stderr
    if s is None:                                   # pythonw: nowhere to write
        return
    try:
        s.write(f"app: {stamp()} {text}\n")
        s.flush()
    except (OSError, ValueError):
        pass


def _excepthook(kind, value, tb) -> None:
    note("uncaught exception:\n" + "".join(traceback.format_exception(kind, value, tb)).rstrip())


def _thread_hook(args) -> None:
    if args.exc_type is SystemExit:
        return
    name = args.thread.name if args.thread else "?"
    note(f"uncaught exception in thread {name}:\n"
         + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)).rstrip())


def _qt_handler(mode, context, message) -> None:
    from PySide6.QtCore import QtMsgType
    if mode == QtMsgType.QtDebugMsg or mode == QtMsgType.QtInfoMsg:
        return
    where = f" ({context.file}:{context.line})" if context.file else ""
    note(f"Qt {mode.name.removeprefix('Qt').removesuffix('Msg').lower()}: {message}{where}")


def arm(stream=None, qt: bool = True) -> None:
    """Install every recorder on `stream` (default: stderr). Safe to call again."""
    global _stream
    _stream = stream or sys.stderr
    if _stream is None:
        return
    try:
        faulthandler.enable(_stream, all_threads=True)
    except (RuntimeError, ValueError, OSError, AttributeError):   # a stream with no usable fileno
        pass
    sys.excepthook = _excepthook
    threading.excepthook = _thread_hook
    if qt:
        from PySide6.QtCore import qInstallMessageHandler
        qInstallMessageHandler(_qt_handler)
    atexit.register(lambda: note("exited"))
    note(f"started, pid {os.getpid()}: {' '.join(sys.argv[1:]) or '(no arguments)'}")
