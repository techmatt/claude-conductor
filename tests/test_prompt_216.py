"""Prompt 216: a repo's `search_skip` globs (generated copies) stay out of a folder search, which
says how many hits it left out and where; a path naming one searches it."""

import pytest

from conftest import git

from conductor import config, planner_read

FILES = {"content/events.json": '{"text": "Selene calls."}\n', "content/prose.md": "Selene calls.\n\nSelene again.\n",
         "content/prose_act1.md": "Selene calls.\n", "content/only.md": "nothing\n"}


@pytest.fixture
def search(env):
    env.configure('[repos.code]\npath = "../code"\nsearch_skip = ["content/prose*.md"]\n')
    for rel, body in FILES.items():
        (env.repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (env.repo / rel).write_text(body, encoding="utf-8")
    git(env.repo, "add", *FILES)
    git(env.repo, "commit", "-qm", "content")
    cfg = config.load(env.control)
    return lambda name, match: planner_read.read(cfg, "repo", name, section="search", match=match)


def test_a_folder_search_leaves_them_out_and_counts_them(search):
    text, err = search("code/content/", "selene")
    assert not err and text.startswith("1 lines in 1 files under code/content hold 'selene' (2 searched):")
    assert "Left out by `search_skip`: 3 lines in content/prose.md (2), content/prose_act1.md (1)" in text
    assert "prose.md:1" not in text
    text, err = search("code", "selene again")               # held only by a left-out file: said, not a bare miss
    assert err and "in no tracked text file" in text and "content/prose.md (1)" in text
    assert "Left out" not in search("code/content", "nothing")[0]


def test_naming_one_searches_it(search):
    text, err = search("code/content/prose.md", "selene")
    assert not err and "content/prose.md:3: Selene again." in text and "Left out" not in text


def test_the_setting_is_checked():
    assert config._repo_options("code", {}).search_skip == []
    with pytest.raises(config.ConfigError, match="search_skip"):
        config._repo_options("code", {"search_skip": ["../x"]})
