"""Prompt 221: `read` `data` with `section="search"` lists every line of a declared file holding a
phrase, JSON lines by chosen `fields`; a refused `match` says so."""

import json

import pytest

from conductor import config, planner_mcp, planner_read
from conductor.util import read_text

KIND = '"kind":"retirement"'


def _log() -> str:
    rows = []
    for i in range(2000):
        row = {"tick": i, "run": i // 500, "snapshot": {"credits": i * 3, "pad": "x" * 400}, "kind": "tick"}
        if i % 500 == 499:
            row |= {"kind": "retirement", "ended": "voluntary", "after": "y" * 400}
            if i != 999:
                row["days"] = i // 5
        rows.append(json.dumps(row, separators=(",", ":")))
    return "\n".join(rows) + "\n"


@pytest.fixture
def read(env, tmp_path):
    drive = tmp_path / "drive"
    drive.mkdir()
    (drive / "play.jsonl").write_text(_log(), encoding="utf-8", newline="\n")
    (drive / "notes.txt").write_text("one Fox\ntwo\nthe  fox again\n", encoding="utf-8")
    cfg = config.parse(env.control, read_text(env.control / "conductor.toml")
                       + f'\n[data]\nlogs = "{drive.as_posix()}"\n')
    return lambda name="logs/play.jsonl", **kw: planner_read.read(cfg, "data", name, **kw)


def test_fields_of_every_line_holding_it(read):
    text, err = read(section="search", match=KIND, fields="tick, run, ended, days")
    assert not err and len(text.encode("utf-8")) < 1000
    assert text.splitlines() == [
        f"4 of 2000 lines in logs/play.jsonl hold {KIND!r}:", "line | tick | run | ended | days",
        "500 | 499 | 0 | voluntary | 99", "1000 | 999 | 1 | voluntary |",
        "1500 | 1499 | 2 | voluntary | 299", "2000 | 1999 | 3 | voluntary | 399"]
    text, _ = read(section="search", match=KIND, fields="snapshot.credits, nope")
    assert "no line found has nope; their keys: after, days, ended, kind, run, snapshot, tick" in text
    assert "500 | 1497 |" in text


def test_a_long_line_is_cut_around_the_hit(read):
    text, err = read(section="search", match=KIND)
    rows = text.splitlines()[1:]
    assert not err and len(rows) == 4 and rows[0].startswith("500: …")
    assert all(KIND in r and len(r) < 320 for r in rows)


def test_many_hits_show_forty_and_the_count(read):
    text, _ = read(section="search", match='"run":1', fields="tick")
    assert text.startswith("500 of 2000 lines") and "the first 40 shown" in text and len(text.splitlines()) == 42
    text, err = read(section="search", match='{"tick":1')          # over a part: the footer keeps the braces
    assert not err and 'match="{"tick":1", part=2)' in text


def test_plain_text_and_what_is_refused(read):
    assert read("logs/notes.txt", section="search", match="the fox")[0].endswith(":\n3: the fox again")
    text, err = read("logs/notes.txt", section="search", match="fox", fields="tick")
    assert err and "none a JSON object" in text
    assert read(section="search", match="zebra") == ("no line of logs/play.jsonl holds 'zebra' (2000 searched)", True)
    assert read(section="search")[1] and read("logs", section="search", match="x")[1]


def test_a_refused_match_names_the_search(read):
    for kw in ({}, {"fields": "tick"}):
        text, err = read(match=KIND, **kw)
        assert err and 'section="search"' in text
    assert 'section="search"' not in read(match="zebra")[0]


def test_the_tool_says_so():
    said = next(t for t in planner_mcp.TOOLS if t["name"] == "read")["description"]
    assert "every line of the file holding it" in said
