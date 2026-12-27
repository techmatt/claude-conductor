"""`read`'s `match` on a text file (docs/mcp.md): the one top-level bullet holding a phrase,
else the table row(s), else the paragraph, each under its heading; with the section helpers
`planner_read` uses too."""

from __future__ import annotations

import re

CAP = 8000                  # planner_read.CAP: what one read returns
LONG = 3000                 # a paragraph over this many bytes comes as the block around the match
SMALL_BLOCK = 5             # a block of fewer lines gives way to the one around it, if that is not LONG
WINDOW = 12                 # lines each side of a match that no block fits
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


LEAD_RE = re.compile(r"^(?:(?:[-*+]|\d+[.)])\s+)?\*\*(.+?)\*\*")
LEAD_END = " .:;,-—"


def bold_lead(lines: list[str], a: int, b: int) -> str:
    """The bold lead the bullet or paragraph `lines[a:b]` opens with (`- **Doc habit.** ...` →
    `Doc habit`; it may wrap), its closing punctuation dropped; empty when it opens with none."""
    m = LEAD_RE.match(" ".join(" ".join(lines[a:b]).split()))
    return m[1].rstrip(LEAD_END) if m else ""


def by_lead(text: str, hits: list[tuple[int, int]], match: str) -> list[tuple[int, int]]:
    """Of several bullets holding `match`, the one whose bold lead equals it, failing
    that the one whose lead starts with it (a bullet's title beats another's passing
    mention); else `hits` unchanged."""
    if len(hits) < 2:
        return hits
    want, lines = _squash(match).rstrip(LEAD_END), text.splitlines()
    for test in (lambda lead: lead == want, lambda lead: lead.startswith(want)):
        if len(got := [h for h in hits if (lead := bold_lead(lines, *h).lower()) and test(lead)]) == 1:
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


def led_paragraphs(lines: list[str], lo: int, hi: int) -> list[tuple[int, int, str]]:
    """(start, end, lead) of each paragraph of `lines[lo:hi]` opening with a bold lead, a heading above it left out."""
    out = []
    for a, b in paragraphs(lines, lo, hi):
        while a < b and (not lines[a].strip() or HEADING_RE.match(lines[a])):
            a += 1
        if a < b and lines[a].startswith("**") and (lead := bold_lead(lines, a, b)):
            out.append((a, b, lead))
    return out


def lead_paragraph(text: str, match: str, span: tuple[int, int]) -> tuple[int, int, bool] | None:
    """(start, end, exact) of the one paragraph whose bold lead is `match`, failing that starts with it."""
    lines, want = text.splitlines(), _squash(match).rstrip(LEAD_END)
    leads = [(a, b, lead.lower()) for a, b, lead in led_paragraphs(lines, *span)]
    for exact in (True, False):
        got = [(a, b) for a, b, lead in leads if want and (lead == want if exact else lead.startswith(want))]
        if len(got) == 1:
            return *got[0], exact
    return None


def bullet_read(text: str, match: str, where: str, span: tuple[int, int] | None = None) -> tuple[str, bool]:
    """`match`'s read (`_first_read`), bar one naming a paragraph by its bold lead: that paragraph,
    then the other lines holding the phrase, where they would have been a refusal's list or a
    passing mention would have answered instead."""
    span = span or (0, len(text.splitlines()))
    got, err = _first_read(text, match, where, span)
    if (lead := lead_paragraph(text, match, span)) is None:
        return got, err
    a, b, exact = lead
    lines = text.splitlines()
    if not err and (not exact or lines[a] in got.splitlines() or any(
            bold_lead(lines, *h).lower() == _squash(match).rstrip(LEAD_END) for h in find_bullets(text, match))):
        return got, err
    body = _at(where, heading_above(lines, a), a) + "\n" + "\n".join(lines[a:b])
    others = [i for lo, hi in ((span[0], a), (b, span[1])) for i, _ in _matched(lines, lo, hi, match, [])]
    if others:
        body += f"\n\nAlso held by {len(others)} other line{'s' * (len(others) != 1)}:\n" + "\n".join(
            f"- line {i + 1}: {_near(lines[i].strip(), match, 120)}" for i in others[:SHOWN])
        body += f"\n- … {len(others) - SHOWN} more" if len(others) > SHOWN else ""
    return (body, False) if len(body.encode("utf-8")) <= CAP else (got, err)


def _first_read(text: str, match: str, where: str, span: tuple[int, int]) -> tuple[str, bool]:
    """The one top-level bullet (with its sub-bullets) holding `match`, within the lines
    `span`; with several, the one whose first line has it, if just one does. None: a table row, then a
    paragraph."""
    lo, hi = span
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
    several, each one's heading and first words; with none, that it is nowhere there. A `LONG`
    one (a source file's data array) gives only what is around the match (`_around`)."""
    lines, (lo, hi) = text.splitlines(), span
    want = _squash(match)
    hits = [(a, b) for a, b in paragraphs(lines, lo, hi) if want and want in _squash(" ".join(lines[a:b]))]
    if not hits:
        return f"{match!r} is nowhere in {where}", True
    if any(_size(lines, a, b) > LONG for a, b in hits):
        return _around(text, lines, hits, match, where, span)
    if len(hits) > 1 and (got := several(text, hits, match, where, "paragraphs")):
        return got
    if len(hits) > 1:
        shown = "\n".join(f"- line {a + 1} ({heading_above(lines, a) or 'top'}): "
                          f"{_cut(' '.join(lines[a].split()), 100)}" for a, _ in hits[:SHOWN])
        more = f"\n- … {len(hits) - SHOWN} more" if len(hits) > SHOWN else ""
        return (f"{len(hits)} paragraphs in {where} hold {match!r}: give a longer piece of one, or a "
                f"`section`\n{shown}{more}"), True
    a, b = hits[0]
    head = heading_above(lines, a) if not HEADING_RE.match(lines[a]) else None
    return _at(where, head, a) + "\n" + "\n".join(lines[a:b]), False


# ------------------------------------------------- a match in a long paragraph
def _size(lines: list[str], a: int, b: int) -> int:
    return sum(len(ln.encode("utf-8")) + 1 for ln in lines[a:b])


def _phrase(match: str) -> re.Pattern:
    return re.compile(r"\s+".join(re.escape(w) for w in match.split()), re.I)


def _matched(lines: list[str], a: int, b: int, match: str, none: list | None = None) -> list[tuple[int, int]]:
    """(first, last) line of each place in `lines[a:b]` holding `match` (it may cross lines);
    with none, `none` if given, else its first line."""
    body, out = "\n".join(lines[a:b]), {}
    for m in _phrase(match).finditer(body):
        first = a + body.count("\n", 0, m.start())
        out.setdefault(first, first + m[0].count("\n"))
    return list(out.items()) or ([(a, a)] if none is None else none)


def _indent(line: str) -> int:
    line = line.expandtabs(4)
    return len(line) - len(line.lstrip())


def _block_from(lines: list[str], start: int, hi: int) -> tuple[int, int]:
    """The block line `start` opens: the deeper lines under it, and the line closing it."""
    end, own = start + 1, _indent(lines[start])
    for j in range(start + 1, hi):
        if not lines[j].strip():
            continue
        if _indent(lines[j]) <= own:
            if _indent(lines[j]) == own and lines[j].lstrip()[0] in ")]}":
                end = j + 1
                if lines[j].lstrip()[0] == ")" and lines[j].rstrip()[-1] in "{:":
                    continue                # a signature over several lines: its body follows
            break
        end = j + 1
    return start, end


def _blocks(lines: list[str], i: int, lo: int, hi: int):
    """The blocks holding line `i`, innermost first, by indentation: the one it opens, then
    each around it."""
    below = next((j for j in range(i + 1, hi) if lines[j].strip()), None)
    if below is not None and _indent(lines[below]) > _indent(lines[i]):
        yield _block_from(lines, i, hi)
    at = i
    while (up := next((j for j in range(at - 1, lo - 1, -1)
                       if lines[j].strip() and _indent(lines[j]) < _indent(lines[at])), None)) is not None:
        if lines[up].lstrip()[0] == ")":        # the end of a signature: start at its first line
            up = next((j for j in range(up - 1, lo - 1, -1)
                       if lines[j].strip() and _indent(lines[j]) <= _indent(lines[up])), up)
        yield _block_from(lines, up, hi)
        at = up


def _place(lines: list[str], hit: tuple[int, int], para: tuple[int, int], span: tuple[int, int]) -> tuple[int, int]:
    """The lines to show for one match: its paragraph when short; else the innermost block
    holding it that fits a read (a tiny one widened); else the paragraph when that fits; else
    a window of lines around it, as many as fit."""
    if _size(lines, *para) <= LONG:
        return para
    first, last = hit
    best = None
    for a, b in _blocks(lines, first, *span):
        if b <= last:
            continue
        if _size(lines, a, b) > (CAP - 500 if best is None else LONG):
            break
        best = (a, b)
        if b - a >= SMALL_BLOCK:
            break
    if best:
        return best
    if _size(lines, *para) <= CAP - 500:
        return para
    a, b = first, last + 1
    for _ in range(WINDOW):
        if a > para[0] and _size(lines, a - 1, b) <= LONG:
            a -= 1
        if b < para[1] and _size(lines, a, b + 1) <= LONG:
            b += 1
    return a, b


def _near(line: str, match: str, width: int) -> str:
    """`line`, cut to `width` characters around `match` when longer."""
    if len(line) <= width:
        return line
    m = _phrase(match).search(line)
    start = max(0, (m.start() if m else 0) - width // 3)
    return ("…" if start else "") + line[start:start + width] + ("…" if start + width < len(line) else "")


def _around(text: str, lines: list[str], paras: list[tuple[int, int]], match: str, where: str,
            span: tuple[int, int]) -> tuple[str, bool]:
    """A read of `match` where a paragraph holding it is long: what is around each match
    (`_place`), its lines numbered in the heading, and how to see more. Many: each
    matched line, listed."""
    found = [(hit, p) for p in paras for hit in _matched(lines, *p, match)]
    places: list[tuple[int, int, int]] = []         # start, end, the first line matched in it
    for hit, p in found:
        a, b = _place(lines, hit, p, span)
        if any(x <= a and b <= y for x, y, _ in places):
            continue
        places = [q for q in places if not (a <= q[0] and q[1] <= b)] + [(a, b, hit[0])]
    if len(places) > FEW or (len(places) > 1 and sum(_size(lines, a, b) for a, b, _ in places) > CAP - 500):
        shown = "\n".join(f"- line {h[0] + 1}: {_near(lines[h[0]].strip(), match, 120)}" for h, _ in found[:SHOWN])
        more = f"\n- … {len(found) - SHOWN} more" if len(found) > SHOWN else ""
        return f"{len(found)} places in {where} hold {match!r}: give a longer piece of one\n{shown}{more}", True
    from .planner_read import parts         # imports this module
    ends, at = [], 0
    for piece in parts(text):
        at += piece.count("\n")
        ends.append(at)
    out = []
    for a, b, hit in places:
        body = "\n".join(lines[a:b])
        if len(body.encode("utf-8")) > CAP - 500:       # one huge line
            body = _near(lines[hit], match, LONG)
        part = next((n for n, end in enumerate(ends, 1) if hit < end), len(ends))
        out.append(f"({where.split(' › ', 1)[0]}, lines {a + 1}-{b} of {len(lines)}, the match on line {hit + 1}; "
                   f"wider: `part={part}` without `match` or `section`)\n{body}")
    return "\n\n".join(out), False


# ------------------------------------------------- a long page's first read
OPENING = 600               # bytes of its text an outline opens with
HEADS_MAX, LEADS_MAX = 2500, 1500       # bytes of headings, of bold leads, an outline lists
LEAD_CHARS = 60


def _leads(lines: list[str], lo: int, hi: int) -> str:
    """The bold leads of the paragraphs in `lines[lo:hi]` (of its top-level bullets when no
    paragraph has one), each cut at a word so `match` still finds it."""
    found = [lead for _, _, lead in led_paragraphs(lines, lo, hi)]
    found = found or [bold_lead(lines, lo + a, lo + b) for a, b in bullets("\n".join(lines[lo:hi]))]
    cut = [s if len(s) <= LEAD_CHARS else s[:LEAD_CHARS + 1].rsplit(" ", 1)[0] for s in found if s]
    return _fitting(cut, " | ", LEADS_MAX)


def _fitting(items: list[str], sep: str, most: int) -> str:
    """`items` joined while they fit `most` bytes, then how many more."""
    out, size = [], 0
    for it in items:
        size += len((it + sep).encode("utf-8"))
        if size > most and out:
            return sep.join([*out, f"… {len(items) - len(out)} more"])
        out.append(it)
    return sep.join(out)


def page_outline(text: str, label: str, markdown: bool) -> str:
    """A long page's first read: its size, its `## ` headings with sizes, the bold leads of a
    section holding most of it (of the page, with no headings), its opening lines and how to read on."""
    from .planner_read import parts         # imports this module
    lines, size = text.splitlines(), len(text.encode("utf-8"))
    out = [f"{label}: {size} bytes, {len(lines)} lines; its outline."]
    if markdown:
        found = sections(text)
        out += ["", "Sections:", _fitting([f"- {h} ({_size(lines, a, b)} bytes)" for h, a, b in found], "\n", HEADS_MAX)
                ] if found else []
        name, a, b = max(found, key=lambda s: _size(lines, *s[1:]), default=("the page", 0, len(lines)))
        if _size(lines, a, b) * 2 > size and (leads := _leads(lines, a, b)):
            out += ["", f"Bold leads in {f'*{name}*' if found else name}: {leads}"]
    opening = re.sub(r"(\n+#{1,6} [^\n]*)+$", "", parts(text, OPENING)[0].rstrip())     # not a lone heading
    how = ("`fields`, `records` or `match` its records" if label.lower().endswith(".json") else
           "`match` = a lead or phrase: its paragraph; `section` = a heading" if markdown else
           "`match` = a phrase: the block around it")
    return "\n".join([*out, "", "Opens:", opening, "", f"[read on: {how}; `section=\"all\"` or `part=1`: the text]"])
