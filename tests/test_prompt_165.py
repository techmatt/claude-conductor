"""Prompt 165 (helium-hustle session 22): a time budget is a target and none set is no limit,
`edit_state` appends without an anchor, `read` `match` finds a table row (the vocab), the stall
check fires after ~15 minutes of silence, warning checks run alone to a file."""

import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_planner_mcp import alive  # noqa: E402
from test_preamble import SHORT, render  # noqa: E402

from conductor import config, daemon, executor, planner_edit, planner_mcp, planner_read  # noqa: E402
from conductor.items import Item  # noqa: E402
from conductor.util import read_text  # noqa: E402
from conductor.preambles import texts

STATE = "# State\n\n## Paged\n\n- a\n- b\n  - b's note\n\n## Next\n\ntext\n"
VOCAB = ("# vocab\n\n| Phrase | What |\n|---|---|\n| **watch now** | Signal `watch: now`. |\n"
         "| **postmortem Y** | Y's events: what went wrong. |\n| **retry X** | after a watch now. |\n")


def flat(text: str) -> str:
    return " ".join(text.split())


def test_no_max_hours_is_no_time_limit_and_a_declared_one_is_a_target(env):
    none = flat(render(env, SHORT * 3))
    assert "there is no time limit: never drop a bar or a part for time" in none
    assert "it is not a budget" in none and "which limit it assumed and where it came from" in none
    declared = flat(render(env, SHORT * 3, max_hours=3.0))    # render launches it with 1h
    assert "Time budget: 1h, a target, not a ceiling to stop short of" in declared
    assert "which limit it assumed" in declared and "no time limit" not in declared
    item = Item("code", "001_a", env.control / "queue" / "code" / "001_a.md", num=1, body=SHORT)
    stage = flat(executor.build_stage_prompt(env.cfg, item, {"worktree": str(env.root / "wt"), "branch": "conductor/001_a", "base": "0" * 10}))
    assert "The prompt sets no time, so once launched there is no time limit" in stage
    paths = executor.RunPaths.for_item(env.cfg, item)
    resumed = executor.build_prompt(env.cfg, item, paths, 8, datetime(2026, 12, 2, 9), {},
                                    resume={"old": "a" * 10, "new": "b" * 10, "landed": 0})
    assert resumed.startswith("You have the lock now. The prompt sets no time, so there is no time limit")


def test_an_item_with_no_max_hours_is_killed_only_at_the_backstop(env):
    assert env.cfg.backstop_hours == 8.0 and config.Config.max_hours == 2.0
    env.queue("001_a", "FAKE report done")
    env.tick_until(lambda: env.d.runs or env.events("finish"))
    rec = next(iter(env.d.runs.values())).rec if env.d.runs else env.events("start")[-1].detail
    if env.d.runs:
        assert rec["backstop"] is True and rec["max_hours"] == max(env.cfg.max_hours, 8.0)
    assert daemon.kill_what({"backstop": True, "max_hours": 8}) == "the backstop 8h (no max_hours set)"
    assert daemon.kill_what({"max_hours": 1.5}) == "max_hours 1.5"


def test_append_adds_after_a_section_or_the_file_with_no_anchor():
    pairs, whole, said = planner_edit.append_edits("paged.md", STATE, "- c", "paged")
    assert not whole and said == "append to *Paged*"
    assert pairs == {"paged.md": [("  - b's note\n", "  - b's note\n- c\n")]}
    pairs, whole, said = planner_edit.append_edits("paged.md", STATE, "more")
    assert pairs == {"paged.md": [("text\n", "text\n\nmore\n")]}
    heading_only = "# P\n\n## Paged\n\n## Next\n\nx\n"
    pairs, _, _ = planner_edit.append_edits("paged.md", heading_only, "- c", "Paged")
    assert pairs == {"paged.md": [("## Paged\n", "## Paged\n\n- c\n")]}
    dup = "- x\n\n## A\n\n- x\n"            # the last line twice: the old side widens until unique
    pairs, _, _ = planner_edit.append_edits("f.md", dup, "- y")
    assert pairs == {"f.md": [("\n- x\n", "\n- x\n- y\n")]}
    with pytest.raises(planner_edit.Refused, match="no `## ` section"):
        planner_edit.append_edits("paged.md", STATE, "- c", "nowhere")
    with pytest.raises(planner_edit.Refused, match="needs text"):
        planner_edit.append_edits("paged.md", STATE, "\n")


def test_edit_state_appends_one_bullet_in_one_call(env):
    (env.control / "state.md").write_text(STATE, encoding="utf-8", newline="\n")
    alive(env)
    server = planner_mcp.PlannerServer([env.control], receipt_seconds=0)
    server.call("edit_state", {"project": "test", "file": "state.md", "append": "- c", "section": "Paged"})
    env.tick_until(lambda: env.events("request"))
    assert read_text(env.control / "state.md") == STATE.replace("  - b's note\n", "  - b's note\n- c\n")
    with pytest.raises(planner_mcp.Refused, match="`section` goes with `append`"):
        server.call("edit_state", {"project": "test", "file": "state.md", "content": "x", "section": "Paged"})
    with pytest.raises(planner_mcp.Refused, match="one of `edits`"):
        server.call("edit_state", {"project": "test", "file": "state.md", "content": "x", "append": "- d"})


def test_match_reads_one_table_row_under_its_header():
    text, err = planner_read.bullet_read(VOCAB, "postmortem", "planner-vocab.md")
    assert (text, err) == ("(planner-vocab.md, line 6)\n| Phrase | What |\n|---|---|\n"
                           "| **postmortem Y** | Y's events: what went wrong. |", False)
    text, err = planner_read.bullet_read(VOCAB, "watch now", "planner-vocab.md")   # first cell wins
    assert not err and text.endswith("| **watch now** | Signal `watch: now`. |")
    text, err = planner_read.bullet_read(VOCAB, "nowhere", "planner-vocab.md")
    assert err and text == "'nowhere' is nowhere in planner-vocab.md"
    text, err = planner_read.read(None, "vocab", match="postmortem Y")
    assert not err and "| **postmortem Y** |" in text and len(text) < 400


def test_the_stall_check_fires_after_about_15_minutes_and_checks_run_alone():
    assert config.Config.watch_quiet_minutes == 15.0 and config.Config.watch_check_minutes == 5.0
    assert "alone in their own foreground call, output to a file" in flat(texts()["run_checks"])
