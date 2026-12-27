"""Prompt 213: a bare read of a long page gives its outline, a bold lead reads its paragraph, the
bundle says a decision once, and the digest its maintenance once."""

import pytest

from conductor import audits, events, inbox, planner_match, planner_read, questions, session, state

from conftest import git

BODY = "".join(f"**Lead {n}** (Matt): " + f"what lead {n} does, at length.\n" * 25 + "\n" for n in range(12))
PAGE = ("# Rules\n\nThe opening.\n\n## Rules\n\n**When.** From day 0.\n\n**Tracks** open late.\n\n- a bullet naming tracks\n\n"
        + BODY + "## Params\n\n- `x`: 1\n")


@pytest.fixture
def read(env):
    (env.repo / "docs").mkdir()
    (env.repo / "docs" / "rules.md").write_text(PAGE, encoding="utf-8")
    (env.repo / "docs" / "small.md").write_text("# Small\n\n## A\n\n- one\n", encoding="utf-8")
    (env.repo / "long.py").write_text('"""A module."""\n' + "x = 1\n" * 1000, encoding="utf-8")
    git(env.repo, "add", "-A")
    git(env.repo, "commit", "-qm", "docs")
    return lambda name, **kw: planner_read.read(env.cfg, "repo", f"code/{name}", **kw)


def test_a_bare_read_of_a_long_page_is_its_outline(read):
    text, err = read("docs/rules.md")
    assert not err and len(text.encode("utf-8")) < 2000
    assert "- Rules (" in text and "- Params (" in text and "The opening." in text
    assert "Bold leads in *Rules*: When | Tracks | Lead 0 | " in text and "what lead 5 does" not in text
    for kw in ({"section": "all"}, {"part": 1}):
        assert read("docs/rules.md", **kw)[0].startswith("# Rules\n\nThe opening."), kw
        assert "what lead 0 does" in read("docs/rules.md", **kw)[0], kw
    assert read("docs/small.md") == ("# Small\n\n## A\n\n- one", False)
    text, _ = read("long.py")
    assert '"""A module."""' in text and len(text) < 1000 and "Sections:" not in text
    assert read("long.py", part=1)[0].count("x = 1") == 1000


def test_a_conductor_doc_opens_with_its_outline_and_a_control_file_as_before(env):
    text, err = planner_read.read(None, "doc", "mcp")
    assert not err and "Sections:" in text and len(text.encode("utf-8")) < 2500
    assert len(planner_read.read(None, "doc", "mcp", section="all")[0]) > 5000
    (env.control / "state.md").write_text(PAGE, encoding="utf-8")
    assert planner_read.read(env.cfg, "state", "")[0].count("what lead 0 does") == 25


def test_a_bold_lead_reads_its_paragraph_and_lists_the_others(read):
    text, err = read("docs/rules.md", match="Tracks")           # a bullet only mentions it
    assert not err and "\n**Tracks** open late.\n" in text
    assert "Also held by 1 other line:\n- line 11: - a bullet naming tracks" in text
    assert "**When.** From day 0." in read("docs/rules.md", match="when")[0]
    many = "# P\n\n" + "".join(f"Paragraph {n} on tech levels.\n\n" for n in range(6)) + "**Tech level** is a count.\n"
    text, err = planner_match.bullet_read(many, "tech level", "p.md")
    assert not err and "**Tech level** is a count." in text and "Also held by 6 other lines:" in text
    assert planner_match.bullet_read(many, "on tech", "p.md")[1]         # no lead: the lines, as before
    bullet = "- **Focus:** one\n- two on focus\n\n**Focus group** three\n"
    assert planner_match.bullet_read(bullet, "focus", "p.md")[0].endswith("- **Focus:** one")


NOTES = ("## Needs a decision\n\n- The battle's `until_contact` pace, an unshipped arm: remove, or keep. Pick: remove.\n"
         "- Saves from before Dec 24 load through ten old keys: drop them, or keep. Pick: drop.\n")


def test_a_decision_its_report_carries_is_only_counted(env):
    env.d.log.append("finish", item="code/017_x", repo="code", status="done", report_status="done", audit=True)
    notes = audits.note_path(env.d.cfg, "code", "017_x")
    notes.parent.mkdir(parents=True, exist_ok=True)
    notes.write_text(NOTES, encoding="utf-8")
    report = env.control / "reports" / "code__017_x.md"

    def line():
        view = state.scan(env.d.cfg, env.d.log)
        return next(ln for ln in inbox.unreviewed_lines(view, view.unreviewed(), cfg=env.d.cfg))
    first = "- The battle's `until_contact` pace: remove the unshipped arm, or keep it. Pick: remove.\n"
    second = "- Old saves (before Dec 24, ten keys): drop the keys, or keep them. Pick: drop.\n"
    report.write_text("status: done\n\n## Deferred\n\n" + first + second, encoding="utf-8")
    assert "**2 audit note(s) need a decision** (in its report)" in line() and "until_contact" not in line()
    report.write_text("status: done\n\n## Deferred\n\n" + first, encoding="utf-8")       # one left out: said
    assert "(1 in its report): Saves from before Dec 24" in line() and "until_contact" not in line()
    report.write_text("status: done\n\n## Findings\n\n" + first + second, encoding="utf-8")   # a brief only names it
    assert "until_contact" in line() and "Saves from before" in line()
    questions.create(env.control, "code/017_x", "Saves from before Dec 24 load through ten old keys: drop or keep?",
                     ["drop", "keep"], "drop", False, 30, design=True)
    assert "(1 in its report or question): The battle's" in line() and "Saves from before" not in line()


def test_maintenance_says_state_md_only_where_it_adds(tmp_path):
    def due(body):
        (tmp_path / "state.md").write_text(f"# p\n\n## Maintenance\n\n{body}\n", encoding="utf-8")
        return session.maintenance_due(tmp_path)
    assert due("- `code`: workflow retro 511 (of 501) 2026-12-26; bug hunt 493 (cap the next near 1.5 hours) and "
               "general cleanup 494 2026-12-24; test cleanup 459, cleanup 471 2026-12-23. **A regular cleanup is due**: "
               "raise it.") == ["From `state.md`:", "- `code`: bug hunt 493 (cap the next near 1.5 hours) and general "
                                "cleanup 494 2026-12-24; **A regular cleanup is due**: raise it."]
    assert due("- bug hunt: 080\n- general cleanup due:\n  11 items since 068") == [
        "From `state.md`:", "- general cleanup due:", "  11 items since 068"]
    assert due("- bug hunt: 080 (Dec 3)") == []
    (tmp_path / "state.md").write_text("# p\n", encoding="utf-8")
    assert session.maintenance_due(tmp_path) == ["No *Maintenance* section in `state.md`."]


def test_a_digest_leaves_out_other_when_it_is_only_the_start_and_pushes(env):
    start = env.d.log.append("checkpoint", label="start", session="session.md", number=1, by="planner")
    env.d.log.append("closeout_push", pushed=["code"], failed=[])

    def render(heading):
        return inbox.render(env.d.cfg, env.d.log, state.scan(env.d.cfg, env.d.log), heading=heading)
    assert "## Other" in render(None) and "## Other" not in render("# T session 1")
    env.d.log.append("closeout_push", pushed=[], failed=["code"])
    assert "## Other" in render("# T session 1")
    assert not events.own_start(env.events("checkpoint")[0], None) and start
