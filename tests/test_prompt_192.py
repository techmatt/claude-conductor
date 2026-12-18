"""192: `holds` has one owner (`Daemon._hold`), lifts on launch / stage / landing / finish,
and a restart keeps only holds nothing has passed since."""
import pytest


@pytest.mark.slow
def test_a_held_item_that_launches_is_no_longer_held_and_a_restart_agrees(env):
    env.queue("001_plan", "FAKE report done", needs_planner="true")
    env.queue("002_after", "FAKE report done")
    env.tick_until(lambda: env.events("hold"))
    assert "code/002_after" in env.d.holds
    env.signal("read.txt", f"read: {env.finished('code/001_plan').id}")
    env.tick_until(lambda: env.d.log.last("start", item="code/002_after"))
    assert "code/002_after" not in env.d.holds          # no `next (held)` toast for it
    env.tick_until(lambda: env.finished("code/002_after"))
    env.d.log.close()
    env.d = env.new_daemon()
    assert env.d.holds == {}


def test_the_friction_bar_counts_a_staged_items_stage():
    from datetime import timedelta
    from conductor.daemon import _item_minutes
    from conductor.util import now, stamp
    rec = {"started": stamp(now() - timedelta(minutes=10))}
    assert 9.9 < _item_minutes(rec) < 10.5
    assert 49.9 < _item_minutes(rec | {"stage_minutes": 40}) < 50.5
    assert _item_minutes({}) is None


def test_a_conductor_chat_reads_handoff_and_starts_with_its_bundle(tmp_path, monkeypatch):
    from conductor import planner_mcp, planner_read
    monkeypatch.setattr(planner_read, "ROOT", tmp_path)
    (tmp_path / "reports").mkdir()
    (tmp_path / "prompts" / "inbox").mkdir(parents=True)
    (tmp_path / "prompts" / "ledger.md").write_text("5:25pm start 191_x\n", encoding="utf-8")
    (tmp_path / "planner.md").write_text("# planner\n\nrules\n", encoding="utf-8")
    (tmp_path / "planner-notes.md").write_text("Last report reviewed by the planner: 190_a\n", encoding="utf-8")
    (tmp_path / "reports" / "191_b_report.md").write_text("status: done\n", encoding="utf-8")
    (tmp_path / "HANDOFF.md").write_text("# HANDOFF\n\n## Status\n\nlive\n\n## Open\n\n- a chore\n", encoding="utf-8")
    server = planner_mcp.PlannerServer([])
    assert server.call("read", {"what": "handoff"}) == "## Open\n\n- a chore"
    assert server.call("read", {"what": "handoff", "section": "status"}) == "## Status\n\nlive"
    assert "Sections:\n- Status (" in server.call("read", {"what": "handoff", "section": "all"})
    text = server.call("start_session", {"project": "conductor"})
    assert text.startswith("# planner\n\nrules")
    for part in ("Past the mark (190_a): 191_b", "5:25pm start 191_x", "Last report reviewed", "- a chore"):
        assert part in text


def test_pruned_reads_as_a_line():
    from conductor.events import Event
    from conductor.inbox import describe
    ev = lambda **d: Event(1, "", "pruned", d.pop("item", None), None, [], d)     # noqa: E731
    assert describe(ev(item="code/007_a", what="build output", dirs={"out": 5, "build": 7}, bytes=2_500_000_000)) == (
        "code/007_a build output pruned: 2 dirs, 2.50 GB")
    assert describe(ev(what="farm jobs", removed=3, names=["a"], kept=2, kept_bytes=9, bytes=4_200_000)) == (
        "farm jobs pruned: 3 removed, 2 kept, 4.2 MB")


def test_the_same_reason_after_a_lift_is_logged_again(env):
    d, item = env.d, "code/005_x"
    assert d._hold(item, "waits") and not d._hold(item, "waits")
    d.log.append("hold", item=item, reason="waits")
    d.log.append("start", item=item)
    assert item not in d.holds and d._hold(item, "waits")
    d.log.append("hold", item=item, reason="waits")
    d.log.append("hold", item="code/006_y", reason="other")
    d.log.append("finish", item="code/006_y", status="done")
    assert d._live_holds() == {item: "waits"}           # the second hold stands; 006's finish passed its own
    d.log.append("stage", item=item)
    assert d.holds == {} and d._live_holds() == {}
