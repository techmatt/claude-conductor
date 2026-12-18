"""193: a closed or superseded planner session's writes are refused (`stale.py`) unless an
`exception:` from it opened a window."""
import pytest

from conductor import planner_mcp, stale, state


def server(env):
    from test_planner_mcp import alive
    alive(env)
    return planner_mcp.PlannerServer([env.control], receipt_seconds=0)


def item(session: int) -> dict:
    return {"project": "test", "repo": "code", "name": "later", "body": "FAKE report done",
            "held": True, "session": session}


def start(env, label: str) -> None:
    n = len(env.events("checkpoint"))
    env.signal(f"{label}.signal", f"session: {label}")
    env.tick_until(lambda: len(env.events("checkpoint")) > n)


@pytest.mark.slow
def test_a_superseded_session_is_refused_until_its_exception(env):
    srv = server(env)
    start(env, "one")
    start(env, "two")
    with pytest.raises(planner_mcp.Refused) as got:
        srv.call("queue_item", item(1))
    text = str(got.value)
    assert "session 2 started" in text and "do not send this write again" in text and "exception:" in text
    assert "explicitly authorizes" in text and not list((env.control / "proposed").glob("*.md"))
    with pytest.raises(planner_mcp.Refused, match="missing"):
        srv.call("queue_item", {**item(2), "session": None})
    srv.call("queue_item", item(2))                         # the current session writes
    srv.call("signal", {"project": "test", "session": 1, "lines": ["exception: Matt: let session 1 queue it"]})
    env.tick_until(lambda: env.events("exception"))
    [ev] = env.events("exception")
    assert ev.detail["session"] == 1 and ev.detail["words"] == "Matt: let session 1 queue it"
    srv.call("queue_item", {**item(1), "name": "from_one"})
    assert list((env.control / "proposed").glob("*from_one.md"))
    digest = (env.control / "session.md").read_text(encoding="utf-8")
    assert "exception: session 1 writes until" in digest and "let session 1 queue it" in digest


def test_a_closed_out_session_is_refused_and_reads_stay_open(env):
    start(env, "one")
    assert stale.refusal(env.d.log, 1, "Test") is None
    env.d.log.append("request", message="closeout: done for today", targets=["state.md"])
    assert "closed out" in stale.refusal(env.d.log, 1, "Test")
    assert "has not started" in stale.refusal(env.d.log, 5, "Test")
    assert not stale.checked("read", {}) and not stale.checked("memory_note", {"op": "read"})
    assert stale.checked("memory_note", {"op": "write"}) and stale.checked("park", {})


def test_needs_pick_on_a_picker_an_item_ahead_will_make_waits_and_fails_if_never_made(env):
    env.queue("001_make", "Write the picker manifest `card_fonts` for Matt.\nFAKE report done")
    env.queue("002_use", "FAKE report done", needs_pick="card_fonts")
    env.queue("003_other", "FAKE report done", needs_pick="nobody_makes")
    view = state.scan(env.cfg, env.d.log)
    use, other = view.queued["code"][1:]
    assert use.errors == [] and view.pick_makers["code/002_use"] == {"card_fonts": "code/001_make"}
    assert "card_fonts (once code/001_make makes it)" in state.pick_wait(env.cfg, view, use)
    assert "no item running or queued ahead" in other.errors[0]
    env.tick_until(lambda: env.finished("code/001_make"))      # it finishes naming no picker
    env.tick_until(lambda: any(e.item == "code/002_use" for e in env.events("invalid")))
    why = next(e for e in env.events("invalid") if e.item == "code/002_use").detail["error"]
    assert "no picker is named card_fonts" in why and "finished without making it" in why
    assert not env.d.log.last("start", item="code/002_use")


def test_a_done_reports_unmet_soft_bars_in_its_bars_line(env):
    from conductor import inbox
    env.queue("001_tune", "FAKE header status: done\\nblocks: none\\ncarry: none\\nbars: 2 of 6 unmet - d0 88.5 vs >=90")
    env.tick_until(lambda: env.finished("code/001_tune"))
    fin = env.finished("code/001_tune")
    assert fin.detail["bars"] == "2 of 6 unmet - d0 88.5 vs >=90"
    assert " · bars: 2 of 6 unmet - d0 88.5 vs >=90" in inbox.describe(fin)


def test_the_helper_worktree_refusal_and_the_full_preamble_name_the_patch_route():
    from conductor import rules
    from conductor.preambles import texts
    assert "`git apply --3way`" in rules._isolation("subagent")
    flat = " ".join(texts()["full"].split())
    assert "returns a patch for `git apply --3way`" in flat and "bars: <N> of <M> unmet" in flat
