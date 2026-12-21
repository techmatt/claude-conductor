"""Prompt 198: `read` `repo` searches a folder for a phrase (every line as `path:line`), and a
`match` held by a few bullets or paragraphs returns them whole instead of refusing."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from conftest import git  # noqa: E402

from conductor import planner_match, planner_read, planner_search  # noqa: E402

RULES = {
    "docs/rules/timeline.md": "# Timeline\n\nA Super Timeline keeps\nprojects.\n\n- `super_carry`: the super   timeline's carry\n",
    "docs/rules/projects.md": "# Projects\n\nUnless a super timeline follows.\n",
    "docs/rules/other.md": "# Other\n\nNothing here.\n",
    "docs/notes.md": "a super timeline outside the folder\n",
    "docs/rules/pic.png": "super timeline in a picture's bytes\n",
}


@pytest.fixture
def repo(env):
    for rel, body in RULES.items():
        (env.repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (env.repo / rel).write_text(body, encoding="utf-8")
    (env.repo / "docs" / "rules" / "untracked.md").write_text("super timeline, untracked\n", encoding="utf-8")
    git(env.repo, "add", *RULES)
    git(env.repo, "commit", "-qm", "rules")
    return lambda name, **kw: planner_read.read(env.cfg, "repo", name, **kw)


def test_a_search_lists_every_line_under_a_folder_case_and_spacing_free(repo):
    text, err = repo("code/docs/rules", match="super timeline", section="search")
    assert not err, text
    assert text.startswith("3 lines in 2 files under code/docs/rules hold 'super timeline' (3 searched):")
    assert "docs/rules/projects.md:3: Unless a super timeline follows." in text
    assert "docs/rules/timeline.md:3: A Super Timeline keeps" in text
    assert "docs/rules/timeline.md:6: - `super_carry`: the super timeline's carry" in text
    assert "notes.md" not in text and "pic.png" not in text and "untracked" not in text
    # one file, and the whole repo
    assert repo("code/docs/rules/projects.md", match="super timeline", section="search")[0].startswith("1 lines in 1 files")
    assert repo("code", match="super timeline", section="search")[0].startswith("4 lines in 3 files under code ")


def test_a_search_misses_says_so_and_needs_a_phrase(repo):
    assert repo("code/docs/rules", match="dyson", section="search") == (
        "'dyson' is in no tracked text file under code/docs/rules (3 searched)", True)
    assert repo("code/docs/rules", section="Search")[1]
    assert repo("code/nowhere", match="x", section="search") == ("no tracked file or folder code/nowhere", True)


def test_a_search_past_its_cap_shows_the_count_and_the_files(tmp_path):
    for n in range(3):
        (tmp_path / f"f{n}.md").write_text("hit\n" * 20, encoding="utf-8")
    text, err = planner_search.search(tmp_path, "r", ["f0.md", "f1.md", "f2.md"], "HIT")
    lines = text.splitlines()
    assert not err and lines[0] == "60 lines in 3 files under r hold 'HIT' (3 searched):"
    assert lines[planner_search.HITS] == "f1.md:20: hit"
    assert lines[planner_search.HITS + 1].startswith("… 20 more, in: f2.md (narrow")


def test_a_long_line_is_cut_around_its_hit():
    line = "x" * 300 + " needle " + "y" * 300
    got = planner_search._trim(line, 301, 6)
    assert "needle" in got and got.startswith("…") and got.endswith("…")
    assert len(got) <= planner_search.LINE_CHARS + 2


PROSE = ("# P\n\n## A\n\nThe launch_bonus is 3.\n\n## B\n\nAgain launch_bonus here.\n\n"
         "- one bonus\n- two bonus\n- three bonus\n- four bonus\n")


def test_a_match_held_by_a_few_returns_each_whole_and_by_many_still_refuses():
    text, err = planner_match.bullet_read(PROSE, "launch_bonus", "p.md")
    assert not err and text == ("2 paragraphs in p.md hold 'launch_bonus', each whole:\n\n"
                                "(p.md › A, line 5)\nThe launch_bonus is 3.\n\n"
                                "(p.md, line 7)\n## B\n\nAgain launch_bonus here.")
    three = PROSE.replace("- four bonus\n", "")
    text, err = planner_match.bullet_read(three, "bonus", "p.md")
    assert not err and text.startswith("3 top-level bullets in p.md hold 'bonus', each whole:")
    assert "(p.md › B, line 13)\n- three bonus" in text
    text, err = planner_match.bullet_read(PROSE, "bonus", "p.md")
    assert err and text.startswith("4 top-level bullets in p.md hold 'bonus': give a longer piece")
