"""Prompt 166 (helium-hustle session 23): `edit_state` refuses a `content` write that would halve
state.md, paged.md or habits.md unless flagged `shrink`, and `read picks` gives each chosen
option's file beside its key."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_picker import REF, write_manifest  # noqa: E402
from test_planner_mcp import alive  # noqa: E402

from conductor import picks, planner_edit, planner_mcp, planner_read  # noqa: E402
from conductor.util import read_text  # noqa: E402

PAGED = "# Paged\n\n" + "".join(f"- entry {n}: something the planner keeps\n" for n in range(20))


def test_the_guard_refuses_a_sharp_shrink_unless_flagged():
    with pytest.raises(planner_edit.Refused, match=r"paged\.md: `content` would shrink it from 799 to 14 bytes"):
        planner_edit.shrink_guard("paged.md", PAGED, "(placeholder)\n", None)
    with pytest.raises(planner_edit.Refused, match="`shrink: true`"):
        planner_edit.shrink_guard("state.md", PAGED, "x\n", "yes")         # only a real true counts
    planner_edit.shrink_guard("paged.md", PAGED, "x\n", True)
    planner_edit.shrink_guard("paged.md", PAGED, PAGED[: len(PAGED) // 2 + 2], None)   # half or more: fine
    planner_edit.shrink_guard("paged.md", None, "x\n", None)                 # a new file
    planner_edit.shrink_guard("conductor.toml", PAGED, "x\n", None)          # not guarded


def test_edit_state_refuses_a_shrinking_content_write_and_takes_a_flagged_one(env):
    (env.control / "paged.md").write_text(PAGED, encoding="utf-8", newline="\n")
    alive(env)
    server = planner_mcp.PlannerServer([env.control], receipt_seconds=0)
    with pytest.raises(planner_mcp.Refused, match=r"from 799 to 14 bytes .*`sections` or `bullets`"):
        server.call("edit_state", {"project": "test", "file": "paged.md", "content": "(placeholder)"})
    assert not env.events("request") and read_text(env.control / "paged.md") == PAGED
    server.call("edit_state", {"project": "test", "file": "paged.md", "content": "# Paged\n", "shrink": True})
    env.tick_until(lambda: env.events("request"))
    assert read_text(env.control / "paged.md") == "# Paged\n"


def test_read_picks_names_each_chosen_file(env):
    write_manifest(env.repo)
    manifest = picks.load_manifest(env.cfg, REF)
    saved = picks.save_choices(env.control, manifest, {"rows": [{"id": "hero", "key": "1"},
                                                                {"id": "logo", "key": "2"}]})
    assert [(r["key"], r["file"]) for r in saved["rows"]] == [("1", "picks/b.png"), ("2", "art/d.png")]
    text, err = planner_read.read(env.cfg, "picks", "art_alts", section="json")
    data = json.loads(text)
    assert not err and data["repo"] == "code"
    assert [r["file"] for r in data["rows"]] == ["picks/b.png", "art/d.png"]
    assert list(data["rows"][0])[:3] == ["id", "key", "file"]               # beside its key


def test_an_older_save_gets_files_from_the_manifest_and_a_many_row_lists_its_own(env):
    data = {"name": "art_alts", "title": "t",
            "rows": [{"id": "hero", "label": "Hero", "kind": "many",
                      "options": [{"key": "current", "image": "a.png"}, {"key": "6", "image": "b.png"}]}]}
    write_manifest(env.repo, data)
    manifest = picks.load_manifest(env.cfg, REF)
    saved = picks.save_choices(env.control, manifest, {"rows": [{"id": "hero", "keys": ["6", "current"]}]})
    assert saved["rows"][0]["files"] == ["picks/a.png", "picks/b.png"]
    for r in saved["rows"]:
        r.pop("files")                                        # as saved before 166
    picks.choices_path(env.control, "art_alts").write_text(json.dumps(saved), encoding="utf-8")
    text, _ = planner_read.read(env.cfg, "picks", "art_alts", section="json")
    assert json.loads(text)["rows"][0]["files"] == ["picks/a.png", "picks/b.png"]
    (env.repo / "picks" / "m.json").unlink()                  # retired: shown as saved, no guess
    text, err = planner_read.read(env.cfg, "picks", "art_alts", section="json")
    assert not err and "files" not in json.loads(text)["rows"][0]
