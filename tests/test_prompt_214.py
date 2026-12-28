"""Prompt 214 (mathwarriors s6): a refused rewrite changes nothing, an empty body keeps the prompt,
picks launch with their maker's carry line and report, and a many row's `expect`."""

import pytest

from conductor import executor, picks, state
from conductor.util import read_text

from test_needs_pick import picker, save
from test_picker import REF, manifest_data, write_manifest
from test_planner_mcp import alive, call


@pytest.mark.parametrize("held", [False, True], ids=["queued", "held"])
def test_a_refused_rewrite_leaves_the_file_as_it_was(env, held):
    alive(env)
    item = {"repo": "code", "name": "001_menu", "held": held}
    path = env.control / ("proposed" if held else "queue/code") / "001_menu.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    # A hand's formatting, not the server's: byte for byte means these bytes.
    path.write_bytes(b"---\nrepo: code\nultracode: true   # big\naudit: true\ndepends_on: 000_first\n---\n\ndo it\n\n- twice\n")
    was = path.read_bytes()
    refused = [({"meta": {"max_hours": "lots"}, "body": "new"}, "max_hours"),
               ({"meta": {"nonsense": 1}}, "unknown front-matter"),
               ({"meta": {"resume": "code/404_gone", "template": "cleanup"}, "body": ""}, "is refused on a resume item"),
               ({"meta": {}, "body": " \n"}, "`meta` is empty")]
    if not held:                                        # what only the queue's state can say
        refused += [({"meta": {"needs_pick": "evil_julia"}, "body": ""}, "no picker is named evil_julia"),
                    ({"meta": {"resume": "code/404_gone"}, "body": "ask"}, "no finished item code/404_gone")]
    for args, why in refused:
        text, err = call(env, "queue_item", {**item, **args})
        assert err and why in text and "othing was written" in text, text
        assert path.read_bytes() == was, args
    assert not env.events("edited") and not env.events("invalid")


@pytest.mark.parametrize("body", [{}, {"body": ""}], ids=["missing", "empty"])
def test_meta_alone_changes_its_keys_and_keeps_the_prompt(env, body):
    picker(env)
    alive(env)
    path = env.queue("002_wire", "do it\n\n- twice", ultracode="true", audit="true", depends_on="000_first")
    env.d.tick()
    text, err = call(env, "queue_item", {"repo": "code", "name": "002_wire", "meta": {"needs_pick": "art_alts"}, **body})
    assert not err and "(needs_pick: art_alts added)" in text, text
    assert read_text(path) == ("---\nrepo: code\nultracode: true\naudit: true\ndepends_on: 000_first\n"
                               "needs_pick: art_alts\n---\ndo it\n\n- twice\n")
    text, err = call(env, "queue_item", {"repo": "code", "name": "fresh", "meta": {"audit": True}, **body})
    assert err and "a new item needs `body`" in text


def test_a_rewrite_landing_mid_tick_is_judged_by_the_next(env):
    """The scan parsed the old text: neither its errors nor silence may stand for the new one."""
    env.queue("002_wire", "do it", depends_on="000_first", alongside="true")
    env.d.tick()
    view = state.scan(env.d.cfg, env.d.log)
    env.queue("002_wire", "do it", depends_on="000_first")
    env.d._scan_queue(view)
    assert len(env.events("invalid")) == 1 and not env.events("edited")
    env.d.tick()
    [ev] = env.events("edited")
    assert ev.detail["changes"] == ["alongside removed (was true)"] and len(env.events("invalid")) == 1


def made(env, carry="never --recut; Carmen is on magenta") -> picks.Manifest:
    """The picker's maker, finished with a carry line and a report."""
    write_manifest(env.repo)
    env.d.log.append("finish", item="code/001_art", repo="code", status="done", pick=REF, carry=carry)
    report = env.d.cfg.report_path("code", "001_art")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("status: done\n", encoding="utf-8")
    return picks.load_manifest(env.cfg, REF)


def test_picks_launch_with_their_makers_carry_line_and_report(env):
    manifest = made(env)
    env.queue("002_wire", "FAKE report done", needs_pick="art_alts")
    env.d.tick()
    assert not env.events("start")
    save(env, manifest)
    env.tick_until(lambda: env.finished("code/002_wire"))
    prompt = read_text(executor.RunPaths.for_name(env.d.cfg, "code", "002_wire").prompt)
    said = prompt[prompt.index("- Logo (`logo`)"):]
    assert "made by `code/001_art`" in said and "`carry:` line: never --recut; Carmen is on magenta" in said
    assert str(env.d.cfg.report_path("code", "001_art").resolve()) in said


def test_the_maker_is_the_newest_finish_before_the_save(env):
    save(env, made(env, "none"))
    env.d.log.append("finish", item="code/009_next", repo="code", status="done", pick="code/picks/other.json", carry="no")
    text = picks.section(env.cfg, "art_alts", env.d.log)
    assert "`code/001_art`" in text and "carry:" not in text and "009_next" not in text
    env.d.cfg.report_path("code", "001_art").unlink()
    assert picks.section(env.cfg, "art_alts", env.d.log) == picks.section(env.cfg, "art_alts")


def test_expect_is_a_many_rows_whole_number(env):
    data = manifest_data()
    data["rows"][0] |= {"kind": "many", "expect": 3}
    data["rows"][1]["expect"] = 3                       # a one row has one pick: ignored
    write_manifest(env.repo, data)
    assert [r.expect for r in picks.load_manifest(env.cfg, REF).rows] == [3, 0]
    for bad in ("3", True, -1, 2.5):
        data["rows"][0]["expect"] = bad
        write_manifest(env.repo, data)
        with pytest.raises(ValueError, match=r"rows\[0\]\.expect"):
            picks.load_manifest(env.cfg, REF)
