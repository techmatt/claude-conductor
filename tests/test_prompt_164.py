"""164: a report's header is read in any order, and a missing `blocks` or `carry` under a
valid status is a warning, never a red (helium-hustle 199 put `partial:` second, lost its
`carry`, went red, stayed unmerged and held its queue). `land X` alone recovers one that did."""

from pathlib import Path

import pytest

from conductor import executor, parked, state, warns
from conductor.daemon_merge import stamp_model, stamp_report
from conductor.util import read_text

from test_parked import write_parked

HH_199 = Path(__file__).parent / "data" / "helium_hustle_199_report.md"


def test_199s_header_reads_whole():
    header, problem = executor.read_header(HH_199)
    assert problem is None and "missing" not in header
    assert header["status"] == "partial" and header["blocks"] == "none"
    assert header["carry"].startswith("the skilled player is `agents::skilled`")
    assert header["partial"].startswith("one done-when line is unmet")
    assert header["slow"].startswith("the goal-growth projection") and header["friction"].startswith("a helper")
    assert "parked" not in header                   # `parked P1: done` is past the blank line


def test_the_block_ends_at_its_first_non_key_line(tmp_path):
    r = tmp_path / "r.md"
    # Any order, `---` too; a key after the block is body.
    r.write_text("---\ncarry: c\nslow: s\nstatus: done\nblocks: b\n---\n\nfriction: body\n", encoding="utf-8")
    header, problem = executor.read_header(r)
    assert problem is None and (header["carry"], header["status"], header["blocks"]) == ("c", "done", "b")
    assert "friction" not in header
    # A blank line ends it: `carry` after one is missing, a warning only.
    r.write_text("status: done\nblocks: none\n\ncarry: c\n", encoding="utf-8")
    header, problem = executor.read_header(r)
    assert problem is None and header["missing"] == ["carry"]
    # No status, or a bad one, is still red.
    r.write_text("blocks: none\ncarry: none\n", encoding="utf-8")
    assert executor.read_header(r)[1] == "report header missing status"
    r.write_text("# Title\nstatus: done\nblocks: none\ncarry: none\n", encoding="utf-8")
    assert executor.read_header(r)[1] == "report header missing status"


def test_stamps_go_after_the_whole_block(tmp_path):
    r = tmp_path / "r.md"
    r.write_text("status: partial\npartial: x\nblocks: none\ncarry: c\nslow: none\n\nparked P1: done\n", encoding="utf-8")
    stamp_report(r, "red (y)")
    stamp_model(r, "claude-x")
    lines = read_text(r).splitlines()
    assert lines[5:8] == ["conductor: red (y)", "model: claude-x", ""]
    header, problem = executor.read_header(r)
    assert problem is None and header["carry"] == "c"


@pytest.mark.slow
def test_a_done_report_with_no_carry_merges_with_one_warning(env):
    env.queue("001_a", "# A\nFAKE commit a.txt a\nFAKE header status: done\\nblocks: none\\nwarnings: none")
    env.tick_until(lambda: env.finished("code/001_a"))
    fin = env.finished("code/001_a")
    assert fin.detail["status"] == "done" and fin.detail["merged"], fin.detail
    assert not fin.detail["reasons"] and not env.events("red")
    assert warns.warning_parts(warns.warnings_text(fin.detail)) == [
        ("header", "report header missing carry (judged on its status: not a red)")]
    assert not state.scan(env.d.cfg, env.d.log).red_hold
    assert (env.repo / "a.txt").is_file()
    env.d.write_inbox(force=True)
    assert "**header**: report header missing carry" in read_text(env.control / "inbox.md")


@pytest.mark.slow
def test_land_settles_the_parked_edits_a_red_put_back(env):
    write_parked(env, "rename hardware to Chips", "drop the old splash")
    env.queue("001_g", "# G\nFAKE commit g.txt one\nFAKE commit b.txt nope\nFAKE note parked P1: done\n"
              "FAKE note parked P2: skipped (no splash left)", paths="['g.txt']")
    env.tick_until(lambda: env.finished("code/001_g"))
    assert env.finished("code/001_g").detail["status"] == "red"
    assert [e.text for e in parked.waiting(env.control, "code")] == ["rename hardware to Chips", "drop the old splash"]
    env.signal("l.signal", "land: 001_g\n")
    env.tick_until(lambda: any(e.detail.get("state") == "landed" for e in env.events("land")))
    [landed] = [e for e in env.events("land") if e.detail.get("state") == "landed"]
    assert landed.detail["parked_done"] == ["rename hardware to Chips"]
    assert [e.text for e in parked.waiting(env.control, "code")] == ["drop the old splash"]
    assert not state.scan(env.d.cfg, env.d.log).red_hold
