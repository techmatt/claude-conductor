"""Prompt 155: a hung wait must not cost an item its run. fractals 124 and 125 sat two hours in
`wait_for` after their work finished: a `git` the 153 `_landed` line starts from the call's
thread inherited the server's stdin pipe, and on Windows it blocks while the main thread
reads it. Fixed at the cause, capped by a supervisor, and escalated by the daemon."""

import io
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import until

from conductor import ask_server, daemon_hung, procs, runlog, talk, waitfor
from conductor import git as git_mod

ROOT = Path(__file__).resolve().parents[1]


def _server_proc(control: Path, item: str, workdir: Path) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "conductor.ask_server", "--control", str(control), "--item", item,
                             "--workdir", str(workdir)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True, encoding="utf-8", cwd=ROOT)


def _rpc(p: subprocess.Popen, obj: dict) -> None:
    p.stdin.write(json.dumps(obj) + "\n")
    p.stdin.flush()


def _reply(p: subprocess.Popen, seconds: float) -> str | None:
    got: list[str] = []
    t = threading.Thread(target=lambda: got.append(p.stdout.readline()), daemon=True)
    t.start()
    t.join(seconds)
    return got[0] if got else None


def test_wait_for_over_stdio_returns_with_a_companion_repo(env):
    """The repro: the real server over a pipe, a companion repo (so `_landed` runs git), a
    log whose done line is already written. Before the fix the reply never came."""
    log = env.repo / "out" / "fastlane.log"
    log.parent.mkdir()
    log.write_text("....\n3 passed\nEXIT 0\n", encoding="utf-8")
    p = _server_proc(env.control, "other/009_p", env.repo)
    try:
        _rpc(p, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        assert _reply(p, 15)
        _rpc(p, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "wait_for", "arguments": {
            "log": "out/fastlane.log", "line": "^EXIT", "fail": "", "every": 1, "minutes": 1}}})
        line = _reply(p, 10)
        assert line, "wait_for never replied"
        assert "EXIT 0" in json.loads(line)["result"]["content"][0]["text"]
    finally:
        p.kill()


class _Stuck:
    """A target whose check never returns (what the inherited-stdin git did)."""
    def __init__(self):
        self.gate = threading.Event()

    def check(self):
        self.gate.wait()

    def state(self):
        return "stuck"


@pytest.fixture
def stuck(env, monkeypatch):
    monkeypatch.setattr(ask_server, "POLL_SECONDS", 0.05)
    monkeypatch.setattr(ask_server, "HARD_GRACE", 0.3)
    monkeypatch.setattr(ask_server, "STUCK_SECONDS", 0.2)
    target = _Stuck()
    monkeypatch.setattr(waitfor, "target", lambda args, workdir, read, groups=None: (target, None))
    out = io.StringIO()
    yield ask_server.Server(env.control, "code/009_p", 10, None, out=out), out
    target.gate.set()


def _call(server, args: dict) -> tuple[dict, float]:
    started = time.time()
    server._call(7, args, threading.Event(), None, server.wait_for)
    return json.loads(server.out.getvalue().splitlines()[-1]), time.time() - started


def test_a_stuck_wait_for_hands_back_by_its_hard_cap(stuck):
    server, _ = stuck
    reply, took = _call(server, {"path": "x", "every": 0.05, "minutes": 0.01})     # 0.6s + 0.3s grace
    assert took < 5 and reply["id"] == 7
    assert "conductor ended it" in reply["result"]["content"][0]["text"]


def test_a_pending_message_ends_a_stuck_wait(stuck):
    server, _ = stuck
    box = talk.mail_dir(server.control, server.item)
    box.mkdir(parents=True)
    (box / "1.json").write_text(json.dumps({"text": "stop and report"}), encoding="utf-8")
    reply, took = _call(server, {"path": "x", "minutes": 20})
    text = reply["result"]["content"][0]["text"]
    assert took < 5 and "A message from conductor is waiting" in text and "stuck" in text
    assert "1.json" in server._announced


def test_a_healthy_wait_for_still_answers_through_the_supervisor(env):
    (env.repo / "done.txt").write_text("x", encoding="utf-8")
    server = ask_server.Server(env.control, "code/009_p", 10, None, out=io.StringIO(), workdir=env.repo)
    server._call(3, {"path": "done.txt", "every": 0.05, "minutes": 1}, threading.Event(), None, server.wait_for)
    assert "exists" in json.loads(server.out.getvalue().splitlines()[-1])["result"]["content"][0]["text"]


def _wait_lines(call: str, seconds: float) -> str:
    use = {"type": "assistant", "parent_tool_use_id": None, "message": {"content": [
        {"type": "tool_use", "id": call, "name": "mcp__conductor__wait_for", "input": {"agent": "a1"}}]}}
    beat = {"type": "tool_progress", "tool_use_id": f"{call}-heartbeat-0", "tool_name": "mcp__conductor__wait_for",
            "parent_tool_use_id": call, "elapsed_time_seconds": seconds, "heartbeat": True}
    return json.dumps(use) + "\n" + json.dumps(beat) + "\n"


def _result_line(call: str) -> str:
    return json.dumps({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": call, "content": "error: MCP server disconnected"}]}}) + "\n"


def test_open_wait_reads_heartbeats_and_results(tmp_path):
    log = tmp_path / "x.log"
    log.write_text(_wait_lines("t1", 90), encoding="utf-8")
    assert runlog.open_wait(log) == {"id": "t1", "tool": "mcp__conductor__wait_for", "seconds": 90.0}
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(_result_line("t1"))
    assert runlog.open_wait(log) is None
    assert runlog.open_wait(tmp_path / "gone.log") is None


def _hung_item(env, monkeypatch, call: str):
    monkeypatch.setattr(daemon_hung, "HUNG_EVERY", 0)
    monkeypatch.setattr(daemon_hung, "HUNG_NUDGE_MINUTES", 0)
    monkeypatch.setattr(daemon_hung, "HUNG_KILL_MINUTES", 0)
    env.queue("001_hung", env.hold())
    env.tick_until(lambda: "code/001_hung" in env.d.runs and env.d.runs["code/001_hung"].rec.get("pid"))
    run = env.d.runs["code/001_hung"]
    with open(run.rec["log"], "a", encoding="utf-8") as fh:
        fh.write(_wait_lines(call, 31 * 60))
    return run


def test_a_hung_wait_is_nudged_interrupted_then_the_executor_killed(env, monkeypatch):
    _hung_item(env, monkeypatch, "t9")
    env.d.check_hung_waits()
    first = env.events("hung_wait")
    assert [e.detail["action"] for e in first] == ["nudge"] and first[0].detail["minutes"] == 31
    assert "servers" not in first[0].detail                    # its tools are left alone
    env.tick_until(lambda: env.finished("code/001_hung"))      # the call stays open: killed
    assert [e.detail["action"] for e in env.events("hung_wait")] == ["nudge", "interrupt", "kill"]
    fin = env.finished("code/001_hung").detail
    assert fin["status"] == "red" and any("hung in `wait_for` for 31 min" in r for r in fin["reasons"])


def test_a_message_that_ends_the_call_keeps_the_tools(env, monkeypatch):
    run = _hung_item(env, monkeypatch, "t8")
    env.d.check_hung_waits()
    with open(run.rec["log"], "a", encoding="utf-8") as fh:
        fh.write(_result_line("t8"))
    env.d.check_hung_waits()
    assert [e.detail["action"] for e in env.events("hung_wait")] == ["nudge"]
    assert not env.events("kill") and "code/001_hung" in env.d.runs
    mail = talk.pending(env.control, "code/001_hung")
    assert mail and "Your tools still work" in mail[0].read_text(encoding="utf-8")
    env.release()
    env.tick_until(lambda: env.finished("code/001_hung"))


def test_mcp_servers_finds_the_conductor_server_among_an_executors_processes():
    child = ("import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)', "
             "'conductor.ask_server']); time.sleep(30)")
    parent = subprocess.Popen([sys.executable, "-c", child])
    try:
        found = until(lambda: daemon_hung.mcp_servers(parent.pid))
        assert parent.pid not in found    # a venv's python.exe is a launcher: it and its child
    finally:
        procs.kill_tree(parent.pid)


def test_git_never_hands_a_child_the_callers_stdin(env):
    assert git_mod.QUIET["stdin"] == subprocess.DEVNULL and git_mod.head(env.repo)
