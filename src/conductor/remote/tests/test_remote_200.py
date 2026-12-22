"""Prompt 200 (helium-hustle 433): an executor sees the joined workers itself, and a missing one is
a notice, never a question held for Matt."""

import time

from conductor import preambles
from conductor.remote import client, settings

from .conftest import remote_section
from .test_remote_161 import _status
from .test_remote_hooks import no_broker  # noqa: F401 - the fixture


def test_farm_seeds_lists_the_joined_workers(project, no_broker, monkeypatch, capsys):
    p = project("on", remote_section())
    monkeypatch.setenv(settings.CONTROL_VAR, str(p.control))
    main = {"id": "main", "kind": "main", "fresh": True}
    laptop = {"id": "b1", "kind": "browser", "fresh": True, "label": "Work laptop", "cores": 8, "state": "idle"}
    _status(p, [main, laptop])
    assert client.main(["--workers"]) == 0
    assert capsys.readouterr().out == "1 remote worker(s) joined:\n- Work laptop: browser, 8 cores, idle\n"
    _status(p, [main, laptop | {"fresh": False}])                       # gone quiet
    assert client.main(["--workers"]) == 0
    assert capsys.readouterr().out == "no remote worker joined: farms run on the main box\n"
    _status(p, [main, laptop], at=time.time() - 60)                     # a stale file proves nothing
    assert client.main(["--workers"]) == 0
    assert "(no broker is serving)" in capsys.readouterr().out


def test_no_farm_text_tells_an_item_to_ask_for_a_worker():
    for name in ("remote", "remote_alone"):
        text = preambles.texts()[name]
        assert "farm-seeds --workers" in text and "design: true" not in text
