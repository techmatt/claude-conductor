"""Prompt 163: a planner session's token churn (helium-hustle session 21): a brief inbox, one
bullet of a file read or dropped untyped, the state.md warning once a session, a project's
real name for a conductor prompt, a report with no sections whole, a guessed repo section free."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_planner_mcp import alive  # noqa: E402
from test_prompt_106 import state_text  # noqa: E402
from test_receipts import receipt  # noqa: E402

from conductor import planner_mcp, planner_read  # noqa: E402
from conductor.util import read_text  # noqa: E402

STATE = ("# State\n\n## Pending fixes\n\n- **fold warning**: repeats on every receipt\n  - seen 14 times\n"
         "  - session 20 filed it too\n- **inbox churn**: 8 reads a review\n  - 3-4k each\n\n"
         "## Next\n\n- **inbox** brief form\n")


def test_a_brief_inbox_with_one_unreviewed_report_is_small_and_the_whole_stays_a_section_away(env):
    env.queue("001_a", "FAKE report done")
    env.tick_until(lambda: env.events("finish"))
    for n in range(20):                 # the kind of thing the brief leaves out
        env.d.log.append("commit", scope="control", sha=f"{n:040d}", subject=f"state: line {n}")
    env.d.tick()
    whole = read_text(env.control / "inbox.md")
    text, err = planner_read.read(env.cfg, "inbox")
    assert not err and text.startswith("# Inbox — test (brief) · generated ")
    assert "## Unreviewed reports\n- code/001_a **done**" in text and "Each stays unreviewed" not in text
    assert "## Now" not in text and "Not shown: " in text and "Now (" in text
    assert len(text.encode("utf-8")) < 3200, len(text)          # ~800 tokens
    resolved = "# Inbox — t\n\n## Questions resolved\n\n- `q1` answered: long\n\n## Questions\n\n- `q2` open\n"
    assert "q1" not in planner_read.brief_inbox(resolved) and "- `q2` open" in planner_read.brief_inbox(resolved)
    assert len(whole) > len(text)
    assert planner_read.read(env.cfg, "inbox", section="all") == (whole.rstrip("\n"), False)
    assert planner_read.read(env.cfg, "inbox", section="now")[0].startswith("## Now\n")


def test_match_reads_one_top_level_bullet_with_its_sub_bullets(env):
    (env.control / "state.md").write_text(STATE, encoding="utf-8")
    text, err = planner_read.read(env.cfg, "state", match="FOLD  warning")
    assert (text, err) == ("(state.md › Pending fixes, line 5)\n- **fold warning**: repeats on every receipt\n"
                           "  - seen 14 times\n  - session 20 filed it too", False)
    text, err = planner_read.read(env.cfg, "state", match="3-4k")      # in a sub-bullet
    assert not err and text.endswith("- **inbox churn**: 8 reads a review\n  - 3-4k each")
    text, err = planner_read.read(env.cfg, "state", match="inbox")     # 171: the one whose bold lead it is
    assert not err and text.endswith("- **inbox** brief form")
    text, err = planner_read.read(env.cfg, "state", match="in")        # no lead is it: all 3 whole (198)
    assert not err and text.startswith("3 top-level bullets in state.md hold 'in', each whole:")
    assert "(state.md › Next, line 13)\n- **inbox** brief form" in text
    text, err = planner_read.read(env.cfg, "state", section="next", match="inbox")
    assert (text, err) == ("(state.md › Next, line 13)\n- **inbox** brief form", False)
    text, err = planner_read.read(env.cfg, "state", match="nowhere")
    assert err and text == "'nowhere' is nowhere in state.md"   # 172: no bullet, row or paragraph
    text, err = planner_read.read(env.cfg, "state", section="next", match="seen 14")
    assert err and text == "'seen 14' is nowhere in state.md › next"
    assert planner_read.read(env.cfg, "stats", match="x")[1]


def test_bullet_edits_drop_or_replace_a_bullet_untyped_and_a_miss_names_the_candidates():
    pairs, whole, said = planner_mcp.bullet_edits("state.md", STATE, [{"op": "delete", "match": "fold warning"}])
    assert not whole and pairs["state.md"] == [("- **fold warning**: repeats on every receipt\n  - seen 14 times\n"
                                                "  - session 20 filed it too\n", "")]
    assert said == "drop bullet '- **fold warning**: repeats on every receipt'"
    pairs, whole, _ = planner_mcp.bullet_edits("state.md", STATE, [
        {"op": "replace", "match": "inbox", "section": "Pending", "body": "- **inbox churn**: fixed by 163"},
        {"op": "delete", "match": "inbox", "section": "next"}])
    text = STATE
    for old, new in pairs["state.md"]:
        text = text.replace(old, new, 1)
    assert "- **inbox churn**: fixed by 163\n\n## Next\n\n" in text and "brief form" not in text
    with pytest.raises(planner_mcp.Refused, match=r"2 top-level bullets in state.md hold 'receipt'(.|\n)*line 8"):
        planner_mcp.bullet_edits("state.md", STATE.replace("reads a review", "receipt"),
                                 [{"op": "delete", "match": "receipt"}])
    with pytest.raises(planner_mcp.Refused, match="no top-level bullet in state.md › Next holds 'seen 14'"):
        planner_mcp.bullet_edits("state.md", STATE, [{"op": "delete", "match": "seen 14", "section": "next"}])


def test_edit_state_drops_a_bullet_from_the_state_file_in_one_call(env):
    (env.control / "state.md").write_text(STATE, encoding="utf-8", newline="\n")
    alive(env)
    server = planner_mcp.PlannerServer([env.control], receipt_seconds=0)
    server.call("edit_state", {"project": "test", "file": "state.md",
                               "bullets": [{"op": "delete", "match": "fold warning"}]})
    env.tick_until(lambda: env.events("request"))
    assert read_text(env.control / "state.md") == STATE.replace(
        "- **fold warning**: repeats on every receipt\n  - seen 14 times\n  - session 20 filed it too\n", "")
    with pytest.raises(planner_mcp.Refused, match="one of `edits`"):
        server.call("edit_state", {"project": "test", "file": "state.md", "content": "x",
                                   "bullets": [{"op": "delete", "match": "inbox"}]})


@pytest.mark.slow
def test_the_state_warning_comes_once_a_session_then_a_kilobyte_worse(env):
    env.d.log.append("checkpoint", label="start", by="planner", session="session.md", number=21)
    warned = []
    for n, kb in enumerate((16, 16, 16, 17)):
        d = env.control / "requests" / f"20261201-100{n}-state"
        d.mkdir(parents=True)
        (d / "request.md").write_text(f"---\ntargets: [state.md]\nmessage: \"state: {n}\"\n---\n", encoding="utf-8")
        (d / "state.md").write_text(state_text(pad_kb=kb) + f"- {n}\n", encoding="utf-8")
        env.d.tick()
        meta, _ = receipt(env, f"requests/20261201-100{n}-state")
        assert meta["outcome"] == "accepted"
        warned.append(bool(meta.get("warning")))
    assert warned == [True, False, False, True]
    env.d.log.append("checkpoint", label="start", by="planner", session="session.md", number=22)
    d = env.control / "requests" / "20261201-1100-state"
    d.mkdir(parents=True)
    (d / "request.md").write_text("---\ntargets: [state.md]\nmessage: \"state: next\"\n---\n", encoding="utf-8")
    (d / "state.md").write_text(state_text(pad_kb=17) + "- next\n", encoding="utf-8")
    env.d.tick()
    assert receipt(env, "requests/20261201-1100-state")[0].get("warning")     # a new session: again


def test_a_conductor_prompt_takes_the_projects_real_name(tmp_path, monkeypatch):
    monkeypatch.setattr(planner_read, "ROOT", tmp_path)
    server = planner_mcp.PlannerServer([])
    server.call("note", {"kind": "conductor_prompt", "project": "helium-hustle", "name": "churn", "body": "# x\n"})
    assert len(list((tmp_path / "prompts" / "inbox").glob("*-helium_hustle-churn.md"))) == 1
    with pytest.raises(planner_mcp.Refused, match="no letters or digits"):
        server.call("note", {"kind": "conductor_prompt", "project": "--", "name": "churn", "body": "# x\n"})


def test_a_report_with_no_sections_comes_whole_on_the_first_read(env):
    reports = env.cfg.path("reports")
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "code__197_x.md").write_text("status: done\nmodel: opus\n\n# 197_x\n\n**Findings**\n\n- one\n\n"
                                            "**Carry**\n\n- two\n", encoding="utf-8")
    text, err = planner_read.read(env.cfg, "report", "197")
    assert not err and text.startswith("status: done\n\n# 197_x\n\n**Findings**") and "- two" in text
    assert text.endswith("(no `## ` sections: the report whole, bar diff-review lists)")
    assert planner_read.read(env.cfg, "report", "197", match="two") == ("(code__197_x.md, line 12)\n- two", False)
