"""`read`'s `match` on a text file (docs/mcp.md): the one top-level bullet holding a phrase,
else the table row(s), else the paragraph, each under its heading; with the section helpers
`planner_read` uses too."""

from __future__ import annotations

import re

CAP = 8000                  # planner_read.CAP: a paragraph longer than this is cut
NOTE_CHARS = 160
ROWS_MAX = 3
SHOWN = 8                   # candidates a miss with several hits lists
FEW = 3                     # held by this many or fewer, a read returns them all whole


def _cut(text: str, n: int = NOTE_CHARS) -> str:
    return text if len(text) <= n else text[:n - 1] + "…"


def sections(text: str, level: str = "## ") -> list[tuple[str, int, int]]:
    """(heading, start line, end line) of each `level` section."""
    lines = text.splitlines()
    heads = [(ln[len(level):].strip(), i) for i, ln in enumerate(lines) if ln.startswith(level)]
    return [(h, i, heads[n + 1][1] if n + 1 < len(heads) else len(lines)) for n, (h, i) in enumerate(heads)]


def section_span(text: str, name: str) -> tuple[int, int] | None:
    """(start, end) lines of the `## ` (else `### `) section whose heading starts with `name`
    (case and `*` ignored)."""
    want = name.strip().strip("*").lower()
    for level in ("## ", "### "):
        for head, a, b in sections(text, level):
            if head.strip("*").lower().startswith(want):
                return a, b
    return None


def section_text(text: str, name: str) -> str | None:
    span = section_span(text, name)
    return "\n".join(text.splitlines()[span[0]:span[1]]).rstrip() if span else None


BULLET_RE = re.compile(r"^([-*+]|\d+[.)]) ")
HEADING_RE = re.compile(r"^#{1,6} ")


def bullets(text: str) -> list[tuple[int, int]]:
    """(start line, end line) of each top-level bullet of `text`: a line at column 0 opening
    `- `, `* `, `+ ` or `1. `, with the indented lines under it (a blank line inside, when an
    indented one follows), its trailing blank lines left out."""
    lines, out = text.splitlines(), []
    i = 0
    while i < len(lines):
        if not BULLET_RE.match(lines[i]):
            i += 1
            continue
        start, j, end = i, i + 1, i + 1
        while j < len(lines) and (not lines[j].strip() or lines[j][:1] in (" ", "\t")):
            if lines[j].strip():
                end = j + 1
            j += 1
        out.append((start, end))
        i = end
    return out


def _squash(s: str) -> str:
    return " ".join(s.split()).lower()


def find_bullets(text: str, match: str, first_line: bool = False) -> list[tuple[int, int]]:
    """The top-level bullets holding `match` (case and spacing free), anywhere in the bullet or,
    with `first_line`, in its first line."""
    want, lines = _squash(match), text.splitlines()
    return [(a, b) for a, b in bullets(text)
            if want and want in _squash(lines[a] if first_line else " ".join(lines[a:b]))]


LEAD_RE = re.compile(r"^(?:[-*+]|\d+[.)])\s+\*\*(.+?)\*\*")


def _lead(line: str) -> str:
    """A bullet's bold lead (`- **Doc habit.** ...` → `doc habit`), squashed, its closing
    punctuation dropped; empty when it opens with none."""
    m = LEAD_RE.match(line)
    return _squash(m[1]).rstrip(" .:;,-—") if m else ""


def by_lead(text: str, hits: list[tuple[int, int]], match: str) -> list[tuple[int, int]]:
    """Of several bullets holding `match`, the one whose bold lead equals it, failing
    that the one whose lead starts with it (a bullet's title beats another's passing
    mention); else `hits` unchanged."""
    if len(hits) < 2:
        return hits
    want, lines = _squash(match).rstrip(" .:;,-—"), text.splitlines()
    for test in (lambda lead: lead == want, lambda lead: lead.startswith(want)):
        if len(got := [h for h in hits if (lead := _lead(lines[h[0]])) and test(lead)]) == 1:
            return got
    return hits


def heading_of(text: str, line: int) -> str | None:
    """The `## ` heading `line` sits under, if any."""
    return next((h for h, a, b in sections(text) if a <= line < b), None)


def bullet_misses(text: str, hits: list[tuple[int, int]], match: str, where: str) -> str:
    """Why `match` named no single bullet: the first lines of those it names, or that none does."""
    lines = text.splitlines()
    if not hits:
        return f"no top-level bullet in {where} holds {match!r}"
    shown = "\n".join(f"- line {a + 1}: {_cut(lines[a], 120)}" for a, _ in hits[:SHOWN])
    return f"{len(hits)} top-level bullets in {where} hold {match!r}: give a longer piece of one\n{shown}"


def several(text: str, hits: list[tuple[int, int]], match: str, where: str, kind: str) -> tuple[str, bool] | None:
    """A read's few hits (`FEW` or fewer, together within `CAP`) each whole under its place, so
    a phrase held twice costs no second call; None when there are more (the caller refuses)."""
    if len(hits) > FEW:
        return None
    lines = text.splitlines()
    shown = [_at(where, heading_above(lines, a) if not HEADING_RE.match(lines[a]) else None, a) + "\n"
             + "\n".join(lines[a:b]) for a, b in hits]
    body = f"{len(hits)} {kind} in {where} hold {match!r}, each whole:\n\n" + "\n\n".join(shown)
    return (body, False) if len(body.encode("utf-8")) <= CAP else None


def _at(where: str, head: str | None, line: int) -> str:
    """`(file › heading, line N)`: the file from `where`, the heading found (not `where`'s)."""
    return f"({where.split(' › ', 1)[0]}{' › ' + head if head else ''}, line {line + 1})"


def bullet_read(text: str, match: str, where: str, span: tuple[int, int] | None = None) -> tuple[str, bool]:
    """The one top-level bullet (with its sub-bullets) holding `match`, within the lines `span` if
    given; with several, the one whose first line has it, if just one does. None: a table row, then a
    paragraph."""
    lo, hi = span or (0, len(text.splitlines()))
    hits = [h for h in find_bullets(text, match) if lo <= h[0] < hi]
    hits = by_lead(text, hits, match)
    if len(hits) > 1 and len(first := [h for h in hits if h in find_bullets(text, match, True)]) == 1:
        hits = first
    if not hits:
        return table_read(text, match, where, (lo, hi))
    if len(hits) != 1:
        return several(text, hits, match, where, "top-level bullets") or (bullet_misses(text, hits, match, where), True)
    a, b = hits[0]
    return _at(where, heading_of(text, a), a) + "\n" + "\n".join(text.splitlines()[a:b]), False


TABLE_SEP = re.compile(r"^\|[\s:|-]+\|\s*$")


def table_read(text: str, match: str, where: str, span: tuple[int, int]) -> tuple[str, bool]:
    """The table row(s) holding `match`, under their table's header (so one row of a file
    that is one table costs no read of the whole). Rows whose first cell holds it
    win over rows that only mention it; up to `ROWS_MAX` come back. None: a paragraph."""
    lines, (lo, hi) = text.splitlines(), span
    want = _squash(match)
    rows = [i for i in range(lo, hi) if lines[i].startswith("|") and not TABLE_SEP.match(lines[i])
            and not (i + 1 < len(lines) and TABLE_SEP.match(lines[i + 1])) and want in _squash(lines[i])]
    first = [i for i in rows if want in _squash(lines[i].split("|")[1] if lines[i].count("|") > 1 else "")]
    rows = first or rows
    if not rows:
        return paragraph_read(text, match, where, span)
    if len(rows) > ROWS_MAX:
        shown = "\n".join(f"- line {i + 1}: {_cut(lines[i], 120)}" for i in rows[:SHOWN])
        return f"{len(rows)} table rows in {where} hold {match!r}: give a longer piece of one\n{shown}", True
    head = next((j for j in range(rows[0], -1, -1) if j + 1 < len(lines) and lines[j].startswith("|")
                 and TABLE_SEP.match(lines[j + 1])), None)
    top = lines[head:head + 2] if head is not None else []
    return _at(where, heading_of(text, rows[0]), rows[0]) + "\n" + "\n".join(top + [lines[i] for i in rows]), False


def _opens(lines: list[str], i: int) -> bool:
    """Line `i` opens a paragraph without a blank line: a heading, or a bold lead after a line
    ending a sentence (rules pages run `**Production** …` paragraphs together)."""
    return bool(HEADING_RE.match(lines[i])) or (
        lines[i].startswith("**") and i > 0 and lines[i - 1].rstrip()[-1:] in (".", ":", ")", "!", "?"))


def paragraphs(lines: list[str], lo: int, hi: int) -> list[tuple[int, int]]:
    """(start, end) of each paragraph in `lines[lo:hi]`: a run of non-blank lines, a heading or
    bold lead (`_opens`) starting a new one; a heading alone holds the paragraph after it."""
    out, start = [], None
    for i in range(lo, hi):
        if not lines[i].strip():
            if start is not None:
                out.append((start, i))
                start = None
        elif start is not None and _opens(lines, i):
            out.append((start, i))
            start = i
        elif start is None:
            start = i
    if start is not None:
        out.append((start, hi))
    joined = []
    for a, b in out:            # a lone heading line takes the paragraph after it
        if joined and joined[-1][1] - joined[-1][0] == 1 and HEADING_RE.match(lines[joined[-1][0]]):
            joined[-1] = (joined[-1][0], b)
        else:
            joined.append((a, b))
    return joined


def heading_above(lines: list[str], line: int) -> str | None:
    """The nearest heading of any level at or above `line`, its `#`s dropped."""
    return next((lines[i].lstrip("#").strip() for i in range(line, -1, -1) if HEADING_RE.match(lines[i])), None)


def paragraph_read(text: str, match: str, where: str, span: tuple[int, int]) -> tuple[str, bool]:
    """The paragraph holding `match`, under its heading, when no bullet or table row does
    (pages of prose have neither). With
    several, each one's heading and first words; with none, that it is nowhere there."""
    lines, (lo, hi) = text.splitlines(), span
    want = _squash(match)
    hits = [(a, b) for a, b in paragraphs(lines, lo, hi) if want and want in _squash(" ".join(lines[a:b]))]
    if not hits:
        return f"{match!r} is nowhere in {where}", True
    if len(hits) > 1 and (got := several(text, hits, match, where, "paragraphs")):
        return got
    if len(hits) > 1:
        shown = "\n".join(f"- line {a + 1} ({heading_above(lines, a) or 'top'}): "
                          f"{_cut(' '.join(lines[a].split()), 100)}" for a, _ in hits[:SHOWN])
        more = f"\n- … {len(hits) - SHOWN} more" if len(hits) > SHOWN else ""
        return (f"{len(hits)} paragraphs in {where} hold {match!r}: give a longer piece of one, or a "
                f"`section`\n{shown}{more}"), True
    a, b = hits[0]
    body = "\n".join(lines[a:b])
    if len(body.encode("utf-8")) > CAP:
        body = body.encode("utf-8")[:CAP].decode("utf-8", "ignore") + "\n…(cut: read its `section`)"
    head = heading_above(lines, a) if not HEADING_RE.match(lines[a]) else None
    return _at(where, head, a) + "\n" + body, False
