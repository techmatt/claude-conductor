"""Prompt 171: helium-hustle session 32's small costs: `read` `repo` `match` on a JSON file
returns its records, a `warnings:` value saying there are none is none, and a bullet match
prefers the bullet whose bold lead is the phrase."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from conftest import git  # noqa: E402
from test_signals import send  # noqa: E402

from conductor import daemon, inbox, planner_mcp, planner_read, warns  # noqa: E402
from conductor.util import read_text  # noqa: E402

RESOURCES = {"schema": 2, "resources": [
    {"id": "iron", "name": "Iron", "tier": 1, "note": "smelts with titanium flux"},
    {"id": "titanium", "name": "Titanium", "tier": 3, "note": "late"},
    {"id": "helium", "name": "Helium-3", "tier": 2, "note": "the point"},
]}


@pytest.fixture
def repo_json(env):
    (env.repo / "content").mkdir()
    (env.repo / "content" / "resources.json").write_text(json.dumps(RESOURCES, indent=2), encoding="utf-8")
    events = {f"ev{i}": {"title": f"storm {i}", "weight": i} for i in range(9)}
    (env.repo / "content" / "events.json").write_text(json.dumps(events), encoding="utf-8")
    git(env.repo, "add", "-A")
    git(env.repo, "commit", "-qm", "content")
    return lambda name, **kw: planner_read.read(env.cfg, "repo", name, **kw)


def test_match_on_a_json_file_returns_the_records_holding_it_the_exact_id_first(repo_json):
    text, err = repo_json("code/content/resources.json", match="titanium")
    assert not err
    lines = text.splitlines()
    assert lines[0] == "code/content/resources.json → resources: 2 of 3 records hold 'titanium'"
    assert json.loads(lines[1])["id"] == "titanium" and json.loads(lines[2])["id"] == "iron"
    assert len(lines) == 3
    text, err = repo_json("code/content/resources.json", match="TITANIUM", fields="id, tier")
    assert (text, err) == ("code/content/resources.json → resources: 2 of 3 records hold 'TITANIUM'\n"
                           "id | tier\ntitanium | 3\niron | 1", False)


def test_too_many_json_hits_show_the_first_and_the_count_and_a_miss_names_some_ids(repo_json):
    text, err = repo_json("code/content/events.json", match="storm")
    assert not err
    lines = text.splitlines()
    assert lines[0] == ("code/content/events.json: 9 of 9 records hold 'storm' "
                        f"(the first {planner_read.MATCH_RECORDS} shown: give a longer phrase)")
    assert lines[1] == 'ev0: {"title": "storm 0", "weight": 0}'
    assert len(lines) == 1 + planner_read.MATCH_RECORDS
    text, err = repo_json("code/content/events.json", match="ev7")         # a keyed record by its key
    assert not err and text.splitlines()[1].startswith("ev7: ")
    text, err = repo_json("code/content/resources.json", match="cobalt")
    assert err and text == ("no record of 3 in code/content/resources.json → resources holds 'cobalt'; "
                            "ids include: iron, titanium, helium")
    text, err = repo_json("code/content/events.json", match="hail", fields="title")
    assert err and "no record of 9" in text and "ev0, ev1" in text


@pytest.mark.parametrize("said", ["none", "None.", "no warnings", "No warnings.", "no", "-", "", "  ", "as on main"])
def test_a_warnings_value_saying_none_is_no_warning(said):
    assert warns.says_none(said) and inbox.warnings_text({"warnings": said}) is None
    assert daemon._with_header_warning({"warnings": said}) == said
    assert ";" not in daemon._with_header_warning({"warnings": said, "missing": ["carry"]})


@pytest.mark.slow
def test_no_warnings_shows_no_warning_and_no_repeat(env):
    assert not warns.says_none("no warnings in perf") and inbox.warnings_text({"warnings": "nope"}) == "nope"
    env.queue("001_a", "FAKE warnings no warnings\nFAKE report done")
    env.queue("002_b", "FAKE warnings No warnings.\nFAKE report done")
    env.tick_until(lambda: env.finished("code/002_b"))
    send(env, "by: planner\nsession: start", "planner.signal")
    text = read_text(env.control / "session.md")
    assert "## Warnings" not in text and "no warnings" not in text.lower().replace("`warnings:` kinds", "")
    assert "other" not in text
    assert "no warnings" not in read_text(env.control / "inbox.md").lower()


STATE = ("# State\n\n## Habits\n\n- **Doc reading and editing habit.** read one section, edit by bullet\n"
         "- **Receipts**: check them, with the doc reading and editing habit in mind\n"
         "- **Doc reading and editing habit for repos** later\n")


def test_a_bullets_own_bold_lead_wins_over_a_mention():
    pairs, _, said = planner_mcp.bullet_edits("state.md", STATE, [
        {"op": "delete", "match": "Doc reading and editing habit"}])
    assert said.startswith("drop bullet '- **Doc reading and editing habit.** read one")
    assert pairs["state.md"] == [("- **Doc reading and editing habit.** read one section, edit by bullet\n", "")]
    text, err = planner_read.bullet_read(STATE, "doc reading and editing habit", "state.md")
    assert not err and text.endswith("- **Doc reading and editing habit.** read one section, edit by bullet")
    # no lead equals it, one starts with it: that one
    two = STATE.replace("**Doc reading and editing habit.**", "Doc reading and editing habit:")
    text, err = planner_read.bullet_read(two, "doc reading and editing", "state.md")
    assert not err and text.endswith("habit for repos** later")
    # two leads start with it, none equals it: refused as before
    with pytest.raises(planner_mcp.Refused, match="3 top-level bullets"):
        planner_mcp.bullet_edits("state.md", STATE, [{"op": "delete", "match": "Doc reading and editing"}])
