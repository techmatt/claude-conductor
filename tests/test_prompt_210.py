"""Prompt 210: `read` `data` / `repo` returns only the JSON value `records` names, a part past
the last is one line, and fields nobody has cost a line, not a table."""

import json

import pytest

from conftest import git

from conductor import config, planner_read
from conductor.util import read_text

SAVE = {"name": "J", "stars": 12, "unfinished": {"room": "r3", "answers": [1, 2], "note": ""},
        "levels": {f"L{i}": {"tries": i, "best": {"ms": i * 10}} for i in range(3)},
        "log": [{"q": f"{i}+1", "a": i + 1, "pad": "x" * 100} for i in range(200)]}


@pytest.fixture(params=["data", "repo"])
def read(request, env, tmp_path):
    text = json.dumps(SAVE)                              # one line, as the game writes it
    drive = tmp_path / "drive"
    drive.mkdir()
    (drive / "progress.json").write_text(text, encoding="utf-8")
    (env.repo / "progress.json").write_text(text, encoding="utf-8")
    git(env.repo, "add", "-A")
    git(env.repo, "commit", "-qm", "save")
    cfg = config.parse(env.control, read_text(env.control / "conductor.toml")
                       + f'\n[data]\nsave = "{drive.as_posix()}"\n')
    name = "save/progress.json" if request.param == "data" else "code/progress.json"
    return lambda **kw: planner_read.read(cfg, request.param, name, **kw)


def test_records_alone_is_that_value_alone(read):
    assert read(records="unfinished") == ('room: r3\nanswers: [1, 2]\nnote: ""', False)
    assert read(records="levels")[0].splitlines()[1] == 'L1: {"tries": 1, "best": {"ms": 10}}'
    assert read(records="levels.L2.best.ms") == ("20", False)
    assert read(records="name") == ("J", False)
    first, err = read(records="log")
    assert not err and first.startswith('{"q": "0+1", "a": 1') and 'records="log", part=2' in first
    rows = [ln for p in range(1, 5) for ln in read(records="log", part=p)[0].splitlines() if ln.startswith("{")]
    assert [json.loads(r) for r in rows] == SAVE["log"]


def test_a_missing_path_is_refused_with_the_keys_there(read):
    for kw in ({}, {"fields": "q"}, {"match": "x"}):
        text, err = read(records="unfinished.rooms", **kw)
        assert err and text.endswith("; unfinished has keys: room, answers, note")
    assert read(records="log.200")[0].endswith("; log is a list of 200, 0 to 199")
    assert read(records="stars.x")[0].endswith("; stars is one value (int), nothing under it")
    assert "top level has keys: name, stars, unfinished, levels, log" in read(records="nope")[0]


def test_a_part_past_the_end_is_one_line(read):
    assert read(records="log", part=99)[0].startswith("no part 99: this read has ")
    assert read(records="levels", part=2) == ("no part 2: this read has 1 part; `part=-1` is the last", False)
    whole, _ = read(part=1)
    count = int(whole.split("[part 1 of ")[1].split(";")[0])
    assert read(part=count)[0].endswith("that was the last]")
    assert read(part=count + 1) == (f"no part {count + 1}: this read has {count} parts; `part=-1` is the last", False)


def test_a_reports_part_past_the_end_is_one_line(env):
    env.queue("001_a", "FAKE report done")
    env.tick_until(lambda: env.finished("code/001_a"))
    for section in ("", "all", "full"):
        assert planner_read.read(env.cfg, "report", "001", section=section, part=5) == (
            "no part 5: this read has 1 part; `part=-1` is the last", False)


def test_fields_nobody_has_are_named_first(read):
    text, _ = read(records="log", fields="cost, tier")
    assert text.endswith("→ log: 200 records; no record has cost, tier; their fields: a, pad, q")
    lines = read(records="log", fields="q, cost")[0].splitlines()
    assert lines[1].startswith("no record has cost;") and lines[2:4] == ["q | cost", "0+1 | -"]
    dashes = planner_read.json_fields('[{"a": "-"}]', "f", "a")[0]      # a value of `-` is a value
    assert "no record" not in dashes and dashes.endswith("a\n-")
