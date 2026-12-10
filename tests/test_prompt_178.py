"""Prompt 178: an amendment closes only the staging questions its `answers` names (helium-hustle
317's four were marked answered by amendment #10895, which only added a fourth player)."""

import pytest

from conductor import inbox, questions, state
from conductor.app import actions
from conductor.daemon_receipts import amend_questions, rel_for
from conductor.util import read_text, split_front_matter

QS = ("FAKE stage-question Which main measures? (default: win rate)\n"
      "FAKE stage-question Length penalty form? (default: linear)\n"
      "FAKE stage-question Expert behaviors? (default: as 310)\n")


def receipt(env, path) -> str:
    return split_front_matter(read_text(env.control / rel_for(env.cfg.rel(path))))[0]["result"]


@pytest.mark.slow
def test_an_amendment_closes_only_the_questions_it_names(env):
    env.queue("001_long", env.hold())
    env.tick_until(lambda: env.events("start"))
    env.queue("002_next", QS + "FAKE report done\n", depends_on="[001_long]")
    env.tick_until(lambda: env.events("staged"))
    inbox_md = lambda: (env.control / "inbox.md").read_text(encoding="utf-8")     # noqa: E731
    env.tick_until(lambda: "> 2. Length penalty form?" in inbox_md())

    # No `answers`: it closes none, and its receipt lists the three still open.
    first = actions.amend(env.control, "code/002_next", "Add the hands-free set as a fourth player.", by="planner")
    env.tick_until(lambda: (env.control / rel_for(env.cfg.rel(first))).is_file())
    r = receipt(env, first)
    assert "its 3 staging questions remain open (no `answers` named)" in r
    assert "1. Which main measures?; 2. Length penalty form?; 3. Expert behaviors?" in r
    assert env.events("amended")[-1].detail["answers"] == []
    _, still, _ = questions.stage_status(env.d.log, "code/002_next")
    assert [i for i, _ in still] == [1, 2, 3]
    env.tick_until(lambda: "> 1. Which main measures?" in inbox_md())

    # `answers: [2]` closes question 2 only.
    second = actions.amend(env.control, "code/002_next", "Penalty: quadratic.", by="planner", answers=[2])
    env.tick_until(lambda: (env.control / rel_for(env.cfg.rel(second))).is_file())
    r = receipt(env, second)
    assert "closes staging question 2; 2 of its 3 staging questions remain open: 1. Which main measures?; " \
           "3. Expert behaviors?" in r
    _, still, answered = questions.stage_status(env.d.log, "code/002_next")
    assert [i for i, _ in still] == [1, 3] and list(answered) == [2]
    lines = "\n".join(inbox.staged_questions(env.d.log, state.scan(env.cfg, env.d.log)))
    assert "1 of 3 answered by amendment #" in lines and "> 2. Length penalty form?" not in lines
    assert "> 1. Which main measures?" in lines and "> 3. Expert behaviors?" in lines

    # A number past its questions is refused, nothing delivered.
    bad = actions.amend(env.control, "code/002_next", "x", by="planner", answers=[4])
    env.tick_until(lambda: env.events("amend_refused"))
    assert "the item's staging questions are 1-3" in env.events("amend_refused")[-1].detail["reason"]
    bad.unlink()

    # The launch carries only the open two as defaults.
    env.release()
    env.tick_until(lambda: env.d.log.last("start", item="code/002_next"))
    assert env.d.log.last("start", item="code/002_next").detail["stage_defaults"] == [
        "Which main measures? (default: win rate)", "Expert behaviors? (default: as 310)"]
    env.tick_until(lambda: env.finished("code/002_next"))


def test_parse_answers_and_legacy_amendments():
    assert questions.parse_answers([2], 3) == [2]
    assert questions.parse_answers("1, 3", 3) == [1, 3]
    assert questions.parse_answers("all", 3) == "all"
    with pytest.raises(ValueError, match="1-3"):
        questions.parse_answers([0], 3)
    with pytest.raises(ValueError, match="none staged"):
        questions.parse_answers([1], 0)
    legacy = type("E", (), {"detail": {}})()                  # logged before 178: it answered them all
    assert questions.amend_answers(legacy, 3) == {1, 2, 3}
    assert amend_questions({"answers": "all", "stage_questions": 2, "open_numbers": []}) == \
        "; closes all its staging questions; none of its 2 staging questions remain open"
