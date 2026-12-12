"""Prompt 179: a watch's `notify:` is panel only; its `notify!:` (and a held tell) toasts.
A planner's or Matt's `notify:` still toasts."""

import pytest

from conductor import notify
from conductor.app import model
from conductor.events import Event


def test_note_toasts_a_watch_notify_only_when_urgent():
    assert notify.note("notify", "code/W1_watch", "code", {"text": "healthy", "by": "watch"}) is None
    urgent = notify.note("notify", "code/W1_watch", "code", {"text": "stuck", "by": "watch", "urgent": True})
    assert urgent is not None and urgent.body == "stuck"
    for by in ("planner", "matt", "cli", "conductor", None):
        assert notify.note("notify", None, None, {"text": "ping", "by": by}) is not None, by


def test_the_panel_says_note_not_toast_for_a_panel_only_one():
    ev = lambda d: Event(1, "2026-12-11T18:21:00", "notify", "code/W1_watch", "code", [], d)  # noqa: E731
    assert model.activity_text(ev({"text": "ok", "by": "watch"})).startswith("note: ok")
    assert model.activity_text(ev({"text": "x", "by": "watch", "urgent": True})).startswith("toast: x")


@pytest.mark.slow
def test_a_watch_status_notify_raises_no_toast_and_an_urgent_one_does(env, monkeypatch):
    from conductor import daemon_watch
    monkeypatch.setattr(daemon_watch, "WATCH_BODY", "{reason}\nFAKE note ## Actions"
                        "\\n- notify: 001_long is healthy, finish ~7:45pm"
                        "\\n- notify!: 001_long is stuck on a blocking question\n")
    env.queue("001_long", env.hold())
    env.signal("cli-1.signal", "by: cli\nwatch: now")
    env.tick_until(lambda: env.finished("code/W1_watch"))
    plain, urgent = env.events("notify")
    assert plain.detail["by"] == "watch" and not plain.detail.get("urgent")     # logged: the panel shows it
    assert urgent.detail["urgent"] is True
    bodies = " | ".join(f"{t} {b}" for t, b, _ in env.toasts)
    assert "blocking question" in bodies and "healthy" not in bodies
