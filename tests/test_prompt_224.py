"""Prompt 224 (helium-hustle s71, 613-618): `review: next` gives a report up to 6 KB whole and says so,
unless the bundle would pass one part; `review: all` keeps its own limit."""

import pytest

from conductor import executor, planner_read, review, state

from test_planner_mcp import alive, call
from test_prompt_202 import finish

WHOLE = "whole below"


def report(n: int, size: int) -> str:
    part = f"finding {n} in words\n" * (size // 38)
    return (f"status: done\n\n# {n} — a feature\n\n## Findings\n\n{part}first of {n}\n\n## Built\n\n{part}last of {n}\n\n"
            "Diff review: 1 found, 1 fixed\n  - a fixed thing\n")


def bundle(env, tmp_path, **how):
    return review.render(env.d.cfg, state.scan(env.d.cfg, env.d.log), "signals/x", root=tmp_path, log=env.d.log, **how).text


@pytest.mark.slow
def test_review_next_returns_a_5_kb_report_whole_and_says_so(env):
    finish(env, "001_x", report(1, 5200))
    finish(env, "002_x", report(2, 5200))
    alive(env)
    text, err = call(env, "signal", {"lines": ["review: next"]})
    assert not err and text.count("first of 1\n") == text.count("last of 1\n") == 1
    assert text.count(WHOLE) == 1 and "Other sections:" not in text and "[part 1 of" not in text
    assert "1 found, 1 fixed" in text and "a fixed thing" not in text
    assert (env.control / "review.md").read_text(encoding="utf-8").strip() in text


def test_review_next_gives_a_9_kb_report_as_its_brief(env, tmp_path):
    finish(env, "001_x", report(1, 9000))
    finish(env, "002_x", report(2, 5200))
    text = bundle(env, tmp_path, due_next=True)
    assert "- Findings (" in text and "- Built (" in text and "last of 1\n" not in text and WHOLE not in text


def test_review_all_keeps_its_own_limit(env, tmp_path):
    for n, size in ((1, 5200), (2, 9000), (3, 4000)):
        finish(env, f"00{n}_x", report(n, size))
    text = bundle(env, tmp_path)
    assert [n for n in (1, 2, 3) if f"last of {n}\n" in text] == [3]
    assert text.count("Other sections:") == 2 and WHOLE not in text


@pytest.mark.parametrize("status", ["done", "red"])
def test_a_report_that_would_page_the_receipt_is_its_brief(env, tmp_path, monkeypatch, status):
    finish(env, "001_x", report(1, 5200))
    env.d.log.append("finish", item="code/001_x", repo="code", status=status, report_status=status, reasons=[])
    assert WHOLE in bundle(env, tmp_path, due_next=True)
    monkeypatch.setattr(planner_read, "REVIEW_CAP", 4000)
    text = bundle(env, tmp_path, due_next=True)
    assert "Other sections:" in text and WHOLE not in text and len(text.encode("utf-8")) <= 4000


def test_a_missing_report_is_not_called_whole(env, tmp_path):
    finish(env, "001_x", report(1, 3000))
    executor.RunPaths.for_name(env.d.cfg, "code", "001_x").report.unlink()
    text = bundle(env, tmp_path, due_next=True)
    assert "report file is missing" in text and WHOLE not in text
