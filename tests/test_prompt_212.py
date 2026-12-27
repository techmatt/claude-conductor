"""Prompt 212: a tool naming a project the app doesn't list says where its config is."""

import pytest
from test_planner_mcp import served


def control(env, folder: str, text: str):
    d = env.control.parent / folder
    d.mkdir()
    (d / "conductor.toml").write_text(text, encoding="utf-8")
    return d


@pytest.mark.parametrize("folder", ["fractals-control", "elsewhere"])
def test_an_unlisted_project_is_refused_with_its_config_and_how_to_add_it(env, folder):
    d = control(env, folder, 'project = "fractals"\n[repos]\napp = "../code"\n')
    text, err = served(env, "start_session", {"project": "Fractals"})
    assert err and str(d / "conductor.toml") in text and "\n" not in text
    assert f"Add project… and pick {d}, then Start daemon" in text and text.endswith("known: test")
    assert served(env, "status", {"project": "Fractals"})[0] == text
    assert served(env, "read", {"project": "Fractals", "what": "state"}) == (text, True)
    assert [p.name for p in d.iterdir()] == ["conductor.toml"]          # read-only


def test_an_unlisted_project_whose_config_is_broken_says_why(env):
    d = control(env, "fractals-control", 'project = "fractals"\n')
    text, err = served(env, "start_session", {"project": "fractals"})
    assert err and str(d / "conductor.toml") in text and "does not load" in text and "[repos]" in text
    assert "Add project" not in text


def test_a_project_found_nowhere_is_refused_in_one_short_line(env):
    control(env, "broken-control", "project = [")
    text, err = served(env, "start_session", {"project": "nope"})
    assert err and text == "no project 'nope', nor a control folder for it; known: test"
