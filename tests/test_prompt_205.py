"""Prompt 205: a pid wait ends with its job (a leftover helper or an idle child holds nothing),
a line wait reads through color codes, `review: all` gives short reports whole while they fit,
a due retro's line carries its front-matter, conductor's own messages are labelled so."""

import io
import re
import sys
import threading
import time
from pathlib import Path

import pytest

from conductor import ask_server, planner_read, procs, review, session, state, talk, waitfor

from test_planner_mcp import alive, call
from test_prompt_107 import fin
from test_prompt_202 import finish

PY = Path(sys.executable).as_posix()


def start(tmp_path, command: str):
    server = ask_server.Server(tmp_path, "code/205_x", 10, None, out=io.StringIO(), workdir=tmp_path)
    text, err = server.start({"command": command, "log": "out/job.log"})
    assert not err, text
    return server, int(text.split("pid ")[1].split(",")[0])


def wait_ended(server, pid: int, seconds: float = 30):
    end = time.time() + seconds
    while procs.alive(pid, server._started[pid].create_time):
        assert time.time() < end, "the job's shell never ended"
        time.sleep(0.1)


def child(tmp_path, name: str, code: str) -> str:
    (tmp_path / name).write_text(code, encoding="utf-8")
    return f'"{PY}" {name}'


# ---------------------------------------------------------------- 1: a pid wait ends with its job
@pytest.mark.slow
def test_a_sleeping_leftover_does_not_hold_the_wait_and_the_exit_code_comes(tmp_path, monkeypatch):
    monkeypatch.setattr(waitfor, "IDLE_SECONDS", 2.0)
    server, pid = start(tmp_path, f"{child(tmp_path, 'idle.py', 'import time; time.sleep(120)')} & sleep 1; exit 3")
    try:
        text, err = server.wait_for({"pid": pid, "every": 0.5, "minutes": 0.5}, threading.Event())
        assert not err and f"pid {pid} has exited" in text and "idle, which `stop` ends" in text, text
        if procs.WINDOWS:
            assert "with code 3" in text
    finally:
        server.stop({"pid": pid})


@pytest.mark.slow
def test_a_child_doing_the_work_is_waited_for(tmp_path, monkeypatch):
    monkeypatch.setattr(waitfor, "IDLE_SECONDS", 5.0)     # a loaded box can stall a start for seconds
    busy = "import time\nend = time.time() + 8\nwhile time.time() < end: sum(range(10000))\nopen('done.txt', 'w').write('x')\n"
    server, pid = start(tmp_path, f"{child(tmp_path, 'busy.py', busy)} & sleep 0.2")
    text, err = server.wait_for({"pid": pid, "every": 0.5, "minutes": 1}, threading.Event())
    assert not err and "nothing it started still runs" in text, text
    assert (tmp_path / "done.txt").exists()


def test_a_known_helper_holds_nothing_and_the_last_look_never_says_running(tmp_path, monkeypatch):
    group = procs.Detached(4242, 1.0)
    monkeypatch.setattr(procs, "alive", lambda pid, created: False)
    monkeypatch.setattr(procs, "group_pids", lambda d: {7})
    monkeypatch.setattr(procs, "name", lambda pid: "VCTIP.EXE")
    assert "it left VCTIP.EXE, idle" in waitfor.PidTarget(4242, group).check()
    monkeypatch.setattr(procs, "name", lambda pid: "rustc.exe")
    monkeypatch.setattr(procs, "work_done", lambda pids: {7: (1.0, 5)})
    assert waitfor.PidTarget(4242, group).check() is None           # not known idle yet: still waited for
    monkeypatch.setattr(procs, "group_pids", lambda d: set())       # it ended after the last look (476)
    assert "has exited" in waitfor.PidTarget(4242, group).state()


def test_the_wait_looks_once_more_as_its_minutes_end(tmp_path):
    server = ask_server.Server(tmp_path, "code/205_y", 10, None, out=io.StringIO(), workdir=tmp_path)
    looks = []

    class Late:
        def check(self):
            looks.append(1)
            return "it ended" if len(looks) > 1 else None

        def state(self):
            return "still running"

    text, _ = server._wait_for(Late(), {"minutes": 0.02, "every": 50}, threading.Event(), None)
    assert text.startswith("it ended")


# ---------------------------------------------------------------- 2: a colored line
def test_a_line_wait_matches_through_color_codes(tmp_path):
    log = tmp_path / "preview.log"
    log.write_bytes("  \x1b[32m➜\x1b[39m  \x1b[1mLocal\x1b[22m:   \x1b[36mhttp://localhost:\x1b[1m5173\x1b[22m/\x1b[39m\n"
                    .encode("utf-8"))
    hit = waitfor.LogTarget(log, re.compile(r"Local:\s+http://localhost:5173/")).check()
    assert hit and "Local:   http://localhost:5173/" in hit and "\x1b" not in hit
    log.write_bytes(b"\x1b[0m\x1b[1m\x1b[31merror\x1b[0m\x1b[1m: could not compile\x1b[0m\n")
    target = waitfor.LogTarget(log, re.compile("Local:"), re.compile(waitfor.FAIL_DEFAULT))
    assert waitfor.FAIL_MARK in target.check()


# ---------------------------------------------------------------- 3: short reports whole in `review: all`
def report(n: int, size: int) -> str:
    return f"status: done\n\n# {n} — a feature\n\n## Findings\n\n" + f"finding {n} in words\n" * (size // 21) + f"last of {n}\n"


def test_review_all_gives_three_short_reports_whole_in_one_answer(env):
    for n in (1, 2, 3):
        finish(env, f"00{n}_x", report(n, 3000))
    alive(env)
    text, err = call(env, "signal", {"lines": ["review: all"]})
    assert not err and all(f"last of {n}" in text for n in (1, 2, 3)), text[-600:]
    assert "[part 1 of" not in text and "Other sections:" not in text


def test_past_its_cap_review_all_gives_briefs_and_a_long_one_is_always_a_brief(env, tmp_path):
    for n in range(1, 8):
        finish(env, f"00{n}_x", report(n, 9000 if n == 1 else 3000))
    text = review.render(env.d.cfg, state.scan(env.d.cfg, env.d.log), "signals/x", root=tmp_path).text
    whole = [n for n in range(1, 8) if f"last of {n}\n" in text]
    assert whole == [2, 3, 4, 5, 6] and text.count("Other sections:") == 2
    assert len(text.encode("utf-8")) < planner_read.REVIEW_CAP


def test_a_brief_keeps_a_retros_about_conductor():
    text = "status: done\n\n## Summary\ns\n\n## About conductor\n- one change\n"
    assert "- one change" in planner_read.brief(text) and "- Summary (" in planner_read.brief(text)


# ---------------------------------------------------------------- 4: a due retro's front-matter
def test_a_due_retro_names_its_front_matter(env):
    fin(env, "001_a", status="partial")
    line = session.workflow_retro(env.d.log, state.scan(env.d.cfg, env.d.log), "code")
    assert "**due**" in line and "`resume: code/001_a`, `template: self_audit`" in line


# ---------------------------------------------------------------- 7: whose message it is
def test_conductors_own_messages_are_not_matts():
    auto = {"id": 5, "by": "conductor", "text": "memory is low"}
    matt = {"id": 6, "by": "planner", "text": "stop the sweep"}
    text = talk.context_text([auto])
    assert "MESSAGE #5 from conductor itself" in text and "from Matt" not in text and "never credit it to Matt" in text
    both = talk.context_text([auto, matt])
    assert "MESSAGE #6 from Matt via planner" in both and "bar what is marked as from conductor itself" in both
    assert "from Matt" in talk.context_text([{**auto, "kind": "amend"}])
