"""169: a red no longer holds the queue silently for hours (helium-hustle 271, Dec 6: a status
line of "done; committed b3fe2e0 on …" held 272 for 4.5 h). A status line that starts with a
valid word is read as that word; a red that would still hold first gets an emergency response
item, whose verdict lands the branch, releases the queue or holds it."""

import pytest

from conductor import daemon_emergency, executor, items, notify, state
from conductor.util import read_text

LINE_271 = "done; committed b3fe2e0 on conductor/271_earth_tech_grid (RULES_REVISION 94 → 95)"


def test_271s_status_line_reads_as_done(tmp_path):
    r = tmp_path / "r.md"
    r.write_text(f"status: {LINE_271}\nblocks: none\ncarry: none\n", encoding="utf-8")
    header, problem = executor.read_header(r)
    assert problem is None and header["status"] == "done"
    assert header["status_note"] == "committed b3fe2e0 on conductor/271_earth_tech_grid (RULES_REVISION 94 → 95)"


@pytest.mark.parametrize("value, status", [
    ("Done, all bars met", "done"), ("PARTIAL: one gate unmet", "partial"), ("**red** — tests fail", "red"),
    ("partial - see below", "partial"), ("done.", "done"), ("`done`", "done"), ("Red", "red"),
    ("finished; committed", None), ("redone", None), ("not done", None)])
def test_a_status_line_starting_with_a_valid_word(tmp_path, value, status):
    r = tmp_path / "r.md"
    r.write_text(f"status: {value}\nblocks: none\ncarry: none\n", encoding="utf-8")
    header, problem = executor.read_header(r)
    assert (header["status"] if problem is None else None) == status


def test_verdicts_and_machine_reds():
    assert daemon_emergency.verdict("land — committed; only the status line failed") == (
        "land", "committed; only the status line failed")
    assert daemon_emergency.verdict("**Release**: 002 is unrelated")[0] == "release"
    assert daemon_emergency.verdict("maybe land it") == (None, "maybe land it")
    assert daemon_emergency.machine_level(["interrupted: the machine restarted"])
    assert daemon_emergency.machine_level(["launch failed: x"])
    assert not daemon_emergency.machine_level(["report status 'finished' is not done/partial/red"])


def test_an_e_name_is_an_emergency_responses(tmp_path):
    p = tmp_path / "E2_x.md"
    p.write_text("---\nrepo: code\n---\nhi\n", encoding="utf-8")
    assert "emergency response's" in items.parse(p, "code").errors[-1]
    p.write_text("---\nrepo: code\ntemplate: emergency\nreadonly: true\n---\nhi\n", encoding="utf-8")
    assert items.parse(p, "code").errors == [] and items.parse(p, "code").num == 0


def er_body(monkeypatch, resolve: str) -> None:
    monkeypatch.setattr(daemon_emergency, "EMERGENCY_BODY",
                        "{facts}\nFAKE header status: done\\nblocks: none\\ncarry: none\\nresolve: " + resolve + "\n")


UNREADABLE = "# A\nFAKE commit a.txt a\nFAKE header status: finished; committed it\\nblocks: none\\ncarry: none"


@pytest.mark.slow
def test_an_emergency_response_lands_a_bookkeeping_red_and_the_queue_moves(env, monkeypatch):
    er_body(monkeypatch, "land — the work is committed; only the status line was unreadable")
    env.d.cfg.emergency_response = True
    env.queue("001_a", UNREADABLE)
    env.queue("002_b", "FAKE report done")
    env.tick_until(lambda: env.finished("code/002_b"))
    fin = env.finished("code/001_a")
    assert fin.detail["status"] == "red" and fin.detail["emergency"] == "code/E1_emergency"
    [red] = env.events("red")
    assert red.detail["emergency"] == "code/E1_emergency"
    states = [(e.detail["state"], e.detail["er"]) for e in env.events("emergency")]
    assert states == [("queued", "code/E1_emergency"), ("landing", "code/E1_emergency"),
                      ("landed", "code/E1_emergency")]
    assert env.events("emergency")[0].detail["mode"] == "active"
    assert env.finished("code/002_b").detail["status"] == "done"
    assert not env.events("hold")                       # the queue waited, it never held
    assert [e.detail["by"] for e in env.events("clear")] == ["conductor"]
    assert (env.repo / "a.txt").is_file()               # 001's work is on main
    prompt = read_text(env.control / "reports" / "code__E1_emergency.prompt.md")
    assert "conductor emergency response" in prompt and "Emergency response for test" in prompt
    assert "Mode: **active**: queued behind it in `code`: 002_b." in prompt
    assert "red because: report status" in prompt and "conductor/001_a" in prompt
    titles = [t for t, _, _ in env.toasts]
    assert any("emergency response landed 001_a" in t for t in titles)
    assert not any("001_a red" in t or "held" in t for t in titles)
    assert state.scan(env.d.cfg, env.d.log).red_hold == {}


@pytest.mark.slow
def test_a_release_runs_the_next_item_and_keeps_the_red(env, monkeypatch):
    er_body(monkeypatch, "release — 002 touches nothing 001 did")
    env.d.cfg.emergency_response = True
    env.queue("001_a", "FAKE report red")
    env.queue("002_b", "FAKE report done")
    env.tick_until(lambda: env.finished("code/002_b"))
    assert [e.detail["state"] for e in env.events("emergency")] == ["queued", "released"]
    assert env.finished("code/001_a").detail["status"] == "red"
    assert "code/001_a" in [e.item for e in state.scan(env.d.cfg, env.d.log).unreviewed()]
    assert any("released the queue past 001_a" in t for t, _, _ in env.toasts)


@pytest.mark.slow
def test_a_hold_or_a_refused_release_holds_with_the_diagnosis(env, monkeypatch):
    er_body(monkeypatch, "release — it looks unrelated")
    env.d.cfg.emergency_response = True
    env.queue("001_a", "FAKE report red")
    env.queue("002_b", "FAKE report done", depends_on="001_a")
    env.tick_until(lambda: env.events("hold"))
    [held] = [e for e in env.events("emergency") if e.detail["state"] == "held"]
    assert "release refused: code/002_b depends on code/001_a" in held.detail["diagnosis"]
    [hold] = env.events("hold")
    assert "emergency response: release refused" in hold.detail["reason"] and "clear: code" in hold.detail["reason"]
    titles = [t for t, _, _ in env.toasts]
    assert any(t.endswith("held: 001_a") or "held: 001_a" in t for t in titles)
    assert not any("002_b held" in t for t in titles)       # one toast: the emergency's
    inbox = read_text(env.control / "inbox.md")
    assert "could not resolve red code/001_a" in inbox


def test_no_emergency_response_when_switched_off_or_for_a_machine_red(env):
    rec = {"repo": "code", "item": "code/001_a", "outcome": {"reasons": ["x"], "launch_failed": False}}
    assert env.d._launch_emergency(rec, "stop") is None             # the test config turns it off
    env.d.cfg.emergency_response = True
    assert env.d._launch_emergency(rec, "continue") is None         # it holds nothing
    rec["outcome"]["reasons"] = ["interrupted: executor gone after a daemon restart"]
    assert env.d._launch_emergency(rec, "stop") is None
    assert env.d._launch_emergency({**rec, "template": "watch"}, "stop") is None


def test_its_toasts():
    assert notify.note("finish", "code/001_a", "code", {"status": "red", "emergency": "code/E1_emergency"}) is None
    assert notify.note("finish", "code/E1_emergency", "code", {"status": "done", "template": "emergency"}) is None
    n = notify.note("emergency", "code/001_a", "code", {"state": "held", "diagnosis": "tests fail"}, short=True)
    assert n.line == "held: 001_a" and n.body == "tests fail" and n.label == "error"
    assert notify.note("emergency", "code/001_a", "code", {"state": "queued"}) is None
