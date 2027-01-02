"""227: a `parts:` warning means a part or amendment really went unanswered (helium-hustle 659,
663), and a line without its status word is the executor's to fix as it writes the report."""

import json

import pytest

from conductor import parts, talk

HEADED = """# Plan

## 1. Warn Earth

Text.

## 2. An objective

1. a list inside part 2

## 3. The questions

1. **Does it?** Yes or no.
2. Is it?
3. How far?
4. **Which price?**

## How
"""
ITEM = "code/001_x"


@pytest.mark.parametrize("body, want", [
    (HEADED, [1, 2, 3]),                                                        # 659
    ("## Part 1: a\n\n1. x\n2. y\n3. z\n\n## Part 2: b\n", [1, 2]),
    ("## 1. a\n### 1. x\n### 2. y\n### 3. z\n## 2. b\n", [1, 2]),                # the highest level
    ("## Goal\n\n1. a\n2. b\n3. c\n", [1, 2, 3]),                               # no numbered heading: as before
    ("# 12: a title\n\n1. a\n2. b\n", [1, 2]),
    ("```\n## 1. x\n## 2. y\n```\n1. a\n2. b\n3. c\n", [1, 2, 3]),
])
def test_numbered_headings_are_the_parts(body, want):
    assert parts.prompt_parts(body) == want


def test_a_line_that_starts_with_the_id_answers_it():
    report = "1: done \u2014 a\n2: built as asked\n**3**: both views\nA23550: all seven defaults are built as confirmed\n"
    assert parts.missing(HEADED, report, [23550]) is None                       # 663
    for line in ("Part 2 is in", "## 2. An objective", "2 \u2014 in", "- 2: in"):
        assert parts.accounted(line + "\n", 2), line
    for line in ("2. an item of some list", "| 2 | 43 of 48 |", "2:30pm", "- 2 - 5 hours", "12: in", "we built 2: in"):
        assert not parts.accounted(line + "\n", 2), line


def test_a_part_or_amendment_really_missing_still_warns():
    report = "1: done\n3: in\n\n## Suggestions\n\n1. a\n2. b\n\nA235501: done\n"
    said = parts.missing(HEADED, report, [23550])
    assert said.startswith("parts: report has no line for prompt part 2 and amendment #23550 ")


def test_the_executor_hears_of_a_missing_status_as_it_writes_the_report(tmp_path):
    running, report = tmp_path / "running" / "code", tmp_path / "reports" / "code__001_x.md"
    running.mkdir(parents=True)
    report.parent.mkdir()
    (running / "001_x.md").write_text(HEADED, encoding="utf-8")
    (running / "001_x.run.json").write_text(json.dumps(
        {"item": ITEM, "repo": "code", "name": "001_x", "report": str(report)}), encoding="utf-8")
    talk.post(tmp_path, ITEM, 7, "Also this.", "app", kind="amend", state="running")
    talk.take(tmp_path, ITEM, "hook")

    def write(text, path=report):
        report.write_text(text, encoding="utf-8")
        out = talk.hook(tmp_path, ITEM, {"tool_name": "Write", "tool_input": {"file_path": str(path)}})
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else None

    short = "status: done\n\n1: done\n2: in\n3: done\nA7: built\n"
    assert write(short, tmp_path / "other.md") is None
    assert "no status line yet for 2, A7 " in write(short)
    assert write(short) is None                                                 # once for the same list
    assert "no status line yet for A7 " in write(short.replace("2: in", "2: partly \u2014 half"))
    assert write("status: done\n\n1: done\n2: done\n3: done\nA7: done\n") is None
    assert write("status: done\nnumbers_only: docs/tuning.md\n\nA7: done\n") is None           # no parts asked
