"""162: a stream line of an unexpected shape never takes a daemon down, an optional check that
raises is one warning and the tick goes on, and a daemon that crashed is named at the next start."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys

import pytest

from conductor import cli, config, daemon, daemon_crash, planner_read, procs, runlog, state
from conductor.app import heartbeat, streamlog

# helium-hustle 189's line 4516 (Dec 1), cut: a `system` line whose `message` is a string.
DENIED = {"type": "system", "subtype": "permission_denied", "tool_name": "Bash", "tool_use_id": "toolu_x",
          "decision_reason_type": "classifier", "decision_reason": "dangerous rm",
          "message": "Dangerous rm operation detected in `rm -f $R/*.txt`.", "uuid": "u", "session_id": "s"}


def _use(call: str) -> dict:
    return {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
        {"type": "tool_use", "id": call, "name": "mcp__conductor__wait_for", "input": {}}]}}


def test_open_wait_reads_past_lines_of_an_unexpected_shape(tmp_path):
    log = tmp_path / "x.log"
    odd = [DENIED, "a tool_ string", ["tool_", 1], {"type": "user", "message": {"content": "tool_result text"}},
           {"type": "user", "message": {"content": ["tool_result", 3]}},
           {"type": "tool_progress", "tool_name": "mcp__conductor__wait", "parent_tool_use_id": "w",
            "elapsed_time_seconds": "soon"}]
    log.write_text("".join(json.dumps(x) + "\n" for x in [_use("t1"), *odd]), encoding="utf-8")
    assert runlog.open_wait(log) == {"id": "w", "tool": "mcp__conductor__wait", "seconds": 0.0}
    assert runlog.message_content(DENIED) == [] and runlog.message_content("x") == []
    assert streamlog._render_obj(DENIED) == [] and streamlog._render_obj("x") == []
    assert streamlog._render_obj({"type": "assistant", "message": "text"}) == []


def test_an_optional_check_that_raises_is_one_warning_and_the_tick_goes_on(env, monkeypatch):
    calls = []

    def boom():
        calls.append(1)
        return {}["missing"]

    monkeypatch.setattr(env.d, "check_hung_waits", boom)
    reached = []
    monkeypatch.setattr(env.d, "process_merges", lambda: reached.append(1))
    env.d.tick()
    env.d.tick()
    assert len(calls) == 2 and len(reached) == 2
    warns = [e for e in env.events("warning") if e.detail.get("check") == "hung-wait"]
    assert len(warns) == 1
    assert warns[0].detail["error"] == "KeyError: 'missing'" and "test_prompt_162.py" in warns[0].detail["where"]


def test_an_oserror_in_an_optional_check_still_recovers_in_place(env, monkeypatch):
    monkeypatch.setattr(env.d, "sample_memory", lambda: (_ for _ in ()).throw(PermissionError("held")))
    with pytest.raises(PermissionError):
        env.d.tick()


def _dead_pid() -> tuple[int, float | None]:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    created = procs.create_time(p.pid)
    p.wait()
    return p.pid, created


def test_a_crashed_daemon_keeps_its_lock_and_the_next_start_names_the_error(env, monkeypatch, capsys):
    env.d.log.close()
    d = daemon.Daemon(config.load(env.control), echo=None, notifier=env.notifier)
    d._load.sample = lambda owned: None
    monkeypatch.setattr(d, "tick", lambda: {}.get("x").get("y"))
    with pytest.raises(AttributeError):
        d.run_forever()
    lock = env.cfg.state_dir / "daemon.json"
    rec = json.loads(lock.read_text(encoding="utf-8"))
    assert rec["error"] == "AttributeError: 'NoneType' object has no attribute 'get'"
    assert rec["error_where"].startswith("test_prompt_162.py:") and rec["error_at"]
    # Its process is gone (here it is this test's own, so stand a dead pid in): the app sees a death.
    rec["pid"], rec["create_time"] = _dead_pid()
    lock.write_text(json.dumps(rec), encoding="utf-8")
    info = state.daemon_info(env.cfg)
    assert info.died and info.error == rec["error"]
    assert "on AttributeError" in heartbeat.Heartbeats(mono=iter([0, 100]).__next__).check("p", info).body

    d2 = daemon.Daemon(config.load(env.control), echo=None, notifier=env.notifier)
    d2._load.sample = lambda owned: None
    d2.acquire()
    d2.startup()
    try:
        start = d2.log.last("daemon_start")
        assert start.detail["previous_error"] == rec["error"] and start.detail["previous_end"] == rec["error_at"]
        died = d2.log.last("daemon_died")
        assert died.detail["error"] == rec["error"] and died.detail["note"].startswith("it ended on an error")
        info = state.daemon_info(env.cfg)
        assert info.alive and info.previous["error"] == rec["error"]
        cli.cmd_status(argparse.Namespace(control=str(env.control)))
        out = capsys.readouterr().out
        assert "the previous daemon run ended abnormally at" in out and rec["error"] in out
        log = d2.log
        assert "ended abnormally" in planner_read.daemon_line(env.cfg, log)
    finally:
        d2.release()
    assert not lock.exists()        # a clean stop still removes it


def test_a_death_with_no_record_takes_the_traceback_that_ends_the_out_log(tmp_path):
    out = tmp_path / "daemon.out.log"
    out.write_text("started\nTraceback (most recent call last):\n  File \"x.py\", line 1, in f\n"
                   "AttributeError: 'str' object has no attribute 'get'\n", encoding="utf-8")
    assert daemon_crash.out_log_error(out) == "AttributeError: 'str' object has no attribute 'get'"
    with open(out, "a", encoding="utf-8") as fh:
        fh.write("12:00pm #5 daemon_start\n")
    assert daemon_crash.out_log_error(out) is None
    assert daemon_crash.out_log_error(tmp_path / "none.log") is None
