"""182: a design answer arriving just after an item would finish is held for (the `Stop` hook's
design grace), and a report must account for each numbered part of its prompt and each
amendment (a `parts:` warning when it does not)."""

import json
import threading
import time
from pathlib import Path

import pytest

from conductor import executor, grace, items, parts, talk, warns
from conductor.util import stamp, write_text

ITEM = "code/349_intro_lines"


def _setup(control: Path, design: bool = True, answered: bool = False) -> str:
    write_text(control / "running" / "code" / "349_intro_lines.run.json",
               json.dumps({"item": ITEM, "started": "2026-12-14T08:20:00-08:00",
                           "deadline": "2099-01-01T00:00:00-08:00"}))
    qid = "code__349_intro_lines__1"
    write_text(control / "questions" / f"{qid}.md",
               f"---\nitem: {ITEM}\nasked: '2026-12-14T08:25:00-08:00'\nblock: false\ndesign: {str(design).lower()}\n"
               "default: intro lines on three views\ndeadline: null\n---\nIntro lines on the views?\n")
    if answered:
        write_text(control / "questions" / f"{qid}.result.json", json.dumps({"outcome": "answered", "text": "no"}))
    return qid


def test_an_answer_landing_in_the_window_is_handed_back(tmp_path):
    qid = _setup(tmp_path)
    grace.touch_planner(tmp_path)                   # the planner chat is active
    # Matt's answer reaches the daemon, which posts it as a tell, a moment after the item stops.
    threading.Timer(0.3, talk.post, (tmp_path, ITEM, 41, "No intro lines: drop them.", "planner"),
                    {"answers": qid}).start()
    out = grace.stop_hook(tmp_path, ITEM, grace_minutes=1, active_minutes=5, poll=0.05)
    block = json.loads(out)
    assert block["decision"] == "block"
    assert "No intro lines: drop them." in block["reason"] and "grace window" in block["reason"]
    assert [m["via"] for m in talk.delivered(tmp_path)] == ["stop"]
    notes = [p.get("grace") for p in talk.read_progress(tmp_path, ITEM)]
    assert notes == ["held", "landed"]
    # Once answered, the next stop goes through; nor is the same question held twice.
    write_text(tmp_path / "questions" / f"{qid}.result.json", json.dumps({"outcome": "answered"}))
    assert grace.stop_hook(tmp_path, ITEM, 1, 5, poll=0.05) is None


def test_no_hold_without_the_planner_at_night_or_past_the_window(tmp_path):
    _setup(tmp_path)
    t0 = time.monotonic()
    assert grace.stop_hook(tmp_path, ITEM, 10, 5, poll=0.05) is None          # planner never seen
    grace.touch_planner(tmp_path)
    assert grace.stop_hook(tmp_path, ITEM, 10, 5, night=(0, 24), poll=0.05) is None    # always night
    assert time.monotonic() - t0 < 2 and not talk.read_progress(tmp_path, ITEM)
    # The window passes with no answer: the finish goes ahead on the default, held only once.
    base, ticks = time.time(), iter(range(0, 10_000, 30))     # each look at the clock: 30s later
    assert grace.stop_hook(tmp_path, ITEM, 1, 5, poll=0, clock=lambda: base + next(ticks),
                           sleep=lambda s: None) is None
    assert [p.get("grace") for p in talk.read_progress(tmp_path, ITEM)] == ["held", "passed"]
    assert grace.stop_hook(tmp_path, ITEM, 1, 5, poll=0.05) is None
    # Neither a plain question nor an answered design one holds.
    for name, kw in (("plain", {"design": False}), ("answered", {"answered": True})):
        other = tmp_path / name
        _setup(other, **kw)
        grace.touch_planner(other)
        assert grace.stop_hook(other, ITEM, 1, 5, poll=0.05) is None


def test_settings_carry_the_stop_hook(env):
    item = items.parse(env.queue("001_a", "# A\n"), "code")
    hooks = json.loads(executor.hook_settings(env.d.cfg, item))["hooks"]
    stop = hooks["Stop"][0]["hooks"][0]
    assert stop["args"][2] == "stop" and "--grace=10" in stop["args"] and stop["timeout"] == 660
    watch = items.parse(env.queue("W1_watch", "# W\n", template="watch"), "code")
    assert "Stop" not in json.loads(executor.hook_settings(env.d.cfg, watch))["hooks"]


PROMPT_351 = """Two fixes.

1. **Promote parameterized.** …
   1. a sub-step, not a part
2. **Programs view right-column layout.** …

```
3. inside a fence
```
Done when: both.
"""


def test_parts_and_amendments_each_need_a_line():
    assert parts.prompt_parts(PROMPT_351) == [1, 2]
    assert parts.prompt_parts("1. only one part\n") == []
    report = "status: done\n\n## Parts\n- 1: done — promoted\n- A10895: done — widened\n"
    assert parts.missing(PROMPT_351, report, [10895]) == (
        "parts: report has no line for prompt part 2 (one each: done / partly / not done + why)")
    report += "| **2.** | not done — out of scope after the amendment |\n"
    assert parts.missing(PROMPT_351, report, [10895]) is None
    assert "amendment #7" in parts.missing(PROMPT_351, report, [10895, 7])
    assert parts.missing(PROMPT_351, "- 12: done\n- 1: done\n", []).endswith("part 2 (one each: done / partly / not done + why)")


@pytest.mark.slow
def test_a_report_that_drops_part_2_warns(env):
    env.queue("001_two", "# Two\n\n1. Build a.\n2. Build b.\n\nFAKE commit a.txt a\nFAKE note 1: done — built a")
    env.tick_until(lambda: env.finished("code/001_two"))
    fin = env.finished("code/001_two")
    assert fin.detail["status"] == "done", fin.detail
    assert ("parts", "report has no line for prompt part 2 (one each: done / partly / not done + why)") \
        in warns.warning_parts(warns.warnings_text(fin.detail))
