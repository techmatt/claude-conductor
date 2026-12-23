"""177: review fixes — a worktree refusal is not called a rebase conflict, daemon restarts
are routine in the digest (a start after a crash is not), and the control-folder git
refusal names the form that works."""

import re

import pytest

from conductor import config, inbox, rules
from conductor.events import Event


def ev(kind: str, detail: dict, item: str | None = "code/005_c") -> Event:
    return Event(1, "2026-12-09T17:25:00-08:00", kind, item, "code" if item else None, [], detail)


def test_a_conflict_with_no_files_names_the_worktrees_refusal():
    line = inbox.describe(ev("conflict", {"files": [], "branch": "conductor/005_c", "land": True,
                                          "error": "the worktree is not on conductor/005_c (HEAD detached)"}))
    assert "could not rebase: the worktree is not on conductor/005_c" in line and "conflicted" not in line
    line = inbox.describe(ev("conflict", {"files": ["a.md"], "branch": "conductor/005_c", "error": "x"}))
    assert "rebase conflicted in a.md" in line


def test_daemon_restarts_and_starts_are_routine():
    assert inbox.routine(ev("daemon_restart", {"reason": "code changed"}, None))
    assert inbox.routine(ev("daemon_start", {"pid": 1}, None))
    assert inbox.routine(ev("daemon_start", {"pid": 1, "previous_end": "died"}, None))   # 201: `daemon_died` says it


def toml(tmp_path, defaults: str) -> str:
    (tmp_path / "code").mkdir(exist_ok=True)
    return f'project = "p"\n\n[repos]\ncode = "{(tmp_path / "code").as_posix()}"\n\n[defaults]\n{defaults}\n'


@pytest.mark.parametrize("line, said", [
    ('max_hours = "2h"', "defaults.max_hours must be a number"),
    ('toasts = "false"', "defaults.toasts must be true or false"),
    ("auto_retro = false", "unknown keys ['auto_retro']"),
    ('api_retry_minutes = ["x"]', "defaults.api_retry_minutes must be a list of numbers"),
])
def test_a_bad_defaults_value_is_a_config_error_naming_it(tmp_path, line, said):
    with pytest.raises(config.ConfigError, match=re.escape(said)):
        config.parse(tmp_path, toml(tmp_path, line))


def test_numbers_and_known_defaults_still_load(tmp_path):
    cfg = config.parse(tmp_path, toml(tmp_path, "max_hours = 1\nauto_retros = false\n"
                                                "api_retry_minutes = []\nwatch_check_minutes = 2.5"))
    assert (cfg.max_hours, cfg.auto_retros, cfg.api_retry_minutes, cfg.watch_check_minutes) == (1.0, False, [], 2.5)


def test_the_control_folder_git_refusal_says_reading_is_fine(tmp_path):
    control = tmp_path / "x-control"
    control.mkdir()
    cmd = f"git log -3 && ls {control.as_posix()}/picks/"
    said = rules.check({"tool_name": "Bash", "tool_input": {"command": cmd}}, control=control)
    assert said and "Reading it is fine as its own call, with no git in it" in said
