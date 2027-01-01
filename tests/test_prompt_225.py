"""Prompt 225: `read` `data` with `section="search"` picks JSON lines by `where` conditions, and
`spread` shows rows evenly over every line found instead of the first 40."""

import json

import pytest

from conductor import config, planner_mcp, planner_read
from conductor.planner_paging import CAP
from conductor.util import read_text


def _log() -> str:
    rows = [{"kind": "header", "name": "a, b"}]
    for run in (1, 4, 10):
        for day in range(0, 2000, 10):
            rows.append({"kind": "snapshot", "run": run, "day": day, "ranks": {"humanist": day / 100}, "on": day > 50,
                         "pad": "x" * 400} | ({"garden": 1} if day > 1000 else {}))
            if day % 500 == 0:
                rows.append({"kind": "event", "run": run, "day": day, "event": f"research:r{day}"})
    return "\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\nnot json run 4\n"


@pytest.fixture
def read(env, tmp_path):
    drive = tmp_path / "drive"
    drive.mkdir()
    (drive / "play.jsonl").write_text(_log(), encoding="utf-8", newline="\n")
    (drive / "notes.txt").write_text("one fox\n", encoding="utf-8")
    cfg = config.parse(env.control, read_text(env.control / "conductor.toml")
                       + f'\n[data]\nlogs = "{drive.as_posix()}"\n')
    return lambda name="logs/play.jsonl", section="search", **kw: planner_read.read(cfg, "data", name, section=section, **kw)


def _cells(text: str, header: str) -> list[list[str]]:
    rows = text.splitlines()
    return [[c.strip() for c in r.split("|")][1:] for r in rows[rows.index(header) + 1:]]


def test_where_takes_equal_values_and_ranges_all_holding(read):
    text, err = read(where="kind=snapshot, run=4, day=100..130", fields="run, day, garden")
    assert not err and _cells(text, "line | run | day | garden") == [["4", str(d), ""] for d in (100, 110, 120, 130)]
    assert text.startswith("4 of 614 lines in logs/play.jsonl pass kind=snapshot, run=4, day=100..130:")
    assert "\n2: " not in text
    for where, n in (("run=4, day=1980..", 2), ("run=4, day=..0", 2), ("ranks.humanist=19.9", 3), ("run=4.0, day=10", 1),
                     ("on=false, run=1", 6), ('name="a, b"', 1), ('run="4", day=10', 1), ("kind=snap", 0), ("kind=1..2", 0)):
        text, err = read(where=where)
        assert text.startswith(f"{n} of 614") if n else err, (where, text[:200])


def test_match_and_where_both_hold(read):
    text, err = read(match="research:", where="run=4", fields="day, event")
    assert not err and _cells(text, "line | day | event") == [[str(d), f"research:r{d}"] for d in (0, 500, 1000, 1500)]


def test_spread_covers_every_line_found(read):
    text, err = read(where="kind=snapshot, run=4", fields="day, ranks.humanist, garden, nope", spread=True)
    days = [int(r[0]) for r in _cells(text, "line | day | ranks.humanist | garden | nope")]
    assert not err and len(days) == 40 and (days[0], days[-1]) == (0, 1990)
    assert {b - a for a, b in zip(days, days[1:])} == {50, 60}
    assert "(40 shown, evenly spread, about 1 in 5.1, the first and last included)" in text
    assert "no line found has nope" in text
    first, _ = read(where="kind=snapshot, run=4", fields="day")
    assert "the first 40 shown" in first and "`spread=true`" in first and first.endswith("| 390")
    assert "shown" not in read(where="run=4, kind=event", spread=True)[0]


def test_spread_whole_lines_stay_in_one_part(read):
    text, err = read(where="kind=snapshot", spread=True)
    assert not err and len(text.encode("utf-8")) <= CAP and "[part" not in text
    assert text.splitlines()[1].startswith("2: ") and '"run":10,"day":1990' in text.splitlines()[-1]


def test_a_later_part_keeps_both_options(read):
    text, _ = read(where="kind=snapshot")
    assert 'where="kind=snapshot", part=2)' in text


def test_nothing_found_names_the_condition(read):
    text, err = read(where="kind=snapshot, run=9, day=5")
    assert err and text.endswith("(614 searched, 613 JSON objects): kind=snapshot leaves 600, then run=9 leaves none")
    assert "no line left has evnt; their keys: " in read(where="kind=event, evnt=1")[0]
    assert read(where="run=4", match="zebra")[0].endswith("run=4 leaves 204, then none of those holds 'zebra'")


def test_what_is_refused(read):
    for where in ("run", "day>=3", "run=", "day=a..b", "day=5..1", "day=.."):
        text, err = read(where=where)
        assert err and where in text, where
    assert "JSON object" in read("logs/notes.txt", where="a=1")[0]
    for kw in ({"where": "run=4"}, {"spread": True}):
        text, err = read(section="", **kw)
        assert err and 'section="search"' in text


def test_the_tool_lists_them():
    tool = next(t for t in planner_mcp.TOOLS if t["name"] == "read")
    assert {"where", "spread"} <= set(tool["inputSchema"]["properties"]) and "`where` =" in tool["description"]
