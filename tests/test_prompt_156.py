"""156: a question ends with its item's report: taken defaults and `(Matt's call)`s go
straight to `paged.md`; an answer to a finished item's question acts only through a parked
edit or a new item."""

from pathlib import Path

from conductor import inbox, questions

ROOT = Path(__file__).resolve().parents[1]


def test_planner_md_carries_the_standing_call():
    text = " ".join((ROOT / "planner.md").read_text(encoding="utf-8").split())
    assert "**A question ends with its item's report**" in text
    assert "every taken default and every `(Matt's call)` goes straight to `paged.md` with its default" in text   # 194
    assert "takes effect only through a parked edit or a new item" in text
    assert "is a question" not in text


def test_conductor_text_no_longer_makes_report_calls_live():
    assert "parked edit or a new item" in questions.ITEM_DONE_NOTE
    src = (ROOT / "src" / "conductor" / "inbox.py").read_text(encoding="utf-8")
    assert "raise it with Matt now" not in src and inbox.DESIGN_DEFAULT_NOTE
