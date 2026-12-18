"""Prompt 184: a farm item hears it has no worker (helium-hustle 378); an item whose prompt names
farm-seeds gets the farm, and any other finds a `farm-seeds` saying why it can't (381, exit 127)."""

import os
from pathlib import Path

from conductor import preambles, remote
from conductor.items import Item

from .conftest import remote_section
from .test_remote_hooks import no_broker  # noqa: F401 - the fixture


def test_a_farm_named_in_the_prompt_gets_the_farm(project, no_broker, tmp_path):
    p = project("on", remote_section())
    md = tmp_path / "a.md"
    plain = Item("code", "001_a", md, num=1, body="Read 2000 seeds.")
    named = Item("code", "001_a", md, num=1, body="Read 2000 seeds with farm-seeds.", readonly=True)
    off = Item("code", "001_a", md, num=1, body="Read them with farm-seeds.", remote=False)
    assert not remote.wants(p.control, plain) and remote.wants(p.control, named)
    assert not remote.wants(p.control, off)
    # Any other item finds a farm-seeds that says why it can't farm, not `command not found`.
    [(key, path)] = remote.item_no_farm(p.control).items()
    first = Path(path.split(os.pathsep)[0])
    assert key.upper() == "PATH" and "no `remote: true`" in (first / "farm-seeds").read_text(encoding="utf-8")
    assert "exit /b 2" in (first / "farm-seeds.cmd").read_text(encoding="utf-8")
    assert remote.item_no_farm(project("plain").control) == {}                 # no [remote]


def test_the_no_worker_line_reaches_the_item(project, no_broker, tmp_path):
    p = project("on", remote_section())
    prompt = tmp_path / "p.md"
    prompt.write_text("# prompt\n", encoding="utf-8")
    line = remote.launch_alone(p.control, "code/378_farm", prompt)
    assert line and "no remote worker joined" in line
    text = prompt.read_text(encoding="utf-8")
    assert "No remote worker had joined at launch" in text and "open the worker page" in text
    assert "pin each sha once" in " ".join(preambles.texts()["remote"].split())
