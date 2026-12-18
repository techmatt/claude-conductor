"""Prompt 157: fractals session 12's closeout: a reorder's renames are its own write, a JSON
repo file read by fields, a `partial` for time that stops well before its cap is asked about,
and the ultracode diff review of a rename is a grep."""

import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from conftest import git  # noqa: E402
from test_planner_mcp import alive  # noqa: E402
from test_signals import held, send  # noqa: E402

from conductor import daemon_merge, inbox, planner_mcp, planner_read, state  # noqa: E402
from conductor.util import now, stamp  # noqa: E402
from conductor.preambles import texts


def test_a_reorder_shows_as_one_write_and_its_renames_as_none_over_the_bridge(env):
    held(env)
    env.queue("002_a", "FAKE report done")
    env.queue("003_b", "FAKE report done")
    env.d.tick()
    env.d.log.append("checkpoint", label="start", by="planner", session="session.md", number=12)
    send(env, "by: planner\nreorder: code 003 002")
    env.d.tick()
    renamed = [e for e in env.events("enqueue") if e.detail.get("reordered_from")]
    assert {e.item for e in renamed} == {"code/002_b", "code/003_a"}
    [r] = env.events("reorder")
    assert all(e.detail["reorder"] == r.id for e in renamed)
    head, lines = planner_read.session_writes(env.d.log)
    assert head.endswith(": 1, 1 over the bridge (below)") and len(lines) == 1
    assert lines[0].endswith("reorder code: 2 renamed (bridge)")
    text = planner_read.project_status(env.cfg)
    assert "queued code/002_b" not in text and "reorder code: 2 renamed" in text
    # no stray receipt at the new names: the reorder's signal receipt covers them
    assert not (env.control / "receipts" / "queue" / "code" / "002_b.md").exists()
    assert "renamed from 003_b by a reorder" in inbox.describe(next(e for e in renamed if e.item == "code/002_b"))


@pytest.mark.slow
def test_an_mcp_reorder_carries_its_route_to_the_renames(env):
    held(env)
    env.queue("002_a", "FAKE report done")
    env.queue("003_b", "FAKE report done")
    env.d.tick()
    env.d.log.append("checkpoint", label="start", by="planner", session="session.md", number=12)
    alive(env)
    planner_mcp.PlannerServer([env.control], receipt_seconds=0).call(
        "signal", {"project": "test", "session": 12, "lines": ["reorder: code 003 002"]})
    env.tick_until(lambda: env.events("reorder"))
    env.d.tick()
    renamed = [e for e in env.events("enqueue") if e.detail.get("reordered_from")]
    assert len(renamed) == 2 and all(e.detail.get("via") == "mcp" for e in renamed)
    head, lines = planner_read.session_writes(env.d.log)
    assert head.endswith(": 1") and lines[0].endswith("(mcp)")


def test_fields_read_a_json_files_records_in_one_part(env):
    modes = [{"style": f"s{i}", "score": i % 5, "status": "publish", "level": "great", "rank": i,
              "show": [{"keep": f"k{i}", "caption": "x" * 400}]} for i in range(65)]
    (env.repo / "data").mkdir()
    (env.repo / "data" / "catalog.json").write_text(json.dumps({"schema": 1, "modes": modes}, indent=2),
                                                    encoding="utf-8")
    (env.repo / "data" / "keyed.json").write_text(json.dumps({"a": {"n": 1}, "b": {}}), encoding="utf-8")
    git(env.repo, "add", "-A")
    git(env.repo, "commit", "-qm", "catalog")

    def read(name, **kw):
        return planner_read.read(env.cfg, "repo", name, **kw)
    whole, _ = read("code/data/catalog.json")
    assert "[part 1 of " in whole                        # whole, it pages
    text, err = read("code/data/catalog.json", fields="style, score, status, level, rank")
    assert not err and "[part" not in text
    lines = text.splitlines()
    assert lines[0] == "code/data/catalog.json → modes: 65 records, fields style, score, status, level, rank"
    assert lines[1] == "style | score | status | level | rank" and lines[2] == "s0 | 0 | publish | great | 0"
    assert len(lines) == 67
    text, err = read("code/data/catalog.json", fields="style, show.0.keep, nope", records="modes")
    assert not err and "s3 | k3 | -" in text
    text, err = read("code/data/keyed.json", fields="n", records="")
    assert not err and "key | n" in text and "a | 1" in text      # 171: an object of records, keyed
    text, err = planner_read.json_fields('{"a": {"n": 1}, "b": 2}', "k", "n")
    assert err and "name the records" in text
    text, _ = planner_read.json_fields('{"a": {"n": 1}, "b": {}}', "k", "n", ".")
    assert "key | n" in text and "a | 1" in text and "b | -" in text
    text, err = read("code/data/catalog.json", fields="style", records="nope")
    assert err and text == "no 'nope' in code/data/catalog.json"
    text, err = read("code/README.md", fields="style")
    assert err and "is not JSON" in text


def test_fields_go_through_the_mcp_read(env):
    (env.repo / "c.json").write_text('[{"a": 1, "b": "x"}]', encoding="utf-8")
    git(env.repo, "add", "-A")
    git(env.repo, "commit", "-qm", "c")
    alive(env)
    text = planner_mcp.PlannerServer([env.control]).call(
        "read", {"project": "test", "what": "repo", "name": "code/c.json", "fields": "b, a"})
    assert text.endswith("b | a\nx | 1")


@pytest.mark.parametrize("partial, minutes, expect", [
    ("sample stopped: out of time", 42, 42), ("ran out of time on the sweep", 31, 31),
    ("out of time", 10, None), ("matt: which palette?", 120, None)])
def test_early_partial(partial, minutes, expect):
    t = now()
    rec = {"deadline": stamp(t + timedelta(minutes=minutes, seconds=5)), "exited": stamp(t)}
    assert daemon_merge.early_partial(rec, {"status": "partial", "partial": partial}) == expect
    assert daemon_merge.early_partial(rec, {"status": "done", "partial": partial}) is None


def test_a_partial_for_time_that_finishes_early_gets_the_inbox_note(env):
    env.queue("001_sample", "FAKE report partial\nFAKE partial sample cut short: out of time")
    env.tick_until(lambda: env.finished("code/001_sample"))
    fin = env.finished("code/001_sample")
    assert fin.detail["status"] == "partial" and fin.detail["early_partial"] >= 30
    text = inbox.render(env.cfg, env.d.log, state.scan(env.cfg, env.d.log))
    assert f"it stopped for time with {fin.detail['early_partial']} min left before its cap" in text


def test_the_ultracode_review_of_a_rename_is_a_grep():
    assert "renames or changes a term is reviewed by a grep for the old term" in " ".join(
        texts()["review_ultra"].split())
