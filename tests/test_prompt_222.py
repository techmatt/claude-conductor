"""Prompt 222: an accepted planner write names the staging and design questions still open,
once per item to a session (`open_rulings`)."""

import pytest
from test_planner_mcp import alive, call, served

from conductor import open_rulings, questions, state

LEAD = "open staging questions: "


def note(env, session=1, text="x", tool="park", **args):
    args = {"repo": "code", "line": text} if tool == "park" else {"text": text, **args}
    said, is_error = call(env, tool, {"session": session, **args})
    assert not is_error and said.startswith("accepted"), said
    return said


@pytest.mark.slow
def test_a_write_names_open_staging_questions_once_a_session(env):
    go = env.root / "go2"
    env.queue("001_long", env.hold())
    env.tick_until(lambda: env.events("start"))
    alive(env)
    assert "open staging" not in note(env, text="a")            # none open: unchanged
    env.queue("002_next", "FAKE stage-question Which measures? (default: win rate)\n"
                          "FAKE stage-question Penalty form? (default: linear)\n" + f"FAKE wait-for {go.as_posix()} 60")
    env.tick_until(lambda: env.events("staged"))

    last = note(env, text="b").splitlines()[-1]
    assert last.startswith(LEAD + "code/002_next (2, staged ") and last.endswith('· read(what="item", name="002")')
    assert LEAD not in note(env, text="c")
    assert LEAD in note(env, session=2, text="d")               # another session's first write
    assert LEAD not in note(env, text="e")                      # and the first one's is remembered
    text, _ = served(env, "read", {"project": "test", "what": "item", "name": "002"})
    assert "1. Which measures? — **default**: win rate" in text and "2. Penalty form?" in text

    # An amendment's receipt lists what it leaves open itself; one answered asks nothing new.
    said = note(env, session=3, tool="amend", item="002", text="Win rate and time.", answers=[1])
    assert "remain open" in said and LEAD not in said
    assert LEAD not in note(env, session=3, text="f")

    # Launched on the default left: named once more, and read as before.
    env.release()
    env.tick_until(lambda: env.d.log.last("start", item="code/002_next"))
    assert LEAD + "code/002_next (1, running on defaults) · " in note(env, text="g")
    assert LEAD not in note(env, text="h")
    text, _ = served(env, "read", {"project": "test", "what": "item", "name": "002"})
    assert "running since" in text and "2. Penalty form? — **default**: linear" in text
    go.touch()
    env.tick_until(lambda: env.finished("code/002_next"))
    assert LEAD not in note(env, session=9, text="i")           # finished: no ruling reaches it


def staged(env, log, *qs):
    log.append("staged", item="code/002_next", questions=list(qs))


def test_what_is_named_and_when_again(env, monkeypatch):
    log, view = env.d.log, state.View()
    monkeypatch.setattr(state, "scan", lambda cfg, log: view)
    view.staged = {"code/002_next": {"phase": "staged"}}

    def add(said="accepted: applied", session=1):
        return open_rulings.after_write(env.cfg, {"session": session}, said)

    staged(env, log, "A? (default: a)")
    assert add("REFUSED: no") == add("no change: x; nothing written") == add("pending (x): y") == ""
    assert "(1, staged" in add() and add() == ""
    staged(env, log, "A? (default: a)", "B? (default: b)")      # restaged, asking more
    assert "(2, staged" in add() and add() == ""
    quoted = "accepted: applied\n" + "\n".join(questions.default_lines([(1, "A? (default: a)"), (2, "B? (default: b)")]))
    assert add(quoted, session=2) == "" == add(session=2)       # a review quoting them has named them

    # A running item's design questions; none once it merges.
    view.staged, view.running = {}, {"code/001_a": {"phase": "exec"}}
    q = questions.create(env.control, "code/001_a", "Warm?", ["warm"], "warm", False, 10, design=True)
    assert add() == f'\nopen design questions: code/001_a (1, running on defaults) · read(what="question", name="{q.id}")'
    assert add() == ""
    view.running["code/001_a"]["phase"] = "merge"
    assert add(session=3) == ""
