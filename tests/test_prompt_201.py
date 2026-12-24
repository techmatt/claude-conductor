"""Prompt 201: an amendment carries saved picks, a `match` in a long paragraph returns the block
around the matched line, and the digest hides an idle stretch's routine events."""

from datetime import timedelta

import pytest

from conductor import executor, inbox, picks, planner_match, planner_read, reds, state
from conductor.app import actions
from conductor.util import now, read_text

from test_needs_pick import picker, save
from test_planner_mcp import alive, call


# ---------------------------------------------------------------- amend with needs_pick
def amend(env, **kw):
    path = actions.amend(env.control, "code/002_wire", "Wire these.", by="planner", **kw)
    env.tick_until(lambda: env.events("amended") or env.events("amend_refused"))
    return path


def running(env) -> None:
    env.queue("002_wire", env.hold())
    env.tick_until(lambda: env.events("start"))


def test_an_amendment_to_a_running_item_carries_the_saved_choices_in_a_launchs_words(env):
    save(env, picker(env))
    running(env)
    amend(env, needs_pick="art_alts")
    [ev] = env.events("amended")
    assert ev.detail["text"] == "Wire these.\n" + picks.section(env.cfg, ["art_alts"]).rstrip()
    assert "- Hero (`hero`): `1` (warmer) — `code/picks/b.png`, changed\n  Matt's note: hair" in ev.detail["text"]
    assert ev.detail["needs_pick"] == ["art_alts"]
    env.release()


@pytest.mark.slow
def test_a_queued_items_amendment_brings_the_choices_into_its_prompt(env):
    save(env, picker(env))
    env.queue("001_long", env.hold())
    env.tick_until(lambda: env.events("start"))
    env.queue("002_wire", "FAKE report done", stage="false")
    env.d.tick()
    amend(env, needs_pick=["art_alts"])
    env.release()
    env.tick_until(lambda: env.finished("code/002_wire"))
    prompt = read_text(executor.RunPaths.for_name(env.d.cfg, "code", "002_wire").prompt)
    assert prompt.index("## Amendment #") < prompt.index("Matt's choices from picker `art_alts` (Hero art)")


@pytest.mark.parametrize("name, why", [("art_alts", "no saved choices for picker art_alts"),
                                       ("Not A Name", "must be a picker's name")])
def test_an_amendment_naming_an_unsaved_or_malformed_picker_is_refused(env, name, why):
    picker(env)
    running(env)
    path = amend(env, needs_pick=name)
    [ev] = env.events("amend_refused")
    assert why in ev.detail["reason"] and "nothing was delivered" in ev.detail["reason"]
    assert not path.exists() and not env.events("amended")
    env.release()


@pytest.mark.slow
def test_the_amend_tool_takes_needs_pick_and_refuses_an_unsaved_one_unwritten(env):
    manifest = picker(env)
    running(env)
    alive(env)
    args = {"item": "2", "text": "Wire these.", "needs_pick": "art_alts"}
    text, is_error = call(env, "amend", args)
    assert is_error and "no saved choices for picker art_alts" in text and "nothing was written" in text
    assert not list((env.control / "queue" / "code").glob("*.amend*"))
    save(env, manifest)
    text, is_error = call(env, "amend", args)
    assert not is_error and text.startswith("accepted: amendment #"), text
    assert "Matt's choices from picker `art_alts`" in env.events("amended")[0].detail["text"]
    env.release()


# ---------------------------------------------------------------- match in a long paragraph
def entry(n: int) -> str:
    return (f"  {{\n    id: 'hero{n:02}',\n    look: 'a long description of number {n} {'x' * 80}',\n"
            f"    moves: [\n      ab('zap{n:02}', 'Zap'),\n    ],\n    size: {n},\n  }},\n")


ROSTER = "import { ab } from './ab.js';\n\nexport const ROSTER = [\n" + "".join(entry(n) for n in range(60)) + "];\n"


def test_a_match_in_a_long_array_returns_its_entry_with_line_numbers():
    text, err = planner_match.bullet_read(ROSTER, "id: 'hero47'", "code/roster.ts")
    head, body = text.split("\n", 1)
    assert not err and body == entry(47).rstrip("\n")
    first = ROSTER.splitlines().index("    id: 'hero47',")          # 0-based: the line above it, 1-based
    assert head.startswith(f"(code/roster.ts, lines {first}-{first + 7} of ") and f"line {first + 1};" in head
    part = int(head.split("part=")[1].split("`")[0])
    assert "id: 'hero47'" in planner_read.parts(ROSTER)[part - 1]
    # a three-line block gives way to the entry around it
    assert planner_match.bullet_read(ROSTER, "zap47", "code/roster.ts")[0].split("\n", 1)[1] == body


def test_a_match_no_block_fits_returns_a_window_holding_it():
    flat = "const ROWS = [\n" + "".join(f"  ['row{n:03}', '{'y' * 60}'],\n" for n in range(300)) + "];\n"
    text, err = planner_match.bullet_read(flat, "row250", "code/rows.ts")
    assert not err and "'row250'" in text and "'row245'" in text and "'row200'" not in text
    assert len(text.encode("utf-8")) < planner_match.LONG + 500
    line = "z" * 20000 + " needle " + "z" * 20000               # one huge line: cut around the match
    text, err = planner_match.bullet_read(line, "needle", "code/min.js")
    assert not err and " needle " in text and len(text) < planner_match.CAP


def test_many_matches_in_a_long_paragraph_list_the_matched_lines():
    text, err = planner_match.bullet_read(ROSTER, "look:", "code/roster.ts")
    assert err and text.startswith("60 places in code/roster.ts hold 'look:'")
    assert "- line 6: look: 'a long description of number 0" in text and "… 52 more" in text


def test_a_python_method_comes_whole_from_its_signature():
    body = "".join(f"        a{n} = {n}  # {'w' * 40}\n" for n in range(20))
    src = "class A:\n" + "".join(f"    def m{k}(\n        self,\n    ):\n{body}        return {k}00\n" for k in range(6))
    text, _ = planner_match.bullet_read(src, "return 300", "code/a.py")
    lines = text.splitlines()
    assert lines[1] == "    def m3(" and lines[-1] == "        return 300"
    assert planner_match.bullet_read(src, "def m3(", "code/a.py")[0].splitlines()[1:] == lines[1:]


# ---------------------------------------------------------------- the digest's idle weeks
def test_an_idle_stretch_fits_one_part_and_failures_still_show(env, monkeypatch):
    log = env.d.log
    for n in range(40):
        log.append("backlog_sleep", key=f"sleep:{n}:idle", reason="nothing eligible in the backlog " + "x" * 100)
        log.append("run_start", target="game", pid=n)
        log.append("run_ready", target="game", waited_seconds=4.5)
        log.append("run_stop", target="game", pid=n)
        log.append("daemon_stop", reason="signal", running=[])
        log.append("daemon_start", pid=n)
    failed = log.append("run_failed", target="game", error="port taken")
    crashed = log.append("daemon_stop", reason="error", running=[])
    log.append("daemon_start", pid=7, previous_end="x")
    died = log.append("daemon_died", pid=6, gap="17s", running=[])

    def render() -> str:
        return inbox.render(env.d.cfg, log, state.scan(env.d.cfg, log))
    text = render()
    assert len(planner_read.parts(text)) == 1
    assert "backlog_sleep" not in text and "`game` started" not in text and "daemon started" not in text
    red = text.split("## Red", 1)[1].split("\n## ", 1)[0]
    assert f"#{failed.id}" in red and f"#{died.id}" in red          # today's death stays, its start above it or not
    assert f"#{crashed.id}" in text.split("## Other", 1)[1]

    monkeypatch.setattr(reds, "now", lambda: now() + timedelta(days=2))
    text = render()
    assert f"#{died.id} daemon died, up again" in text and "the previous daemon" not in text
    assert f"#{failed.id}" in text.split("## Red", 1)[1]
