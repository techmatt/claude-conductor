"""The night shift: the stall check, the watch item and the stuck escalation."""

import json
import re
from datetime import datetime, timedelta

import pytest

from conductor import config, daemon_watch, items, nightshift, questions, state
from conductor import session as session_mod
from conductor.util import now, read_text


def night_cfg(env, **values) -> None:
    """Checks every tick and a tiny silence threshold, unless a test says otherwise."""
    for k, v in {"watch_check_minutes": 0.0001, "watch_quiet_minutes": 0.0001, **values}.items():
        setattr(env.d.cfg, k, v)


def watch_prompt(env, ev) -> str:
    name = ev.item.split("/", 1)[1]
    return read_text(env.control / "reports" / f"code__{name}.prompt.md")


@pytest.mark.slow
def test_a_stall_is_flagged_and_a_watch_tells_the_item(env, monkeypatch):
    monkeypatch.setattr(daemon_watch, "WATCH_BODY", "{reason}\nFAKE note ## Actions\\n- tell: code/001_long "
                        "post where you are\\n- cancel: code/001_long\n")
    night_cfg(env)
    env.queue("001_long", "FAKE until-message 30")
    env.tick_until(lambda: env.events("watch"))
    [flag] = env.events("watch_flag")
    assert flag.detail["flag"] == "quiet" and flag.item == "code/001_long" and "watch" not in flag.detail
    [watch] = env.events("watch")
    assert watch.item == "code/W1_watch" and "no progress line" in watch.detail["reason"]
    env.tick_until(lambda: env.finished("code/W1_watch") and env.finished("code/001_long"))
    text = watch_prompt(env, watch)
    assert "Watch over test" in text and "> FAKE until-message 30" in text     # the item's prompt, quoted
    assert "Why conductor launched this watch:" in text and "The planner adds" not in text
    [tell] = env.events("tell")
    assert tell.item == "code/001_long" and tell.detail["by"] == "watch" and tell.detail["text"] == "post where you are"
    assert env.events("delivered")[0].detail["tell"] == tell.id
    assert any("watch action `cancel: code/001_long` not carried out" in w.detail["note"] for w in env.events("warning"))
    # De-duplicated: the same silence is one flag however many checks see it (its reply starts a new one).
    assert [e.detail["key"] for e in env.events("watch_flag")].count("quiet:code/001_long:0") == 1
    inbox = read_text(env.control / "inbox.md")
    night = inbox.split("## Night shift", 1)[1].split("\n## ", 1)[0]
    assert re.search(r"- \d+ watch(es)? \(.*\), 1 tells/answers; latest report reports/code__W\d+_watch.md", night)
    assert f"#{tell.id} message #{tell.id} for code/001_long: post where you are (by watch)" in night
    assert "code/W1_watch" not in inbox.split("## Unreviewed reports", 1)[-1].split("##", 1)[0]
    env.signal("planner-1.signal", "by: planner\nreviewed: code/W1_watch")     # needs none, and breaks nothing
    rec = env.control / "receipts" / "signals" / "planner-1.md"           # 129: a no-op in its receipt
    env.tick_until(lambda: rec.exists() and "needs no review" in rec.read_text(encoding="utf-8"))
    # Watches have their own series (Word Warriors 093_watch beside 093_hunt5_calls): the queue's
    # next number is still one past the last real item, and the next watch one past the last.
    view = state.scan(env.d.cfg, env.d.log)
    watches = [e.item for e in env.events("watch")]
    assert watches == [f"code/W{n}_watch" for n in range(1, len(watches) + 1)]
    assert nightshift.queue_name(env.d.cfg, view, "code", "next") == "002_next"
    assert nightshift.watch_name(view, "code") == f"W{len(watches) + 1}_watch"
    assert "watch item's" in items.parse(env.queue("W3_x", "FAKE report done"), "code").errors[-1]


@pytest.mark.slow
def test_no_watch_while_the_planner_is_active_until_asked(env):
    night_cfg(env)
    env.signal("planner-1.signal", "by: planner\ncheckpoint: working")
    env.queue("001_long", env.hold())
    env.tick_until(lambda: env.events("watch_flag"))
    [flag] = env.events("watch_flag")
    assert flag.detail["watch"].startswith("skipped: a planner session is active")
    assert not env.events("watch")
    env.signal("planner-2.signal", "by: planner\nwatch: now")
    env.tick_until(lambda: env.events("watch"))
    assert env.events("watch")[0].detail["by"] == "planner"
    env.signal("planner-3.signal", "by: planner\nwatch: now")      # one at a time
    env.tick_until(lambda: list((env.control / "signals").glob("planner-3.signal.bad")))
    receipt = read_text(env.control / "receipts" / "signals" / "planner-3.md")
    assert "outcome: \"refused\"" in receipt and "a watch is already queued or running" in receipt
    env.release()
    env.tick_until(lambda: env.finished("code/001_long"))


def assert_each_once(text: str) -> None:
    """No section heading and no event line (`- <clock> #<id> …`) appears twice."""
    heads = [ln for ln in text.splitlines() if ln.startswith("#")]
    ids = re.findall(r"^- \d{1,2}:\d\d[ap]m #(\d+) ", text, flags=re.M)
    assert len(heads) == len(set(heads)), heads
    assert len(ids) == len(set(ids)), ids


@pytest.mark.slow
def test_inbox_and_digests_print_each_section_once(env, tmp_path, monkeypatch):
    """Word Warriors' inbox printed everything after *Night shift* twice once (38)."""
    # Not this checkout's own reports: two of them may share a heading like `## Decisions`.
    monkeypatch.setattr(session_mod, "CONDUCTOR_ROOT", tmp_path / "no-conductor")
    env.queue("001_first", "FAKE report done")
    env.tick_until(lambda: env.finished("code/001_first"))
    env.queue("002_ask", "FAKE ask " + json.dumps({"question": "Which?", "block": True}) + "\nFAKE report done")
    env.tick_until(lambda: questions.scan(env.control))
    [q] = questions.scan(env.control)
    q.answer_path.write_text("This one.\n", encoding="utf-8")
    env.tick_until(lambda: env.finished("code/002_ask"))
    env.d.log.append("watch_flag", key="memory:1", flag="memory", text="memory pressure")   # a *Night shift* line
    env.d.write_inbox(force=True)
    inbox = read_text(env.control / "inbox.md")
    for title in ("## Night shift", "## Finished", "## Questions resolved", "## Now"):
        assert title in inbox
    assert_each_once(inbox)
    env.signal("planner-1.signal", "by: planner\nreview: all")
    env.tick_until(lambda: env.events("review"))
    assert_each_once(read_text(env.control / "review.md"))
    env.signal("planner-2.signal", "by: planner\nsession: start")
    env.tick_until(lambda: env.events("checkpoint"))
    session = read_text(env.control / "session.md")
    assert "## Night shift" in session and "## Questions resolved" in session
    assert_each_once(session)


def test_routine_watches_are_one_line(env):
    """Word Warriors session 13: a night of watches was ~45 digest lines. Launches and `done`
    reports become one count line; a tell, an answer, a flag or another report stays its own."""
    log, cfg = env.d.log, env.d.cfg
    mark = log.max_id()
    for n in range(1, 4):
        log.append("watch", item=f"code/W{n}_watch", reason="every 30 minutes")
        status = "partial" if n == 2 else "done"
        log.append("finish", item=f"code/W{n}_watch", paths=[f"reports/code__W{n}_watch.md"], template="watch",
                   status=status)
    tell = log.append("tell", item="code/001_x", text="post where you are", by="watch")
    log.append("tell", item="code/001_x", text="from the planner", by="planner")
    log.append("watch_answer", item="code/001_x", question="001_x__1", text="yes", source="the prompt",
               watch="code/W3_watch")
    log.append("watch_flag", item="code/001_x", key="quiet:x", flag="quiet", text="no progress line")
    rows = nightshift.lines(cfg, log, state.scan(cfg, log), mark)
    text = "\n".join(rows)
    assert sum("watches (" in r for r in rows) == 1
    assert "3 watches (" in text and "2 tells/answers; latest report reports/code__W3_watch.md" in text
    assert "watch report code/W2_watch **partial**" in text and "W1_watch **done**" not in text
    assert f"#{tell.id} message #{tell.id}" in text and "from the planner" not in text
    assert "the watch answered `001_x__1`" in text and "watch flag (quiet)" in text
    from conductor import inbox
    other = inbox.render(cfg, log, state.scan(cfg, log)).split("## Other", 1)[1].split("\n## ", 1)[0]
    assert "from the planner" in other and "post where you are" not in other and "answered" not in other


def test_the_report_footer_under_actions_is_no_action(env):
    """Word Warriors W10-W17: `## Actions` is a watch report's last heading, so the footer every
    report ends with sat under it and was refused as an action, a warning each run."""
    report = env.control / "reports" / "code__W1_watch.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(f"# Watch\n\n## Actions\n\n- none\n\nReport written to {report}\n", encoding="utf-8")
    env.d._watch_actions({"item": "code/W1_watch", "report": str(report)})
    assert not env.events("warning")
    report.write_text(f"## Actions\n\n- cancel: code/001_x\n\n`Report written to {report}`\n", encoding="utf-8")
    env.d._watch_actions({"item": "code/W1_watch", "report": str(report)})
    [w] = env.events("warning")
    assert w.detail["action"] == "cancel: code/001_x"       # a real unknown action still warns


def test_eta_and_night_rules():
    posted = datetime(2026, 10, 21, 23, 30).astimezone()
    assert nightshift.parse_eta("~12:10am", posted).day == 22                  # past midnight
    assert nightshift.parse_eta("5:40 pm", posted).hour == 17 and nightshift.parse_eta("5:40 pm", posted).day == 22
    assert nightshift.parse_eta("25m", posted).minute == 55 and nightshift.parse_eta("1h30m", posted).hour == 1
    assert nightshift.parse_eta("soon", posted) is None and nightshift.parse_eta("", posted) is None

    class Cfg:
        night_start_hour, night_end_hour = 18.0, 8.0
    assert nightshift.night(Cfg, datetime(2026, 10, 21, 12, 0).astimezone()) is None
    start, end = nightshift.night(Cfg, datetime(2026, 10, 22, 3, 0).astimezone())
    assert (start.day, start.hour, end.day, end.hour) == (21, 18, 22, 8)


def test_watches_run_only_on_flags_by_default(env):
    """185: no routine watch unless `watch_every_minutes` is set; old `[defaults]` keys of
    the backlog are ignored, not refused."""
    assert config.Config.watch_every_minutes == 0 and env.d.cfg.watch_every_minutes == 0
    toml = env.control / "conductor.toml"
    toml.write_text(toml.read_text(encoding="utf-8").replace("[defaults]", "[defaults]\nbacklog_night_hours = 6", 1),
                    encoding="utf-8")
    assert not hasattr(config.load(env.control, claim=False), "backlog_night_hours")
    env.queue("001_long", env.hold())
    env.tick_until(lambda: env.events("start"))
    assert not env.d._watch_due(now() + timedelta(hours=3))
    env.release()
    env.tick_until(lambda: env.finished("code/001_long"))


@pytest.mark.slow
def test_a_stuck_item_is_killed_red_and_the_emergency_takes_it(env, monkeypatch):
    """185: a watch says `stuck:`; the item, holding in a call (no tool call, so never told),
    posts nothing for `watch_stuck_minutes` and is killed red, emergency response queued."""
    monkeypatch.setattr(daemon_watch, "WATCH_BODY", "{reason}\nFAKE note ## Actions\\n- stuck: code/001_long "
                        "no progress for a while: post a progress line within the stuck time\n")
    monkeypatch.setattr(daemon_watch, "STUCK_EVERY", 0)
    night_cfg(env, watch_stuck_minutes=0.002, emergency_response=True)
    env.queue("001_long", env.hold())
    env.tick_until(lambda: env.events("stuck_kill"))
    [tell] = env.events("tell")
    assert tell.item == "code/001_long" and tell.detail["stuck"] is True and tell.detail["by"] == "watch"
    [kill] = env.events("stuck_kill")
    assert kill.item == "code/001_long" and kill.detail["tell"] == tell.id
    env.tick_until(lambda: env.events("red"))
    [red] = env.events("red")
    assert red.item == "code/001_long" and red.detail.get("emergency", "").startswith("code/E1_emergency")
    assert any(r.startswith("killed: stuck: a watch called it stuck") for r in red.detail["reasons"])
    assert "killed red, stuck" in read_text(env.control / "inbox.md")
    env.release()


def test_a_progress_line_after_the_stuck_tell_disarms_it(env):
    log = env.d.log
    rec = {"started": now().isoformat()}
    tell = log.append("tell", item="code/001_x", text="post", by="watch", stuck=True)
    assert env.d._stuck_tell("code/001_x", rec).id == tell.id
    log.append("tell", item="code/001_x", text="again", by="watch", stuck=True)
    assert env.d._stuck_tell("code/001_x", rec).id == tell.id       # the first one's clock, not reset
    log.append("progress", item="code/001_x", note="here")
    assert env.d._stuck_tell("code/001_x", rec) is None
    old = {"started": (now() + timedelta(minutes=1)).isoformat()}    # a later run (a retry) of the item
    log.append("tell", item="code/001_x", text="post", by="watch", stuck=True)
    assert env.d._stuck_tell("code/001_x", old) is None
