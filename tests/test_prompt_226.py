"""Prompt 226: `wait_for` ends when the work it waits on has already ended: a `start` job's log
without its pid, a subagent that finished before the call, a log nothing writes."""

import json
import sys
import threading
import time

import pytest
from mcp_client import Client

from conductor import ask_server, launched, procs, talk, waitfor

ITEM = "code/226_x"
PY = sys.executable.replace("\\", "/")


@pytest.fixture
def server(env, tmp_path):
    return ask_server.Server(env.control, ITEM, 10, None, out=None, workdir=tmp_path)


@pytest.fixture
def stdio(env, tmp_path):
    """The real server, over its pipe."""
    c = Client(command=[sys.executable, "-m", "conductor.ask_server", "--control", str(env.control), "--item", ITEM,
                        "--workdir", str(tmp_path)])
    c.start()
    yield c
    c.close()


def wait(server, **args) -> str:
    text, err = server.wait_for({"every": 0.05, **args}, threading.Event())
    assert not err, text
    return text


def launch(env, aid: str) -> None:
    talk.hook(env.control, ITEM, {"tool_name": "Agent", "tool_input": {}, "tool_response": {
        "status": "async_launched", "agentId": aid}})


def resume(env, aid: str) -> None:
    talk.hook(env.control, ITEM, {"tool_name": "SendMessage", "tool_input": {"to": aid},
                                  "tool_response": json.dumps({"success": True, "resumedAgentId": aid})})


def finish(env, aid: str) -> None:
    talk.note_subagent(env.control, ITEM, {"agent_id": aid, "agent_type": "Explore"})


def shell(env, command: str, **given) -> None:
    talk.hook(env.control, ITEM, {"tool_name": "Bash", "tool_input": {"command": command, **given}, "tool_response": {}})


# ---------------------------------------------------------------- 1: a `start` job's log
@pytest.mark.slow
def test_a_log_wait_ends_with_its_start_job_over_stdio(stdio):
    text, err = stdio.call("start", {"command": "echo one; echo two; sleep 5; echo three; exit 4", "log": "out/job.log"})
    assert not err, text
    began = time.time()
    text, err = stdio.call("wait_for", {"log": "out/job.log", "line": "^ALL DONE", "every": 1, "minutes": 2})
    assert not err and time.time() - began < 30, text
    assert "The job writing this log ended: pid " in text and "no line matches `line`" in text, text
    assert "one\n  two\n  three" in text
    if procs.WINDOWS:
        assert "with code 4" in text
    stdio.call("start", {"command": "echo one; sleep 2; echo ALL DONE", "log": "out/last.log"})     # printed last
    text, _ = stdio.call("wait_for", {"log": "out/last.log", "line": "^ALL DONE", "every": 60, "minutes": 0.3})
    assert "has the line: ALL DONE" in text, text


def job(server, monkeypatch, tmp_path, alive: list[bool], name="job.log", command="make"):
    log = (tmp_path / name).resolve()
    server._jobs.append((log, procs.Detached(4242, 1.0), command, time.time()))
    monkeypatch.setattr(procs, "alive", lambda pid, created: alive[0])
    monkeypatch.setattr(procs, "group_pids", lambda d: {4242} if alive[0] else set())
    return log


def test_a_line_written_as_the_job_ends_still_wins(server, monkeypatch, tmp_path):
    alive = [True]
    log = job(server, monkeypatch, tmp_path, alive)
    log.write_text("step\n", encoding="utf-8")

    def gone(pid, created):         # it prints the line and exits between the two looks
        log.write_text("step\nALL DONE\n", encoding="utf-8")
        return False
    monkeypatch.setattr(procs, "alive", gone)
    alive[0] = False
    assert "has the line: ALL DONE" in wait(server, log="job.log", line="ALL DONE", minutes=1)


def test_a_running_job_and_a_later_writer_are_waited_for(server, env, monkeypatch, tmp_path):
    alive = [True]
    log = job(server, monkeypatch, tmp_path, alive)
    log.write_text("step\n", encoding="utf-8")
    assert wait(server, log="job.log", line="x", minutes=0.005).startswith("Nothing yet")
    alive[0] = False
    shell(env, "tail -f job.log", run_in_background=True)                   # reading it is not writing it
    assert "The job writing this log ended" in wait(server, log="job.log", line="x", minutes=1)
    shell(env, "cargo test >> 'job.log' 2>&1", run_in_background=True)      # relaunched from the shell
    assert wait(server, log="job.log", line="x", minutes=0.005).startswith("Nothing yet")


# ---------------------------------------------------------------- 2: a subagent that had finished
def test_waits_on_a_finished_agent_cost_nothing_over_stdio(env, stdio):
    launch(env, "a1b2c3d4")
    finish(env, "a1b2c3d4")
    began = time.time()
    for _ in range(2):          # Claude Code runs one message's calls one after another
        text, err = stdio.call("wait_for", {"agent": "a1b2c3d4", "minutes": 2})
        assert not err and text.startswith("Subagent a1b2c3d4 (Explore) had already finished at "), text
        assert "resume it with SendMessage" in text
    assert time.time() - began < 15


def test_a_resumed_agent_is_waited_for_again(server, env):
    launch(env, "a1b2c3d4")
    launched.note_start(env.control, ITEM, {"agent_id": "a1b2c3d4"})        # both hooks see one run
    assert wait(server, agent="a1b2c3", minutes=0.005).startswith("Nothing yet")
    finish(env, "a1b2c3d4")
    assert "had already finished" in wait(server, agent="a1b2c3", minutes=1)
    resume(env, "a1b2c3d4")                                                 # SubagentStart still to come
    assert wait(server, agent="a1b2c3", minutes=0.005).startswith("Nothing yet")
    timer = threading.Timer(0.2, finish, (env, "a1b2c3d4"))
    timer.start()
    assert "finished after" in wait(server, agent="a1b2c3", minutes=1)
    timer.join()


def test_a_finished_agent_beside_a_path_is_said_once(server, env, tmp_path):
    launch(env, "a1b2c3d4")
    finish(env, "a1b2c3d4")
    args = {"path": "there", "agent": "a1b2c3d4"}
    text = wait(server, **args, minutes=1)
    assert "had already finished" in text and "there does not exist yet; call again to wait on that" in text
    assert wait(server, **args, minutes=0.005).startswith("Nothing yet")    # told: the path is what is left
    (tmp_path / "there").touch()
    assert "exists" in wait(server, **args, minutes=1)


def test_any_returns_at_once_only_when_none_can_be_running(server, env, tmp_path):
    assert wait(server, agent="any", minutes=1).startswith("No subagent is running")
    launch(env, "a1b2c3d4")
    launch(env, "e5f6a7b8")
    finish(env, "a1b2c3d4")
    assert wait(server, agent="any", minutes=0.005).startswith("Nothing yet")       # one still runs
    talk.hook(env.control, ITEM, {"tool_name": "TaskStop", "tool_input": {}, "tool_response": {     # no SubagentStop
        "task_id": "e5f6a7b8", "task_type": "local_agent"}})
    assert wait(server, agent="any", minutes=1).startswith("No subagent is running")
    assert wait(server, agent="any", path="late", minutes=0.005).startswith("Nothing yet")      # the path may come
    talk.hook(env.control, ITEM, {"tool_name": "Workflow", "tool_input": {}, "tool_response": {}})
    assert wait(server, agent="any", minutes=0.005).startswith("Nothing yet")       # its agents come and go


# ---------------------------------------------------------------- 3: a log nobody writes
def test_a_log_nothing_writes_ends_after_the_grace(server, env, monkeypatch, tmp_path):
    monkeypatch.setattr(waitfor, "MISSING_SECONDS", 0.2)
    text = wait(server, log="out/refused.log", line="EXIT", minutes=1)
    assert "nothing is known to be writing it" in text
    (tmp_path / "quiet.log").write_text("step 1\n", encoding="utf-8")       # there: waited for, however quiet
    assert wait(server, log="quiet.log", line="EXIT", minutes=0.01).startswith("Nothing yet")


@pytest.mark.parametrize("writer", ["shell", "variable", "agent", "start"])
def test_a_log_something_may_still_write_is_waited_for(server, env, monkeypatch, tmp_path, writer):
    monkeypatch.setattr(waitfor, "MISSING_SECONDS", 0.05)
    if writer == "shell":           # its log comes only after the build
        shell(env, "cargo build && ./sim > out/late.log", run_in_background=True)
    elif writer == "variable":
        shell(env, "for a in x late; do ./sim > out/$a.log; done &")
    elif writer == "agent":
        launch(env, "a1b2c3d4")
    else:
        job(server, monkeypatch, tmp_path, [True], "other.log", "python arms.py")
    assert wait(server, log="out/late.log", line="EXIT", minutes=0.01).startswith("Nothing yet")


def test_a_foreground_shell_call_is_no_writer(env):
    shell(env, "grep -c x out/a.log && echo ok 2>&1")
    assert launched.shells(env.control, ITEM) == []


def test_the_subagent_start_hook_is_wired():
    hooks = json.loads(talk.hook_settings("python", "c", ITEM))["hooks"]
    assert hooks["SubagentStart"][0]["hooks"][0]["args"][:3] == ["-m", "conductor.talk", "substart"]
