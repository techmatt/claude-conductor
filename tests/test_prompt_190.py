"""190: `review: all` gives each report's brief (header, what asks Matt or blocks; a red whole),
every report still whole by name; the paged.md size warning and `trim paged`; habits.md's KB budget."""

import pytest

from conductor import executor, planner_read, review, session, state
from conductor.util import read_text

from test_receipts import receipt

REPORT = """status: done
blocks: none
carry: the next lever

# {n} — a feature

## What changed
{bulk}

## Open questions
- does the cap hold at 2x?

## For Matt
- pick a palette

## Deferred
- tidy the loader later

## Tests
{bulk}
"""


@pytest.mark.slow
def test_review_all_gives_briefs_and_each_report_reads_whole_by_name(env, tmp_path):
    env.queue("001_a", "FAKE report done")
    env.queue("002_b", "FAKE report done")
    env.tick_until(lambda: env.finished("code/002_b"))
    bulk = "\n".join(f"- routine line {i} about what was built" for i in range(90))     # past review.SHORT: a brief
    for n in ("001_a", "002_b"):
        executor.RunPaths.for_name(env.d.cfg, "code", n).report.write_text(
            REPORT.format(n=n, bulk=bulk), encoding="utf-8", newline="\n")
    view = state.scan(env.d.cfg, env.d.log)
    text = review.render(env.d.cfg, view, "signals/x", root=tmp_path).text
    for n in ("001_a", "002_b"):
        part = text.split(f"## code/{n}", 1)[1].split("\n## code/", 1)[0]
        assert "status: done" in part and "carry: the next lever" in part and f"**{n} — a feature**" in part
        assert "### Open questions" in part and "### For Matt" in part and "### Deferred" in part
        assert "routine line 7" not in part and "- What changed (" in part and "- Tests (" in part
        assert f'`read(what="report", name="code/{n}")` and `section`' in part
        whole, err = planner_read.read(env.d.cfg, "report", f"code/{n}", section="full")
        assert not err and "routine line 59" in whole and "## Tests" in whole
    assert len(text) < 2 * len(bulk)               # two reports whole would be over 4x
    one = review.render(env.d.cfg, view, "signals/x", item_id="code/001_a", root=tmp_path).text
    assert "routine line 59" in one                # `review: <item>` stays whole


def test_a_red_report_comes_whole_in_review_all(env, tmp_path):
    env.queue("001_red", "FAKE report none")
    env.tick_until(lambda: env.finished("code/001_red"))
    executor.RunPaths.for_name(env.d.cfg, "code", "001_red").report.write_text(
        REPORT.format(n="001_red", bulk="- the build broke here"), encoding="utf-8", newline="\n")
    text = review.render(env.d.cfg, state.scan(env.d.cfg, env.d.log), "signals/x", root=tmp_path).text
    assert text.count("- the build broke here") == 2 and "Other sections:" not in text


def test_brief_keeps_question_deferred_and_red_sections():
    text = "status: done\n\n## Notes\nx\n\n## Questions\nq\n\n## Why red\nr\n\n## Deferred\nd\n\n## Rendered\ny\n"
    b = planner_read.brief(text)
    assert "## Questions" in b and "## Why red" in b and "## Deferred" in b
    assert "- Notes (" in b and "- Rendered (" in b


def send_request(env, name: str, files: dict[str, str]) -> dict:
    d = env.control / "requests" / name
    d.mkdir(parents=True)
    (d / "request.md").write_text(f"---\ntargets: [{', '.join(files)}]\nmessage: \"{name}\"\n---\n", encoding="utf-8")
    for f, text in files.items():
        (d / f).write_text(text, encoding="utf-8", newline="\n")
    env.d.tick()
    return receipt(env, f"requests/{name}")[0]


def test_paged_and_habits_past_their_budgets_warn_once_then_a_kb_worse_and_show_due(env):
    pad = "".join(f"- {i:04} a paged call, defaults stand, kept as written for the record\n" for i in range(260))
    habits = "# h\n" + "".join(f"- habit {i}: " + "do the careful thing " * 30 + "\n" for i in range(10))
    meta = send_request(env, "20261218-0900-a", {"paged.md": "# p\n" + pad, "habits.md": habits})
    assert meta["outcome"] == "accepted"
    assert "paged.md is 17.3 KB, past its 15 KB budget: trim paged is due" in meta["warning"]
    assert "habits.md is 6.3 KB, past its 6 KB budget: trim habits is due" in meta["warning"]
    assert not send_request(env, "20261218-0901-b", {"paged.md": "# p\n" + pad + "- one more\n"}).get("warning")
    worse = send_request(env, "20261218-0902-c", {"paged.md": "# p\n" + pad * 2})
    assert "trim paged is due" in worse["warning"] and "habits" not in worse["warning"]
    env.signal("planner-1.signal", "by: planner\nsession: start")
    env.tick_until(lambda: env.events("checkpoint"))
    text = read_text(env.control / "session.md")
    assert "- **due** trim paged: `paged.md` 34.5 KB, budget 15 KB" in text
    assert "- **due** trim habits: `habits.md`" in text and "budget 6 KB" in text


def test_within_budget_or_untargeted_says_nothing(tmp_path):
    (tmp_path / "paged.md").write_text("x" * 20 * 1024, encoding="utf-8")
    assert session.state_size(tmp_path, ["paged.md"], 15, {"paged.md": 25.0}) == {}
    assert session.state_size(tmp_path, ["habits.md"], 15, {"paged.md": 15.0}) == {}
    assert session.state_size(tmp_path, ["paged.md"], 15, {"paged.md": 15.0}) == {"over": {"paged.md": [20.0, 15.0]}}
