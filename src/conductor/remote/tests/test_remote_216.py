"""Prompt 216 (helium-hustle 537): a farm running with no remote worker joined is said once, by
toast, and stands in the inbox and `status` until one joins; a worker leaving mid-item counts."""

import json
import time

import pytest

from conductor import notify, planner_read, remote
from conductor.items import Item
from conductor.remote import alone, settings
from conductor.remote.board import Board

from .conftest import remote_section
from .test_remote_161 import _status
from .test_remote_hooks import no_broker  # noqa: F401 - the fixture

MAIN = {"id": "main", "kind": "main", "fresh": True}
LAPTOP = {"id": "b1", "kind": "browser", "fresh": True, "label": "Work laptop"}


def _status_farming(p, workers, *items):
    _status(p, workers)
    path = settings.load(p.control).state / "status.json"
    path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {"farming": list(items)}), encoding="utf-8")


def _board(p, *workers):
    (settings.load(p.control).state / "board.json").write_text(json.dumps({"workers": workers, "past": {}}), encoding="utf-8")


def test_an_item_naming_the_farm_is_told_at_launch_any_other_once_its_farm_runs(project, no_broker):
    p = project("on", remote_section(default="true"))
    _status_farming(p, [MAIN])
    news = remote.alone_news(p.control, {"code/001_named": True, "code/002_default": False})
    assert list(news) == ["code/001_named"] and "launched to farm with no remote worker joined" in news["code/001_named"]
    _status_farming(p, [MAIN], "code/002_default")
    assert "is farming with no remote worker joined" in remote.alone_news(p.control, {"code/002_default": False})["code/002_default"]
    _status_farming(p, [MAIN, LAPTOP], "code/002_default")
    assert remote.alone_news(p.control, {"code/001_named": True, "code/002_default": False}) == {"code/001_named": ""}
    assert remote.alone_news(project("plain").control, {"x": True}) == {}                       # no [remote]


def test_a_blip_or_a_broker_just_started_is_not_a_missing_worker(project, no_broker):
    p, now = project("on", remote_section()), time.time()
    _status(p, [MAIN, LAPTOP | {"fresh": False, "last_seen": now - 20}])
    assert remote.alone_news(p.control, {"x": True}) == {}
    _status(p, [MAIN, LAPTOP | {"fresh": False, "last_seen": now - 2 * alone.GRACE_SECONDS}])
    assert remote.alone_news(p.control, {"x": True})
    (settings.load(p.control).state / "broker.json").write_text("{}", encoding="utf-8")
    assert remote.alone_news(p.control, {"x": True}) == {}


def test_the_machine_usually_there_is_named(project, no_broker):
    p, now = project("on", remote_section()), time.time()
    _status(p, [MAIN])
    gone = {"kind": "browser", "label": "Work laptop", "shards": 40, "last_seen": now - 7200}
    _board(p, gone, {"kind": "browser", "label": "Never worked", "shards": 0, "last_seen": now},
           {"kind": "browser", "label": "A tab here", "shards": 9, "box": 6, "last_seen": now})
    assert "open the worker page on Work laptop, last here " in remote.alone_news(p.control, {"x": True})["x"]
    _board(p, gone | {"last_seen": now - 30 * 86400})
    assert "on another machine" in remote.alone_news(p.control, {"x": True})["x"]


def test_the_broker_keeps_a_forgotten_workers_name_and_lists_who_farms(tmp_path):
    t = [1000.0]
    b = Board(tmp_path, clock=lambda: t[0])
    b.hello("b1", "browser", 4, "Work laptop")
    t[0] += 7200
    b.hello("b2", "browser", 4, "Other")
    assert b.past["b1"]["label"] == "Work laptop"
    b.add_job("k1", "f", [], [(0, 1)], None, "code/001_a")
    b.add_job("k1", "f", [], [(0, 1)], None, "code/002_b", native_only=True)      # asked for no worker
    assert b.panel()["farming"] == ["code/001_a"]


def test_the_queue_receipt_warns_only_an_item_naming_the_farm(project, no_broker, tmp_path):
    p = project("on", remote_section(default="true"))
    _status(p, [MAIN])
    named = Item("code", "001_a", tmp_path / "a.md", num=1, body="Read them with farm-seeds.")
    plain = Item("code", "002_b", tmp_path / "b.md", num=2, body="Draft the text.")
    assert remote.queued_alone(p.control, named).startswith("no remote worker is joined now")
    assert remote.queued_alone(p.control, plain) is None
    _status(p, [MAIN, LAPTOP])
    assert remote.queued_alone(p.control, named) is None


@pytest.mark.slow
def test_a_worker_leaving_mid_item_toasts_once_and_the_line_clears_when_it_joins(project, no_broker):
    p = project("on", remote_section(default="true"))
    _status(p, [MAIN, LAPTOP])
    p.queue("001_job", "Use farm-seeds.\nFAKE sleep 60")
    p.tick_until(lambda: p.d.log.last("start", item="code/001_job"))
    p.d.tick()
    told = lambda: [e for e in p.d.log.query(kinds=["notify"]) if e.detail.get("farm_alone")]      # noqa: E731
    texts = lambda: (p.d.write_inbox(force=True), (p.control / "inbox.md").read_text(encoding="utf-8"),   # noqa: E731
                     planner_read.project_status(p.d.cfg))[1:]
    assert not told() and all("no remote worker" not in t for t in texts())
    assert "warning" not in p.d.log.last("enqueue", item="code/001_job").detail
    _status(p, [MAIN])
    p.d.tick()
    assert not told()                                       # gone, but the item isn't farming
    _status_farming(p, [MAIN], "code/001_job")
    p.d.tick()
    p.d.tick()
    [ev] = told()
    assert ev.item == "code/001_job"
    assert notify.note(ev.kind, ev.item, ev.repo, ev.detail).line == "from the conductor"
    for text in texts():
        assert text.count("code/001_job is farming with no remote worker joined") == 1
    assert "no remote worker joined" in planner_read.brief_inbox(texts()[0]) and "toast:" not in texts()[0]
    _status(p, [MAIN, LAPTOP])
    assert all("no remote worker" not in t for t in texts())
    _status_farming(p, [MAIN], "code/001_job")              # gone again: the line, no second toast
    p.d.tick()
    assert len(told()) == 1 and "no remote worker joined" in texts()[0]
