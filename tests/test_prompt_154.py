"""Prompt 154: what the planner reads costs tokens only where it bears on a decision
(helium-hustle session 16, ~190k tokens, much of it repeated tool output)."""

from conductor import inbox, parked, planner_mcp, planner_read, session, state

QS = ["Oracle in the ladder? (default: yes)", "Which seed? (default: 7)"]


def scan(env):
    return state.scan(env.d.cfg, env.d.log)


def test_staging_questions_quoted_until_a_read_this_session_then_one_line(env):
    """helium 154/155/158's were re-quoted in 3-4 consecutive reads."""
    log = env.d.log
    log.append("checkpoint", label="start", by="planner", session="session.md", number=3)
    log.append("enqueue", item="code/002_next", template=None)
    log.append("staged", item="code/002_next", questions=QS, plan="p")
    st = log.append("start", item="code/002_next", stage_defaults=QS)
    view = scan(env)
    view.running["code/002_next"] = {"repo": "code", "name": "002_next", "started": st.ts}
    lines = inbox.staged_questions(log, view)
    assert "Oracle in the ladder?" in "\n".join(lines)                 # not read yet: quoted
    rd = log.append("read", through=st.id - 1)                        # a mark short of its start
    assert "Oracle in the ladder?" in "\n".join(inbox.staged_questions(log, view))
    rd = log.append("read", through=st.id)
    [line] = inbox.staged_questions(log, view)
    assert f"its 2 questions quoted before read #{rd.id}" in line and "an amendment while it runs" in line
    # a new session's digest quotes them again: only a read after its checkpoint folds them
    log.append("checkpoint", label="start", by="planner", session="session.md", number=4)
    view = scan(env)
    view.running["code/002_next"] = {"repo": "code", "name": "002_next", "started": st.ts}
    assert "Oracle in the ladder?" in "\n".join(inbox.staged_questions(log, view))


def test_a_saved_pick_goes_from_picks_once_its_report_is_reviewed(env, monkeypatch):
    log = env.d.log
    fin = log.append("finish", item="code/003_art", repo="code", status="done")
    info = inbox.picks.PickInfo("code/003_art", "code/art/p/manifest.json", "art_r1", "saved")
    info.saved_at, info.changed, info.notes = fin.ts, 1, 0
    monkeypatch.setattr(inbox.picks, "pending", lambda cfg, view, log: [info])
    monkeypatch.setattr(inbox.picks, "scan_choices", lambda control: {})
    assert any("art_r1 saved" in ln for ln in inbox.pick_lines(env.d.cfg, log, scan(env)))
    log.append("reviewed", item="code/003_art", finish=fin.id, status="done", by="planner")
    assert inbox.pick_lines(env.d.cfg, log, scan(env)) == []


def test_routine_events_hide_behind_a_count_and_a_finish_shows_once(env):
    log = env.d.log
    log.append("reaped", item="code/001_a", repo="code", processes=[{"name": "node.exe", "pid": 4}], context="x")
    log.append("queue_empty", repo="code", last="code/001_a")
    log.append("memory", level="pressure", was="ok", commit=1, limit=2, percent=50, free=1)
    log.append("tell", item="code/001_a", text="started beside you", by="conductor")
    log.append("tell", item="code/001_a", text="Matt says hi", by="planner")
    log.append("finish", item="code/001_a", repo="code", status="done", carry="the long carry")
    text = inbox.render(env.d.cfg, log, scan(env))
    assert "5 routine (process kills" in text   # 177: the env's own daemon_start too
    assert "node.exe" not in text and "is empty" not in text
    assert "started beside you" not in text and "Matt says hi" in text
    assert text.count("the long carry") == 1 and "code/001_a finished **done**" in text   # its line stays, carry once


def test_an_accepted_receipt_cuts_its_event_lines_a_refusal_keeps_them():
    body = "- #12 3:53pm amendment #12 for code/130_x (while running): " + "rulings " * 40 + "\n- Any building\n"
    text = planner_mcp.say_receipt({"outcome": "accepted", "result": "delivered #12"}, body)
    [line] = text.splitlines()[1:]                                     # the body's own bullet is no event
    assert len(line) == planner_mcp.EVENT_CHARS and line.endswith("…")
    text = planner_mcp.say_receipt({"outcome": "refused", "reason": "no"}, body)
    assert "rulings " * 40 in text


def test_a_park_replace_names_the_line_by_its_start():
    long = "Projects and Research views: a Hide completed checkbox at the top of each " * 3
    assert parked.gist(long).endswith("…") and len(parked.gist(long)) == parked.GIST
    ev = type("E", (), {"detail": {"op": "replace", "was": long, "line": long + " more", "waiting": [long]},
                        "repo": "code", "id": 9, "item": None, "kind": "parked_edit", "ts": "2026-11-28T10:00:00-08:00"})()
    text = inbox.describe(ev)
    assert text.count("Projects and Research") == 1 and "more" not in text


def test_a_reports_first_read_has_what_matt_decides_and_all_drops_the_diff_review_lists(env):
    (env.control / "reports").mkdir(exist_ok=True)
    (env.control / "reports" / "code__008_art.md").write_text(
        "status: done\nblocks: none\ncarry: the carry\nslow: none\nmodel: claude-opus-5-5\n\n# 008: art\n\n"
        "## What changed\n\n- lots\n- **Diff review:** 3 found, 3 fixed, 0 rejected.\n  - one\n  - two\n- after\n\n"
        "## For Matt\n\n- pick a colour\n\nReport written to C:\\x\n", encoding="utf-8")
    text, err = planner_read.read(env.cfg, "report", "8")
    assert not err and text.startswith("status: done\ncarry: the carry\n# 008: art\n\n## For Matt\n\n- pick a colour")
    assert "- What changed (" in text and "- lots" not in text and "model:" not in text
    text, _ = planner_read.read(env.cfg, "report", "8", section="all")
    assert "3 found, 3 fixed" in text and "  - one" not in text and "- after" in text and "Report written" not in text
    text, _ = planner_read.read(env.cfg, "report", "8", section="full")
    assert "  - one" in text and "model: claude-opus-5-5" in text


def test_start_session_returns_the_habits_with_planner_md_and_the_digest_names_them(env):
    (env.control / "habits.md").write_text("# test — planner habits\n\n- be brief\n- check bars\n", encoding="utf-8")
    assert session.habits_count(env.control) == 2
    habits = "\n".join(session.planner_habits(env.control))
    assert habits.count("## Planner habits") == 1 and "- be brief" in habits


def test_status_lists_only_the_bridges_writes(env):
    log = env.d.log
    log.append("checkpoint", label="start", by="planner", session="session.md", number=5)
    log.append("enqueue", item="code/004_mine", template=None, via="mcp")
    text = planner_read.project_status(env.cfg)
    assert "planner writes since session #5 began" in text and ": 1" in text and "004_mine" not in text
    log.append("enqueue", item="code/005_theirs", template=None)
    text = planner_read.project_status(env.cfg)
    assert ": 2, 1 over the bridge (below)" in text and "queued code/005_theirs (bridge)" in text
