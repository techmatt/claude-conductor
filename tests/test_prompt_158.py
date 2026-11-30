"""158: `reviewed:` closes a finished item's still-open questions, settled by review on
their defaults; the receipt names each, or says none; an answered one keeps its answer; a
reviewed item's question left open before 158 closes on the next tick."""

import pytest

from conductor import inbox, questions, state
from conductor.util import read_text
from test_signals import send


def _receipt(env, name: str) -> str:
    return read_text(env.control / "receipts" / "signals" / f"{name}.md")


def _questions_section(env) -> str:
    env.d.write_inbox(force=True)
    text = read_text(env.control / "inbox.md")
    return text.split("## Questions", 1)[1].split("\n## ", 1)[0] if "## Questions" in text else ""


@pytest.mark.slow
def test_reviewed_closes_a_finished_items_open_question_and_its_receipt_names_it(env):
    env.queue("001_a", "FAKE report done")
    env.queue("002_b", "FAKE report done")
    env.tick_until(lambda: env.finished("code/002_b"))
    open_q = questions.create(env.control, "code/001_a", "Warm or cool?", ["warm", "cool"], "warm", False, 10,
                              design=True)
    answered = questions.create(env.control, "code/001_a", "Big or small?", ["big"], "big", False, 10, design=True)
    env.d.log.append("finish", item="code/001_a", status="done", carry="none")      # asked before this finish
    questions.write_answer(answered, "small")    # not settled yet: review leaves it to the answer
    assert open_q.id in _questions_section(env)

    send(env, "by: planner\nreviewed: 001", "rev")
    assert questions.load(open_q.path).result["outcome"] == questions.REVIEWED
    assert questions.load(open_q.path).result["text"] == "warm"
    env.tick_until(lambda: not questions.load(answered.path).is_open)
    assert questions.load(answered.path).result["outcome"] == "answered"         # its answer kept
    assert open_q.id not in _questions_section(env)
    [closed] = [e for e in env.events("question_closed") if e.detail.get("question") == open_q.id]
    assert closed.detail["outcome"] == "reviewed"
    receipt = _receipt(env, "rev")
    assert f"questions closed: `{open_q.id}`" in receipt
    assert f"`{open_q.id}` closed: settled by review: its default stands (warm)" in receipt
    assert answered.id not in receipt.split("questions closed:", 1)[1].split("\n", 1)[0]

    send(env, "by: planner\nreviewed: 002", "rev2")
    assert "questions closed: none open" in _receipt(env, "rev2")


def test_a_running_items_question_is_untouched(tmp_path):
    from types import SimpleNamespace
    q = questions.create(tmp_path, "code/001_x", "Warm?", ["warm"], "warm", False, 10, design=True)
    fin = SimpleNamespace(ts=q.asked)
    view = SimpleNamespace(finishes={"code/001_x": fin}, running={}, reviewed=lambda i: True)
    assert [x.id for x in questions.settled_by_review(tmp_path, view)] == [q.id]
    view.running = {"code/001_x": {}}                # resumed: running again
    assert questions.settled_by_review(tmp_path, view) == []
    view.running, view.reviewed = {}, lambda i: False
    assert questions.settled_by_review(tmp_path, view) == []


def test_a_reviewed_items_question_left_open_closes_on_the_next_tick(env):
    env.queue("001_a", "FAKE report done")
    env.tick_until(lambda: env.finished("code/001_a"))
    q = questions.create(env.control, "code/001_a", "Warm?", ["warm"], "warm", False, 10, design=True)
    fin = env.d.log.append("finish", item="code/001_a", status="done", carry="none")
    env.d.log.append("reviewed", item="code/001_a", finish=fin.id, status="done", by="planner")   # before 158
    assert questions.settled_by_review(env.control, state.scan(env.d.cfg, env.d.log))
    env.d.schedule()
    assert questions.load(q.path).result["outcome"] == questions.REVIEWED
    assert "settled by review" in inbox.describe(env.events("question_closed")[-1])
