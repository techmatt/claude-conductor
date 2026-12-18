"""Preambles as text files (`templates/preambles/`, `preambles.py`): one pass of `{{name}}`
placeholders, a section per `<!-- name -->` line, and the light preamble's `broken or unsafe`."""

from datetime import datetime
from pathlib import Path

import pytest

from conductor import executor, preambles
from conductor.items import Item
from conductor.preambles import fill, texts


def test_every_file_parses_and_names_are_unique():
    t = texts()
    for name in ("full", "light", "watch", "pick", "review", "calls", "stage", "resume", "time_budget", "beside_tell"):
        assert t[name] and t[name] == t[name].strip(), name
    assert executor.RULINGS in t["rulings_full"] and executor.RULINGS in t["review_rulings"]


def test_fill_is_one_pass_and_strict():
    assert fill("a {{x}} b", x="{{y}}", y="no") == "a {{y}} b"
    with pytest.raises(KeyError):
        fill("{{missing}}")


def test_an_edited_file_is_read_again(tmp_path, monkeypatch):
    monkeypatch.setattr(preambles, "DIR", tmp_path)
    monkeypatch.setattr(preambles, "_cache", None)
    (tmp_path / "one.md").write_text("Hello {{who}}.\n", encoding="utf-8")
    (tmp_path / "two.md").write_text("<!-- a -->\nA\n\n<!-- b -->\n\nB\n", encoding="utf-8")
    assert texts() == {"one": "Hello {{who}}.", "a": "A", "b": "B"}
    (tmp_path / "one.md").write_text("Bye.\n", encoding="utf-8")
    import os
    os.utime(tmp_path / "one.md", ns=(1, 2))
    assert texts()["one"] == "Bye."


def test_the_light_preamble_says_broken_or_unsafe(env):
    item = Item("code", "001_a", env.control / "queue" / "code" / "001_a.md", num=1, body="Fix the typo in the README.")
    text = executor.build_prompt(env.cfg, item, executor.RunPaths.for_item(env.cfg, item), 1.0, datetime(2026, 12, 18, 9))
    assert "`red`: broken or unsafe;" in " ".join(text.split())
    assert "`red`: something broken or unsafe" in texts()["full"]


def test_executor_holds_no_preamble_text():
    source = Path(executor.__file__).read_text(encoding="utf-8")
    for phrase in ("Nobody is watching", "Diff review.", "Pickers.", "Short calls.", "Leftover budget"):
        assert phrase not in source, phrase
