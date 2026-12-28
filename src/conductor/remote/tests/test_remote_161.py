"""Prompt 161 (helium-hustle 187): Matt hears when a farm item launches with no worker joined,
and a cold bundle with a browser joined holds the main box briefly."""

import json
import os
import threading
import time

import pytest

from conductor import remote
from conductor.remote import alone, coldbundle, settings

from .conftest import remote_section
from .test_remote_hooks import no_broker  # noqa: F401 - the fixture


def _status(p, workers, at=None):
    r = settings.load(p.control)
    r.state.mkdir(parents=True, exist_ok=True)
    (r.state / "status.json").write_text(json.dumps({"at": at or time.time(), "url": "http://box:8770/w/t",
                                                     "workers": workers}), encoding="utf-8")
    if (info := r.state / "broker.json").is_file():          # a broker long up: past `alone.GRACE_SECONDS`
        os.utime(info, (time.time() - 3600,) * 2)


def test_a_launch_with_only_the_main_box_says_so_and_one_with_a_worker_does_not(project, no_broker):
    p = project("on", remote_section())
    news = lambda control=p.control: remote.alone_news(control, {"code/185_farm": True}).get("code/185_farm")   # noqa: E731
    main = {"id": "main", "kind": "main", "fresh": True}
    _status(p, [main])
    line = news()
    assert line.startswith("code/185_farm launched to farm with no remote worker joined") and "Copy worker link" in line and "http" not in line
    _status(p, [main, {"id": "b1", "kind": "browser", "fresh": False}])          # gone quiet: alone
    assert news()
    _status(p, [main, {"id": "b1", "kind": "browser", "fresh": True}])
    assert not news()
    _status(p, [main, {"id": "b1", "kind": "browser", "fresh": True}], at=time.time() - 60)   # no broker now
    assert "open the worker page" in news()


@pytest.mark.slow
def test_the_daemon_tells_matt_once_with_a_toast(project, no_broker, monkeypatch):
    monkeypatch.setattr(alone, "GRACE_SECONDS", 0)
    p = project("on", remote_section())
    p.queue("001_job", "FAKE note hi", remote="true")
    p.tick_until(lambda: p.d.log.last("finish", item="code/001_job"))
    [ev] = p.d.log.query(kinds=["notify"])
    assert ev.item == "code/001_job" and ev.detail["by"] == "conductor" and "main box alone" in ev.detail["text"]
    from conductor import notify
    assert notify.note(ev.kind, ev.item, ev.repo, ev.detail).line == "from the conductor"
    p.d.write_inbox(force=True)                              # its line stood while it ran (test_remote_216)
    assert "no remote worker joined" not in (p.control / "inbox.md").read_text(encoding="utf-8")


class FakeBroker:
    def __init__(self, browsers):
        self.browsers = browsers

    def call(self, op, body=None, **_):
        return {"browsers": self.browsers}


def test_a_cold_bundle_holds_the_main_box_until_it_settles_only_with_a_browser_joined(capsys):
    settled, NO = threading.Event(), threading.Event()
    assert coldbundle.hold(FakeBroker(0), "abc1234", settled, [(0, 10)], NO, wait=5) == 0.0
    threading.Timer(0.5, settled.set).start()
    took = coldbundle.hold(FakeBroker(1), "abc1234", settled, [(0, 10)], NO, wait=5)
    assert 0.4 < took < 3
    err = capsys.readouterr().err
    assert "the wasm bundle for abc1234 is building: the main box waits for it (at most 5 s)" in err
    assert "the bundle is settled after" in err
    t0 = time.time()
    assert coldbundle.hold(FakeBroker(1), "k", threading.Event(), [(0, 10)], NO, wait=0.5) < 2
    assert time.time() - t0 < 2 and "still building" in capsys.readouterr().err
