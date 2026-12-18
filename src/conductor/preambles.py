"""The text an executor is sent: preambles and their optional blocks, kept as Markdown files in
`templates/preambles/` beside the maintenance templates and read at each launch.

A file holds one text named after the file (`full.md`, `light.md`, `watch.md`, `pick.md`), or
several, each after a `<!-- name -->` line of its own. A text is stripped of the blank lines and
spaces around it: `executor.py` adds whatever joins it to its neighbours. Placeholders are
`{{name}}`, as in the maintenance templates, filled in one pass by `fill`, so a value that
itself holds `{{…}}` (an amendment, an item's gist) is never filled again.
"""

from __future__ import annotations

import re
from pathlib import Path

DIR = Path(__file__).with_name("templates") / "preambles"
MARK_RE = re.compile(r"^<!-- (\w+) -->$", re.MULTILINE)
PLACE_RE = re.compile(r"\{\{(\w+)\}\}")

_cache: tuple[tuple, dict[str, str]] | None = None


def _sections(path: Path) -> dict[str, str]:
    parts = MARK_RE.split(path.read_text(encoding="utf-8"))
    if len(parts) == 1:
        return {path.stem: parts[0].strip()}
    if parts[0].strip():
        raise ValueError(f"{path.name}: text before its first `<!-- name -->` line")
    return {name: text.strip() for name, text in zip(parts[1::2], parts[2::2])}


def texts() -> dict[str, str]:
    """Every text by name, read again only when a file changed."""
    global _cache
    files = sorted(DIR.glob("*.md"))
    stamp = tuple((p.name, p.stat().st_mtime_ns) for p in files)
    if _cache is None or _cache[0] != stamp:
        found: dict[str, str] = {}
        for path in files:
            for name, text in _sections(path).items():
                if name in found:
                    raise ValueError(f"{path.name}: `{name}` is named twice")
                found[name] = text
        _cache = (stamp, found)
    return _cache[1]


def text(name: str, /, lead: str = "", trail: str = "", **values: object) -> str:
    """The text `name`, filled, between `lead` and `trail` (the blank lines its file strips)."""
    return lead + fill(texts()[name], **values) + trail


def fill(text: str, /, **values: object) -> str:
    """Each `{{name}}` replaced by `str(values[name])`; one missing is an error."""
    def one(m: re.Match) -> str:
        if m[1] not in values:
            raise KeyError(f"preamble placeholder {{{{{m[1]}}}}} has no value")
        return str(values[m[1]])
    return PLACE_RE.sub(one, text)
