"""184: the parts check reads the amendment forms executors write; the full preamble plans spare
time, runs long Python unbuffered and reviews a render round before its finals (the farm half:
src/conductor/remote/tests/test_remote_184.py)."""

from conductor import executor, parts
from conductor.items import Item
from test_preamble import SHORT, render

PROMPT = "Two fixes.\n\n1. Blocks.\n2. Tiles.\n"


def test_amendment_headings_and_hash_forms_count():
    # helium-hustle 385, 388, 391: each covered its amendment, and each got a `parts:` warning.
    for report in ("## A14863 (Blocks display): done\n", "A#14704: done.\n", "**A#14704 (tiles)**: partly — half\n",
                   "### Amendment #14704 — tiles\n\nDone: both views.\n", "## A14704: Tiles — not done, out of scope\n"):
        aid = 14863 if "14863" in report else 14704
        assert parts.amend_accounted(report, aid), report
    assert parts.amend_accounted("## A14704 (tiles)\n\nWe looked at it.\n", 14704)     # since 227: no status needed
    assert not parts.amend_accounted("We looked at A14704.\n", 14704)
    assert not parts.amend_accounted("A147040: done\n", 14704)
    # Numbered parts by heading, too; a longer number never stands for a shorter one.
    report = "## 1. Blocks (the view): done\n## Part 2 — tiles\nPartly: one view left.\n"
    assert parts.missing(PROMPT, report, []) is None
    assert parts.missing(PROMPT, "## 12 blocks: done\n- 1: done\n", []).endswith(
        "part 2 (one each: done / partly / not done + why)")


def test_the_full_preamble_names_the_exact_line_and_new_rules(env):
    text = " ".join(render(env, SHORT * 3).split())
    assert "exactly `1: done — <why>` (or `partly`, `not done`), `A14863: done — <why>` for amendment #14863, not a bullet" in text
    assert "a long Python CLI unbuffered (`python -u`)" in text
    assert "An art or render round gets it, and a whole-record check" in text
    assert "Spare time:" not in text                          # no time target, no spare-time line


def test_a_time_target_plans_its_spare_time(env):
    text = " ".join(render(env, SHORT * 3, max_hours=4.0).split())
    assert "a `spare time` row" in text and "~40 min before the kill time" in text
    assert "`nothing useful left: <why>`" in text
    aimed = " ".join(render(env, SHORT * 3 + "Four hours is a target, not a cap. ").split())
    assert "~40 min before the prompt's time" in aimed


def test_light_preamble_still_under_its_cap(env):
    light = render(env, SHORT)
    assert len(light.split()) <= 450


def test_time_text_without_a_target_has_no_spare_line(tmp_path):
    from datetime import datetime
    item = Item("code", "001_a", tmp_path / "a.md", num=1, body="Plain work.")
    assert "Spare time" not in executor.time_text(item, 8.0, datetime(2026, 12, 17, 20))
