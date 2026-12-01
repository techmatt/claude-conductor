"""Prompt 160: an executor never changes the control folder (preamble text, hook refusals),
and a tamper red names the files and what changed them."""

import pytest

from conductor import rules, talk
from conductor.util import read_text

from test_preamble import render
from test_prompt_122 import bash, denied
from test_prompt_123 import LONG, SHORT


def flat(text: str) -> str:
    return " ".join(text.split())


def test_every_preamble_carries_the_control_folder_rule(env):
    full, light = flat(render(env, LONG)), flat(render(env, SHORT))
    assert ("Nor run anything that writes it: conductor commands or requests, a daemon or broker start or "
            "restart, a token pin, git there.") in full
    assert "%TEMP%, `&` jobs, conductor commands." in light           # the hook refuses them
    watch = flat(render(env, "Look around.", template="watch"))
    assert "run nothing that writes it (conductor commands, git there)" in watch


@pytest.mark.parametrize("command", [
    "uv run conductor run C:/Code/x-control",
    "cd ../claude-conductor && uv run python tools/restart_all.py",
    "python -m conductor.remote.broker C:/Code/x-control --stay",
    "uv run conductor app C:/Code/x-control",
    "conductor tell code/001 hi",
])
def test_conductors_writing_commands_are_refused(command):
    assert "conductor's own commands" in denied(bash(command))


@pytest.mark.parametrize("command", ["uv run conductor status C:/Code/x-control", "farm-seeds 0 100 out/a/x.txt",
                                     "git log -1", "uv run conductor events --tail 5"])
def test_reads_and_farming_go_through(command):
    assert denied(bash(command)) is None


def test_git_naming_the_control_folder_is_refused(tmp_path):
    control = tmp_path / "ctl"
    control.mkdir()
    for cmd in (f"git -C {control.as_posix()} add -A", f"cd {control.as_posix()} && git status"):
        assert "no git in the control folder" in rules.check(bash(cmd), control)
    assert rules.check(bash("git status"), control) is None
    assert rules.check(bash(f"cat {control.as_posix()}/state.md"), control) is None


def test_a_tamper_names_the_command_that_named_the_folder(env):
    control = env.control
    talk.note_touch(control, "code/001_x", bash(f"uv run conductor run {control.as_posix()}"))
    talk.note_touch(control, "code/001_x", bash(f"cat {control.as_posix()}/state.md"))
    got = talk.commands_since(control, "code/001_x", "2000-01-01T00:00:00+00:00", ["index changed"])
    assert got == [f"uv run conductor run {control.as_posix()}"]          # a pathless change: the folder itself
    assert talk.commands_since(control, "code/001_x", "2000-01-01T00:00:00+00:00", ["state.md: modified"]) == [
        f"cat {control.as_posix()}/state.md"]


def test_a_tamper_red_names_files_and_the_call(env):
    state = env.control / "state.md"
    env.queue("001_tamper", f"FAKE write {state.as_posix()} hacked\nFAKE report done")
    env.tick_until(lambda: env.finished("code/001_tamper"))
    [tamper] = env.events("tamper")
    assert tamper.detail["by"] == ["Write state.md"]
    [red] = [e for e in env.events("red") if e.item == "code/001_tamper"]
    assert "tamper: changed the control folder (reverted): state.md; by Write state.md" in red.detail["reasons"]
    assert "; by Write state.md" in read_text(env.control / "inbox.md")
