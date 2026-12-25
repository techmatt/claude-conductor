"""Prompt 203: an item's cost and minutes in the planner's reads, a resumed stage counted
once, and the few-line report of a numbers-only change."""

import pytest

from conductor import executor, planner_read, report_header, review, spend, state, stats, warns
from conductor.events import Event
from conductor.util import read_text

from conftest import flat
from test_prompt_123 import LONG, SHORT, render

USD = {"input": 0.0001, "output": 0.24, "cache_read": 0.3, "cache_write": 0.66}


def ev(kind, clock, **detail):
    return Event(0, f"2026-12-23T{clock}:00-08:00", kind, "code/001_a", "code", [], detail)


def finish(env, name="001_a", report="status: done\n\nshort\n", **detail):
    d = {"status": "done", "reasons": [], "cost_usd": 1.2, "spend": {"usd": USD, "sub_usd": 0.0}} | detail
    env.d.log.append("finish", item=f"code/{name}", repo="code", **d)
    path = executor.RunPaths.for_name(env.d.cfg, "code", name).report
    path.parent.mkdir(exist_ok=True)
    path.write_text(report, encoding="utf-8", newline="\n")
    return path


def test_minutes_are_the_executors_own():
    run = [ev("stage", "10:00"), ev("staged", "10:02"), ev("start", "11:00"),
           ev("api_retry", "11:10", state="waiting"), ev("api_retry", "13:00", state="resumed"),
           ev("finish", "15:00", exited="2026-12-23T13:05:00-08:00")]        # a long merge wait
    assert spend.minutes(run) == 2 + 10 + 5
    red = [ev("start", "10:00"), ev("finish", "10:10"), ev("api_retry", "12:00", state="retry"), ev("finish", "12:03")]
    assert spend.minutes(red) == 13


def test_a_resumed_stage_is_in_its_runs_cost_and_a_discarded_one_is_added():
    fin = {"cost_usd": 5.0, "session_id": "s1", "spend": {"usd": USD}}
    kept, dropped = ({"cost_usd": 1.0, "session_id": s, "spend": {"usd": USD, "sub_usd": 0.1}} for s in ("s1", "s0"))
    assert spend.total(fin, [kept]) == (5.0, fin["spend"])
    cost, sp = spend.total(fin, [dropped, kept])
    assert cost == 6.0 and sp["usd"]["output"] == pytest.approx(0.48) and sp["sub_usd"] == 0.1
    assert spend.total({"cost_usd": None}, [kept]) == (None, None)
    evs = [ev("stage", "10:00"), ev("staged", "10:02", **kept), ev("start", "10:05"), ev("finish", "10:10", **fin)]
    [run] = stats.runs(evs, stats.parse_stamp("2026-12-01T00:00:00-08:00"))
    assert run.cost == 5.0


def test_the_planners_reads_carry_the_line_and_the_file_does_not(env, tmp_path):
    want = "cost: 0 min, $1.20 (out 20%, cache read 25%, cache write 55%; subagents 0%)"
    env.d.log.append("start", item="code/001_a", repo="code", session_id="s")
    path = finish(env)
    done = env.control / "done" / "code"
    done.mkdir(parents=True, exist_ok=True)
    (done / "001_a.md").write_text("---\nrepo: code\n---\ndo it\n", encoding="utf-8")

    def read(what, **kw):
        text, err = planner_read.read(env.d.cfg, what, "code/001_a", **kw)
        assert not err, text
        return text
    assert read("report").startswith(f"status: done\n{want}\n\nshort")
    assert read("item").splitlines()[1] == want
    path.write_text("status: done\n\n# T\n\n## Findings\n\nx\n", encoding="utf-8", newline="\n")
    assert read("report").startswith(f"status: done\n{want}\n# T")
    assert want in read("report", section="all")
    assert "cost:" not in read("report", section="full") and "cost:" not in read_text(path)
    for kw in ({}, {"due_next": True}, {"item_id": "code/001_a"}):
        text = review.render(env.d.cfg, state.scan(env.d.cfg, env.d.log), "signals/x", root=tmp_path, log=env.d.log, **kw).text
        assert text.count(f"\n- {want}\n") == 1, kw


def test_unrecorded_cost_shows_nothing_and_unsplit_cost_shows_its_dollars(env):
    finish(env, cost_usd=None, spend=None)
    assert spend.cost_line(env.d.log, "code/001_a") == "" == spend.cost_line(env.d.log, "code/002_b")
    assert "cost:" not in planner_read.read(env.d.cfg, "report", "code/001_a")[0]
    finish(env, "002_b", spend=None)
    assert spend.cost_line(env.d.log, "code/002_b") == "cost: 0 min, $1.20"


def test_both_preambles_let_a_numbers_only_change_be_short(env):
    for body in (SHORT, LONG):
        text = flat(render(env, body))
        assert "`numbers_only: <" in text and "the repo's" in text
        assert "numbers_only" not in render(env, body, readonly=True)
    assert "a change the repo's own docs define as that skips the diff review" in flat(render(env, LONG))
    assert "numbers_only" not in render(env, LONG, template="bug_hunt")


@pytest.mark.parametrize("head, short", [
    ("status: done\nnumbers_only: docs/rules-changes.md\n", True),
    ("status: done\nnumbers_only: none\n", False),
    ("status: partial\nnumbers_only: docs/rules-changes.md\n", False),
])
def test_only_a_done_numbers_only_header_may_leave_lines_out(tmp_path, head, short):
    rep = tmp_path / "r.md"
    rep.write_text(head + "\nx: 2 → 3\n", encoding="utf-8")
    header, problem = report_header.read_header(rep)
    assert problem is None and report_header.numbers_only(header) is short and ("missing" not in header) is short


@pytest.mark.slow
def test_a_numbers_only_report_draws_no_header_or_parts_warning(env):
    env.queue("001_n", "# N\n\n1. Change a.\n2. Change b.\n\nFAKE commit a.txt a\n"
              "FAKE header status: done\\nnumbers_only: docs/rules-changes.md")
    env.tick_until(lambda: env.finished("code/001_n"))
    fin = env.finished("code/001_n")
    assert fin.detail["status"] == "done" and not warns.warning_parts(warns.warnings_text(fin.detail)), fin.detail
    assert fin.detail["exited"] and fin.detail["carry"] == "none"
