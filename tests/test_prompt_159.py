"""Prompt 159: a leaner inbox (helium-hustle session 18 re-read every resolved question's body
and answer on each "review all"), and a watch never tells an item on design or sizing."""

from pathlib import Path

from conductor import inbox, state

LONG = "Shrink nothing; keep the capstone's binding costs as written and " + "x" * 300
BODY = "Should the Telescope cost more than Conditional Logic? " + "y" * 300


def scan(env):
    return state.scan(env.d.cfg, env.d.log)


def test_resolved_questions_are_one_line_and_a_reviewed_items_are_hidden(env):
    log = env.d.log
    for item, q in (("code/001_done", "q-001-a"), ("code/002_live", "q-002-a")):
        log.append("ask", item=item, question=q, text=BODY, default="yes")
        log.append("answer", item=item, question=q, outcome="answered", text=LONG, by="planner")
    log.append("ask", item="code/002_live", question="q-002-b", text=BODY, default="seed 7")
    log.append("default", item="code/002_live", question="q-002-b", outcome="default", text="seed 7")
    log.append("tell", item="code/002_live", text=LONG, answers="q-002-a", by="planner")
    fin = log.append("finish", item="code/001_done", repo="code", status="done")
    log.append("finish", item="code/002_live", repo="code", status="done")
    log.append("reviewed", item="code/001_done", finish=fin.id, status="done", by="planner")
    text = inbox.render(env.d.cfg, log, scan(env))
    section = text.split("## Questions resolved\n", 1)[1].split("\n## ", 1)[0]
    rows = [ln for ln in section.splitlines() if ln.startswith("- ")]
    assert len(rows) == 2 and "q-001-a" not in text                      # reviewed: settled, counted
    assert "`q-002-a` (code/002_live) answered: Shrink nothing" in rows[0] and rows[0].endswith("… (by planner)")
    assert "`q-002-b` (code/002_live) default: seed 7" in rows[1]
    assert "Telescope" not in text and "x" * 90 not in text               # no body, answer cut
    assert 'read(what="question", name=<id>)' in section
    assert "of reviewed items" in text
    [msg] = [ln for ln in text.splitlines() if "as the answer to `q-002-a`" in ln]
    assert len(msg) < 200 and "Shrink nothing" in msg


def test_a_late_answer_is_a_tail_on_its_questions_line():
    ev = inbox.Event
    evs = [ev(1, "2026-11-30T10:00:00", "default", item="code/003_x", repo=None, paths=[],
              detail={"question": "q-3", "outcome": "default", "text": "keep it"}),
           ev(2, "2026-11-30T10:05:00", "late", item="code/003_x", repo=None, paths=[],
              detail={"question": "q-3", "outcome": "default", "text": "no, change it"})]
    [line, hint] = inbox.resolved_lines(evs)
    assert "`q-3` (code/003_x) default: keep it · late answer #2 ignored: no, change it" in line
    assert hint.strip().startswith("Full text")


def test_the_watch_template_keeps_tells_off_design_and_sizing():
    text = (Path(inbox.__file__).parent / "templates" / "watch.md").read_text(encoding="utf-8")
    assert "time, commits,\n  stalls or process only" in text
    assert "**Never on design, sizing or content**" in text and "under **Recommend**" in text
    assert "the goal is X; leave Y" not in text
