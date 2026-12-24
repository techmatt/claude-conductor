"""204: no session over one still open without Matt's word; a park a launch took names the item."""
import pytest
from test_planner_mcp import alive, call

from conductor import parked, planner_mcp, stale
from conductor.util import read_text, split_front_matter


def test_a_session_starts_over_an_open_one_only_on_matts_word_or_after_its_closeout(env):
    alive(env)
    assert not call(env, "start_session", {})[1]                 # the first starts freely
    signals = len(env.events("checkpoint"))
    text, is_error = call(env, "start_session", {})
    assert is_error and text.startswith("REFUSED, no session started and nothing written: ")
    assert "session 1 is still open. It started " in text and "last write: none yet" in text and "`override: " in text
    env.d.log.append("request", message="session 1 closeout prep", targets=["state.md"])   # a title, not a closeout
    text, is_error = call(env, "start_session", {"override": "  "})
    assert is_error and "request: session 1 closeout prep" in text and len(env.events("checkpoint")) == signals
    assert not list((env.control / "signals").glob("*.signal"))
    text, is_error = call(env, "start_session", {"override": "start it anyway"})
    assert not is_error and "session 2" in text
    assert env.events("checkpoint")[-1].detail["label"] == "start (over open session 1, on Matt's word: “start it anyway”)"
    env.d.log.append("request", message="closeout: session 2", targets=["state.md"])
    assert not call(env, "start_session", {})[1]
    assert env.events("checkpoint")[-1].detail["label"] == "start"


def test_a_session_from_before_the_rule_holds_nothing_up(env):
    env.d.log.append("checkpoint", label="old", session="session.md", number=7)
    assert stale.opening(env.d.log, "Test", "start", None) == (None, "start")


def test_the_conductor_session_is_never_refused(env):
    assert not planner_mcp.PlannerServer([env.control]).call("start_session", {"project": "conductor"}).startswith("REFUSED")


@pytest.mark.parametrize("raced", [True, False])
def test_a_park_receipt_names_the_running_item_that_took_the_edit(env, raced):
    p = parked.path(env.control, "code")
    p.write_text("- README: say hello\n", encoding="utf-8", newline="\n")
    if raced:                                            # the launch takes it before a receipt is written
        real, env.d.process_parked = env.d.process_parked, lambda: None
    env.queue("001_lane", env.hold())
    env.tick_until(lambda: env.events("start"))
    if raced:
        env.d.process_parked = real
    receipt = env.control / "receipts" / "parked" / "code.md"
    env.tick_until(lambda: receipt.is_file() and "handed to" in read_text(receipt))
    assert split_front_matter(read_text(receipt))[0]["result"] == (
        "0 parked edit(s) waiting for code: handed to 001_lane, now running: P1. README: say hello; waiting: none")
    env.release()
