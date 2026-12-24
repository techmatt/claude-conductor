"""Prompt 206: cleanups and hunts are told what is already ruled or deferred, a stage's "none" is
no question, and `answers` is taken however it is quoted (mathwarriors 029, 033, 031)."""

import json
from datetime import datetime

import pytest

from conductor import executor, inbox, items, parked, questions, review, state
from conductor.app import actions
from conductor.daemon_receipts import rel_for
from conductor.util import read_text, split_front_matter

HEAD = "## Already ruled or deferred: do not raise these again"
PAGED = """# demo — paged

- **Fragment taunts** (005): a few older taunts are fragments, against the ruling. Default: leave until fight talk.
- **Wrapped one.** Its first sentence runs
  onto a second line. Then more.
  - a nested detail
- No bold name here. Default: no.
"""


def built(env, template: str | None) -> str:
    front = "---\nrepo: code\n" + (f"template: {template}\n" if template else "") + "---\n\n"
    path = env.control / "queue" / "code" / "009_x.md"
    path.write_text(front + "Look around.\n", encoding="utf-8")
    item = items.parse(path, "code")
    assert not item.errors
    return executor.build_prompt(env.cfg, item, executor.RunPaths.for_item(env.cfg, item), 4.0,
                                 datetime(2026, 12, 24, 17), {"port": 5200, "branch": "b", "base": "0123456789"})


@pytest.mark.parametrize("template", ["cleanup", "general_cleanup", "bug_hunt"])
def test_a_cleanup_or_hunt_carries_what_is_settled(env, template):
    assert HEAD not in built(env, template)                     # neither file: no section
    parked.prepare(env.control)
    parked.path(env.control, "code").write_text("- [rules] Level mix: 2 easy, 1 hard\n", encoding="utf-8")
    (env.control / "paged.md").write_text(PAGED, encoding="utf-8")
    text = built(env, template)
    section = text[text.index(HEAD):]
    assert "- [rules] Level mix: 2 easy, 1 hard (an edit already parked)\n" in section
    assert "- **Fragment taunts** (005): a few older taunts are fragments, against the ruling.\n" in section
    assert "- **Wrapped one.** Its first sentence runs onto a second line.\n" in section
    assert "- No bold name here.\n" in section
    assert "Default: leave until" not in section and "nested detail" not in section
    assert parked.counts(env.control, "code") == (1, 1)         # shown, not taken


def test_other_items_get_no_such_section(env):
    (env.control / "paged.md").write_text(PAGED, encoding="utf-8")
    assert HEAD not in built(env, None) and HEAD not in built(env, "test_cleanup")


@pytest.mark.parametrize("q", ["none", "None.", "**None.**", "No questions.", "no open questions", "n/a", "Nothing to ask.",
                               "None blocking.", "None. Nothing here needs Matt before launch.",
                               "None; the prompt is self-contained. (default: proceed as planned)"])
def test_a_none_is_no_question(q):
    assert questions.plan_questions(f"Plan.\n\nQuestions:\n1. {q}\n") == []
    assert questions.plan_questions(f"Plan.\n\nQuestions: {q}\n") == []


@pytest.mark.parametrize("q", ["None of the maps fit. Draw one? (default: yes)", "No browser worker is joined. Can Matt open one?",
                               "Nothing says which map; use the small one (default: yes)", "None: or should it be one?",
                               "No questions about the art, but which font? (default: Inter)",
                               "None blocking. My default: if 011 hasn't finished, this run downloads everything."])
def test_a_real_question_that_starts_like_one_counts(q):
    assert questions.plan_questions(f"Questions:\n- {q}\n- none\n") == [q]


def test_a_stage_that_asks_nothing_is_listed_nowhere(env):
    log = env.d.log
    log.append("staged", item="code/002_x", questions=["none"], questions_parsed=1)      # as logged before 206
    log.append("start", item="code/002_x", stage_defaults=["none"])
    log.append("finish", item="code/002_x", status="done")
    view = state.scan(env.cfg, log)
    assert questions.stage_status(log, "code/002_x") == (None, [], {})
    assert inbox.staged_questions(log, view) == [] and inbox.launch_defaults(log, "code/002_x") is None
    assert "asks" not in inbox.describe(log.last("staged", item="code/002_x"))
    assert "staging question" not in review.render(env.cfg, view, "signals/r.md", log=log).text.lower()


@pytest.mark.parametrize("raw, want", [("all", "all"), ('"all"', "all"), (" 'All' ", "all"), ([1, 2], [1, 2]),
                                       ("[1, 2]", [1, 2]), ('"[1, 2]"', [1, 2]), (['"1"', "2"], [1, 2]), ("2", [2]), ("[]", [])])
def test_answers_however_quoted(raw, want):
    assert questions.parse_answers(raw, 3) == want


def test_a_refused_answers_names_the_accepted_form():
    with pytest.raises(ValueError, match=r"\[2, 3\].*or `all`"):
        questions.parse_answers("the first", 3)


@pytest.mark.slow
def test_quoted_answers_close_and_a_refusal_leaves_no_file(env):
    env.queue("001_long", env.hold())
    env.tick_until(lambda: env.events("start"))
    env.queue("002_next", "FAKE stage-question Which map? (default: small)\nFAKE report done\n")
    env.tick_until(lambda: env.events("staged"))

    def send(answers):
        path = actions.amend(env.control, "code/002_next", "As you say.", by="planner", answers=answers)
        receipt = env.control / rel_for(env.cfg.rel(path))
        env.tick_until(receipt.is_file)
        assert not path.exists()
        return json.dumps(split_front_matter(read_text(receipt))[0], default=str)

    assert "or `all`" in send("the first")
    assert env.events("amend_refused")[-1].detail["text"] == "As you say."
    assert "or `all`" in send("the first")                      # sent again, it is judged again
    assert "none of its 1 staging question remain open" in send('"all"')
    env.release()
    env.tick_until(lambda: env.finished("code/002_next"))
