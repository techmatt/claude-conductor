"""Prompt 223: `read` `data` `<folder>/newest`, parts counted from the end, a short folder listing."""

import os

import pytest

from conductor import config, planner_mcp, planner_read
from conductor.planner_paging import CAP, PastEnd, paged, parts
from conductor.util import read_text

AGAIN = "read(part={part})"


@pytest.fixture
def folder(tmp_path):
    drive = tmp_path / "drive"
    (drive / "sub").mkdir(parents=True)
    for i in range(30):
        f = drive / f"log-{i:02d}.jsonl"
        f.write_text("".join(f"{i} line {n} {'x' * 80}\n" for n in range(300)), encoding="utf-8", newline="\n")
        os.utime(f, (1_700_000_000 + i * 60,) * 2)
    return drive


@pytest.fixture
def read(env, folder):
    cfg = config.parse(env.control, read_text(env.control / "conductor.toml") + f'\n[data]\nlogs = "{folder.as_posix()}"\n')
    return lambda name="logs", **kw: planner_read.read(cfg, "data", name, **kw)


def test_the_newest_file_from_its_end(read, folder):
    text, err = read("logs/newest", part=-1)
    assert not err and text.startswith("logs/log-29.jsonl (") and "the newest of 30 files:" in text.splitlines()[0]
    assert "\n29 line 299 " in text and 'name="logs/log-29.jsonl", part=' in text
    assert read("logs/newest")[0].count('name="logs/log-29.jsonl", part=2') == 1
    assert read("logs/newest", section="search", match="line 299")[0].splitlines()[0].startswith("logs/log-29.jsonl (")
    assert read("logs/sub/newest") == ("no file directly in logs/sub/", True)
    assert read("logs/../newest")[1]
    (folder / "newest").write_text("a file of that name", encoding="utf-8")
    assert read("logs/newest") == ("a file of that name", False)


def test_a_folder_lists_ten_and_the_total(read):
    text, _ = read(section="")
    # `sub/` was made last, so it leads
    assert text.startswith("logs/ (31, newest first):\n- sub/\n- log-29") and text.count("\n- ") == 10
    assert "… and 21 more" in text
    for kw in ({"part": 1}, {"part": -1}, {"section": "all"}):
        assert read(**kw)[0].count("\n- ") == 31
    text, _ = read(match="LOG-1")
    assert text.count("\n- ") == 10 and "10 of 31 names" in text
    assert read(match="zebra")[1]


def test_parts_from_the_end():
    text = "".join(f"{n} {'y' * 90}\n" for n in range(1000))
    pieces = parts(text)
    assert paged(text, -2, AGAIN).startswith(pieces[-2].rstrip("\n"))
    assert f"[part {len(pieces) - 1} of {len(pieces)}; before it: read(part={len(pieces) - 2})]" in paged(text, -2, AGAIN)
    assert paged(text, -len(pieces), AGAIN).startswith("0 y")
    for past in (len(pieces) + 1, -len(pieces) - 1):
        with pytest.raises(PastEnd, match=rf"no part {past}: this read has {len(pieces)} parts; `part=-1` is the last"):
            paged(text, past, AGAIN)
    assert paged("one\n", -1, AGAIN) == "one"


def test_a_short_last_part_is_filled_with_whole_lines():
    text = "".join(f"{n:03d} {'y' * 95}\n" for n in range(81))      # 80 lines fill a part
    assert len(parts(text)) == 2 and len(parts(text)[1]) == 100
    got = paged(text, -1, AGAIN)
    assert got.startswith("001 y") and "\n080 y" in got and "[part 2 of 2, under the end of part 1; before it" in got
    assert paged(text, 2, AGAIN).startswith("080 y")


def test_a_part_inside_a_long_line_says_so():
    text = "first\n" + "é" * CAP + "\nlast\n"
    n = len(parts(text))
    assert paged(text, 3, AGAIN).startswith("(starts inside line 2)\né")
    assert not paged(text, 2, AGAIN).startswith("(starts")
    got = paged(text, -1, AGAIN)
    assert got.startswith("(starts inside line 2)\né") and f"last\n\n[part {n} of {n}" in got
    assert len(got.encode("utf-8")) < CAP + 200


def test_other_reads_take_it_and_the_tool_says_so(env):
    text, err = planner_read.read(None, "doc", "mcp", part=-1)
    assert not err and "; before it: read(what=\"doc\"" in text
    assert planner_read.read(None, "ledger", part=-3)[0].startswith("no part -3: this read has 1 part")
    said = next(t for t in planner_mcp.TOOLS if t["name"] == "read")["description"]
    assert "part=-1 the last" in said and "<folder>/newest" in said and "10 newest names" in said
