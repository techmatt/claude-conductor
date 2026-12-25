"""Prompt 209 (helium-hustle s53, s54, 490): one report due comes whole up to 8 KB, `cut: true` drops a
clause from a line, the fan-out ceiling, `queue_item` with `meta` alone, a dependency ahead in the queue."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_planner_mcp import alive, call  # noqa: E402
from test_prompt_123 import LONG, flat, render  # noqa: E402
from test_prompt_202 import finish  # noqa: E402
from test_prompt_205 import report  # noqa: E402
from test_receipts import receipt  # noqa: E402

from conductor import request, review, state  # noqa: E402
from conductor.planner_edit import Refused, state_edits  # noqa: E402
from conductor.util import read_text  # noqa: E402

TEXT = "# state\n\n- a long neighbor above\n- 004 runs, (an old clause) then 005\n- a long neighbor below\n"


def edited(*edits, text=TEXT, **more):
    pairs, whole, *_ = state_edits("state.md", text, {"edits": list(edits), **more}, lambda to: (to, ""))
    return whole.get("state.md") or request.apply_edits(text, "state.md", pairs["state.md"])


@pytest.mark.parametrize("due_next", [False, True])
def test_one_report_due_comes_whole_to_8_kb_and_two_follow_the_short_rule(env, tmp_path, due_next):
    def text():
        return review.render(env.d.cfg, state.scan(env.d.cfg, env.d.log), "signals/x", root=tmp_path, due_next=due_next).text
    finish(env, "001_x", report(1, 7000))
    assert "last of 1\n" in text() and "Other sections:" not in text()
    finish(env, "002_x", report(2, 7000))
    assert "last of 1\n" not in text() and "last of 2\n" not in text() and "Other sections:" in text()


def test_a_lone_report_past_8_kb_is_a_brief(env, tmp_path):
    finish(env, "001_x", report(1, 9000))
    text = review.render(env.d.cfg, state.scan(env.d.cfg, env.d.log), "signals/x", root=tmp_path).text
    assert "last of 1\n" not in text and "Other sections:" in text


@pytest.mark.parametrize("more", [{}, {"append": [{"body": "- new", "section": ""}]}])     # alone, and in a mixed call
def test_cut_drops_a_clause_and_without_it_the_refusal_shows_one_line(more):
    clause = {"old": " (an old clause)", "new": ""}
    assert "\n- 004 runs, then 005\n- a long neighbor below\n" in edited({**clause, "cut": True}, **more)
    with pytest.raises(Refused) as exc:
        edited(clause, **more)
    said = str(exc.value)
    assert "`cut: true`" in said and said.count("- 004 runs, (an old clause) then 005") == 1
    assert "neighbor" not in said and "othing was written" in said


@pytest.mark.parametrize("old", [" then 005", " then 005\n"])
def test_a_lines_tail_cut_never_joins_the_next_line(old):
    with pytest.raises(Refused):
        edited({"old": old, "new": ""})
    assert "(an old clause)\n- a long neighbor below\n" in edited({"old": old, "new": "", "cut": True})


def test_whole_lines_still_go_with_an_empty_new():
    assert edited({"old": "- a long neighbor above", "new": ""}) == TEXT.replace("- a long neighbor above\n", "")


def test_the_fan_out_line_is_a_ceiling_with_few_readers(env):
    full = flat(render(env, LONG))
    assert "a ceiling, not a target. A report-only part gets at most 3 readers, and only its major findings" in full
    assert "a template's own counts stand" in full


def test_a_dependency_ahead_in_the_queue_is_never_called_later(env):
    env.queue("010_a", "do it", depends_on="999_none")      # holds the queue: nothing launches
    env.queue("011_b", "do it", depends_on="010_a")
    env.d.tick()
    result = receipt(env, "queue/code/011_b.md")[0]["result"]
    assert "waits behind 010_a" in result and "held" not in result and "later" not in result
    # Ahead but set aside (its own dependency cancelled): the one behind it holds, saying so
    env.queue("012_c", "do it")
    env.d.tick()
    env.queue("010_a", "do it", depends_on="012_c")
    env.signal("planner-1.signal", "by: planner\ncancel: 012_c\n")
    env.tick_until(lambda: any(e.item == "code/011_b" for e in env.events("hold")))
    [ev] = [e for e in env.events("hold") if e.item == "code/011_b"]
    assert ev.detail["reason"].startswith("depends on code/010_a, itself held: waits on cancelled code/012_c")


@pytest.mark.slow
def test_queue_item_with_only_meta_changes_a_waiting_items_front_matter(env):
    alive(env)
    call(env, "queue_item", {"repo": "code", "name": "fix_menu", "body": "do it\n\n- twice",
                             "meta": {"depends_on": "000_first", "max_hours": 2, "alongside": True}})
    path = env.control / "queue" / "code" / "001_fix_menu.md"
    text, err = call(env, "queue_item", {"repo": "code", "name": "fix_menu", "meta": {"max_hours": 3, "alongside": None}})
    assert not err and text.startswith("accepted: rewritten"), text
    assert read_text(path) == "---\nrepo: code\ndepends_on: 000_first\nmax_hours: 3\n---\ndo it\n\n- twice\n"
    text, err = call(env, "queue_item", {"repo": "code", "name": "other", "meta": {"max_hours": 3}})
    assert err and "a new item needs `body`" in text
    text, err = call(env, "queue_item", {"repo": "code", "name": "fix_menu"})
    assert err and "`meta` is empty" in text and read_text(path).endswith("do it\n\n- twice\n")
