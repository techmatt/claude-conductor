"""Prompt 153: six planner/executor frictions from fractals sessions 10-11: a `memory_note`
read, a `depends_on` on a later item refused, a restart's cut from the run log, a companion
repo's commit announced, the self_audit owed-check line, the picker-round design rule."""

import io
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from conftest import git  # noqa: E402
from test_planner_mcp import alive  # noqa: E402

from conductor import ask_server, audits, daemon_machine, memory_notes, planner_mcp, runlog, state  # noqa: E402
from conductor.util import stamp  # noqa: E402
from conductor.preambles import texts


def server_call(env, tool: str, args: dict) -> str:
    alive(env)
    return planner_mcp.PlannerServer([env.control]).call(tool, {"project": "test", **args})


def test_memory_note_reads_a_note_and_an_edit_miss_quotes_it(env):
    mem = memory_notes.memory_dir(env.repo)
    mem.mkdir(parents=True, exist_ok=True)
    note = "---\nname: cli-has-no-dunder-main\n---\n\nThe cli has no __main__; run the cli by its script.\n"
    (mem / "cli-has-no-dunder-main.md").write_text(note, encoding="utf-8")
    (mem / "MEMORY.md").write_text("- [Cli](cli-has-no-dunder-main.md) — no __main__\n", encoding="utf-8")
    text = server_call(env, "memory_note", {"repo": "code", "note": "cli-has-no-dunder-main", "op": "read"})
    assert text.endswith(note) and "MEMORY.md: - [Cli](cli-has-no-dunder-main.md) — no __main__" in text
    with pytest.raises(planner_mcp.Refused, match="no note nope; notes: cli-has-no-dunder-main"):
        server_call(env, "memory_note", {"repo": "code", "note": "nope", "op": "read"})
    assert not list((env.control / memory_notes.ROOT).glob("*.md"))       # a read writes no request
    with pytest.raises(memory_notes.NoteRefused) as exc:
        memory_notes.apply({"code": env.repo}, {"repo": "code", "note": "cli-has-no-dunder-main", "op": "edit",
                                                "edits": [{"old": "cli ", "new": "x"}]}, "")
    assert "occurs 2 times" in str(exc.value) and str(exc.value).endswith("The note now:\n" + note)
    assert memory_notes.quote("abcdef", 4) == "abcd\n… (2 more characters)"


def test_a_depends_on_naming_a_later_item_in_its_queue_is_refused(env):
    env.queue("010_a", "do it")
    env.queue("011_b", "do it")
    with pytest.raises(planner_mcp.Refused) as exc:
        server_call(env, "queue_item", {"repo": "code", "name": "010_a", "body": "do it",
                                        "meta": {"depends_on": "011"}})
    said = str(exc.value)
    assert "`011` names 011_b, later in code's queue than 010_a" in said and "Nothing was written" in said
    assert "Queue it after 011_b instead" in said and "`reorder: code" in said
    assert "depends_on" not in (env.control / "queue" / "code" / "010_a.md").read_text(encoding="utf-8")
    from conductor.events import EventLog
    log = EventLog(env.cfg.events_db)
    try:
        view = state.scan(env.cfg, log)
    finally:
        log.close()
    assert state.later_in_queue(view, "code", "012_c", ["011_b", "010"]) == []     # earlier: fine
    assert state.later_in_queue(view, "code", "009_z", ["010", "code/011_b"]) == [("010", "code/010_a"),
                                                                                  ("code/011_b", "code/011_b")]


def _line(kind: str, at: str) -> str:
    content = [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}] if kind == "result" else \
        [{"type": "tool_use", "id": "t", "name": "Bash", "input": {}}]
    return json.dumps({"type": "user" if kind == "result" else "assistant", "timestamp": at,
                       "message": {"content": content}})


def test_a_cut_is_dated_by_the_logs_last_tool_result_not_its_mtime(tmp_path, monkeypatch):
    log = tmp_path / "run.log"
    log.write_text("\n".join([_line("use", "2026-11-28T16:54:00Z"), _line("result", "2026-11-28T16:58:00Z"),
                              _line("result", "2026-11-28T17:05:30Z"), _line("use", "2026-11-28T17:05:40Z"),
                              '{"type": "user", "tim']) + "\n", encoding="utf-8")   # a line cut mid-write
    started = datetime(2026, 11, 28, 16, 54, tzinfo=timezone.utc)
    os.utime(log, (started.timestamp(), started.timestamp()))       # Windows: mtime left at the open
    rec = {"log": str(log), "started": stamp(started.astimezone())}
    assert daemon_machine.cut_time(rec) == datetime(2026, 11, 28, 17, 5, 30, tzinfo=timezone.utc)
    monkeypatch.setattr(runlog, "TAIL_BYTES", 40)                   # past the tail: the whole log is read
    assert runlog.last_result_time(log) == datetime(2026, 11, 28, 17, 5, 30, tzinfo=timezone.utc)
    log.write_text(_line("use", "2026-11-28T16:55:00Z") + "\n", encoding="utf-8")
    os.utime(log, (started.timestamp() + 60, started.timestamp() + 60))
    assert daemon_machine.cut_time(rec) == started + timedelta(minutes=1)       # no result: the mtime
    assert daemon_machine.cut_time({"log": str(tmp_path / "gone.log"), "started": rec["started"]}) == started


def test_a_commit_in_a_companion_repo_is_announced_once(env):
    server = ask_server.Server(env.control, "other/009_p", 10, None, out=io.StringIO())
    assert set(server._siblings) == {"code"} and server._landed() == ""
    (env.repo / "beside.txt").write_text("x\n", encoding="utf-8")
    git(env.repo, "add", "beside.txt")
    git(env.repo, "commit", "-qm", "108: pin the build")
    head = git(env.repo, "rev-parse", "HEAD").strip()
    text, err = server.progress({"note": "working"})
    assert not err and f"Landed beside you: code {head[:9]} (108: pin the build)." in text
    assert "Landed" not in server.progress({"note": "again"})[0]                 # said once
    own = ask_server.Server(env.control, "code/009_p", 10, None, out=io.StringIO())
    assert own._siblings == {}                                                   # its own repo is not a companion


def test_the_self_audit_and_picker_round_lines():
    text = audits.template_text("self_audit")
    assert "would outlast your own time limit is not yours to run" in text and "restricted read" in text
    assert "in a picker round,\nkeep the build and draw the change as a candidate" in texts()["full"]
