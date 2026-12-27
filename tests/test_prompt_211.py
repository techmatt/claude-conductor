"""Prompt 211: a held item takes amendments, and `waits_for` announces it as ready once another
project's item finishes."""

import pytest
from conftest import CONTROL_GITIGNORE, send
from test_planner_mcp import alive, call

from conductor import cli, config, inbox, planner_read, state, waits
from conductor.events import EventLog

REF = "mathwarriors/app/045_escape_menu"


def hold(env, name: str, body: str = "FAKE commit b.txt b", **meta):
    p = env.control / "proposed" / f"{name}.md"
    head = "".join(f"{k}: {v}\n" for k, v in {"repo": "code", **meta}.items())
    p.write_text(f"---\n{head}---\n{body}\n", encoding="utf-8", newline="\n")
    return p


@pytest.fixture
def other(env, monkeypatch):
    """A second project's control folder beside the test's, its item 045 queued."""
    monkeypatch.setattr(waits, "CHECK_SECONDS", 0)
    monkeypatch.setattr(planner_read, "remembered", lambda: [])
    control = env.root / "math-control"
    (control / "queue" / "app").mkdir(parents=True)
    (control / ".gitignore").write_text(CONTROL_GITIGNORE, encoding="utf-8")
    (control / "conductor.toml").write_text('project = "mathwarriors"\n[repos]\napp = "../code"\n', encoding="utf-8")
    (control / "queue" / "app" / "045_escape_menu.md").write_text("---\nrepo: app\n---\nMenu.\n", encoding="utf-8")
    return config.load(control, claim=False)


def finish(other, status: str) -> None:
    log = EventLog(other.events_db)
    log.append("finish", item="app/045_escape_menu", status=status)
    log.close()
    done = other.path("done", "app")
    done.mkdir(parents=True, exist_ok=True)
    other.path("queue", "app", "045_escape_menu.md").rename(done / "045_escape_menu.md")


def digest(env) -> str:
    d = env.d
    view = state.scan(d.cfg, d.log)
    return inbox.render(d.cfg, d.log, view)


@pytest.mark.slow
def test_an_amendment_to_a_held_item_reaches_it_once_approved(env):
    hold(env, "002_menu")
    alive(env)
    text, err = call(env, "amend", {"item": "002", "text": "FAKE commit c.txt c"})
    assert not err and "held: kept with it, appended to the prompt at launch once it is approved" in text
    env.d.tick()
    assert not env.events("start") and (env.control / "proposed" / "002_menu.md").is_file()
    text, _ = call(env, "read", {"what": "item", "name": "002"})
    assert "proposed (not approved)" in text and "while held: FAKE commit c.txt c" in text
    send(env, "reorder: proposed 002_menu")                     # a no-op keeps it
    hold(env, "001_other")
    send(env, "reorder: proposed 002_menu 001_other")           # and it follows a new number
    send(env, "approve: 001_menu")
    env.tick_until(lambda: env.finished("code/001_menu"))
    assert (env.repo / "b.txt").is_file() and (env.repo / "c.txt").is_file()
    assert [e.detail["via"] for e in env.events("delivered")] == ["prompt"]


@pytest.mark.parametrize("status", ["done", "partial", "red"])
def test_a_held_item_is_announced_once_when_its_item_finishes_and_stays_held(env, other, status):
    hold(env, "225_escape_menu", waits_for=REF)
    env.d.tick()
    env.d.tick()
    assert not env.events("held_ready") and "## Held items" not in digest(env)
    assert f"code/225_escape_menu waits for {REF}" in planner_read.project_status(env.d.cfg)
    finish(other, status)
    for _ in range(3):
        env.d.tick()
    [ev] = env.events("held_ready")
    assert (ev.item, ev.detail["waits_for"], ev.detail["status"]) == ("code/225_escape_menu", REF, status)
    said = f"code/225_escape_menu is ready to approve: {REF} finished **{status}**"
    assert said in digest(env) and said in planner_read.project_status(env.d.cfg)
    assert said in planner_read.brief_inbox(digest(env))
    send(env, "session: start")
    assert said in (env.control / "session.md").read_text(encoding="utf-8")
    assert said in digest(env)                                  # past the read mark too
    toasts = [t for t in env.toasts if "ready to approve" in t[0]]
    assert len(toasts) == 1 and f"{REF} finished {status}" in toasts[0][1]
    assert (env.control / "proposed" / "225_escape_menu.md").is_file() and not env.events("enqueue")
    # A restart, a rewrite of its body and a new number announce nothing more.
    env.d.log.close()
    env.d = env.new_daemon()
    hold(env, "225_escape_menu", "FAKE report done", waits_for=REF)
    hold(env, "224_other")
    send(env, "reorder: proposed 225_escape_menu 224_other")
    env.d.tick()
    assert len(env.events("held_ready")) == 1 and "code/224_escape_menu is ready to approve" in digest(env)
    send(env, "cancel: proposed/224_escape_menu")
    assert "## Held items" not in digest(env)


def test_waits_for_naming_nothing_is_refused_when_written(env, other):
    alive(env)

    def write(ref, **kw):
        return call(env, "queue_item", {"repo": "code", "name": "menu", "body": "FAKE ok", "held": True,
                                        "meta": {"waits_for": ref}, **kw})
    for ref, why in [("nope/app/045_escape_menu", "no project 'nope'"),
                     ("mathwarriors/web/045_escape_menu", "has no repo 'web'; its repos: app"),
                     ("mathwarriors/app/045_escape", "no item '045_escape'; 045 there is 045_escape_menu")]:
        text, err = write(ref)
        assert err and why in text and "nothing was written" in text
    assert not list((env.control / "proposed").glob("*.md"))
    text, err = write(REF, held=False)
    assert err and "is for a held item" in text
    text, err = write(REF)
    assert not err and f"announced as ready to approve once {REF} has finished" in text
    # Over the file bridge the receipt refuses it.
    hold(env, "300_x", waits_for="mathwarriors/app/046_gone")
    hold(env, "301_y", waits_for="045")
    env.d.tick()
    got = [(env.control / "receipts" / "proposed" / f"{n}.md").read_text(encoding="utf-8") for n in ("300_x", "301_y")]
    assert all("outcome: \"refused\"" in t for t in got) and "no item '046_gone'" in got[0]
    assert "<project>/<repo>/<NNN_name>" in got[1]


def test_an_item_waited_for_that_is_gone_is_said_and_a_queued_waits_for_warned(env, other):
    hold(env, "225_escape_menu", waits_for=REF)
    other.path("queue", "app", "045_escape_menu.md").unlink()
    env.d.tick()
    assert "which is gone" in digest(env) and not env.events("held_ready")
    env.queue("001_long", env.hold(), waits_for=REF)
    env.d.tick()
    assert "holds nothing in the queue" in env.events("enqueue")[0].detail["warning"]
    env.release()


def test_the_cli_amends_a_held_item(env, capsys):
    hold(env, "007_x")
    assert cli.main(["amend", "007", "more", "--control", str(env.control)]) == 0
    assert "once it is approved" in capsys.readouterr().out
    env.tick_until(lambda: env.events("amended"))
    assert env.events("amended")[0].detail["state"] == "held"
