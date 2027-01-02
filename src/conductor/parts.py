"""Prompt parts a report must account for, so a part never built nor mentioned shows without
the planner reading for it. Every numbered part of the item's prompt (its numbered headings,
else its top-level numbered lines) and every amendment gets a report line, `<n>: done | partly |
not done — <why>` (`A<id>: …` for an amendment); a missing one is a `parts:` part of the finish's
`warnings`. A line without the status word still answers; only the executor is told, as it
writes the report (`note`; docs/reports.md, *Parts*; warnings.md)."""

from __future__ import annotations

import re

KIND = "parts"
# A top-level numbered line: `1. …`, `2) …`, `**3.** …`; indented lines are sub-lists.
PART_RE = re.compile(r"^\**(\d{1,2})[.)]\**\s+\S")
# A numbered heading: `## 1. …`, `## Part 2: …`
HEAD_PART_RE = re.compile(r"^(#{1,6})\s+\**(?:part\s+)?(\d{1,2})[.):]\**\s+\S", re.IGNORECASE)
FENCE_RE = re.compile(r"^\s*(```|~~~)")
STATUS = r"(?:done|partly|partially|partial|not\s+done|not\s+built|skipped|dropped)\b"
LEAD = r"^[\s>*\-+|#]*(?:\*\*)?"                    # a bullet, quote, table cell or heading
TITLE = r"(?:\s*[(\[][^)\]\n]{0,120}[)\]])?"        # `A14863 (Blocks display): done`
SEP = r"[\s*`]*[:.)|\-–—][\s*`:.)|\-–—]*"          # `: `, `. `, `.** | `, ` — `, …
HEADING = r"^\s*#{1,6}\s+(?:\*\*)?"
FLAGS = re.IGNORECASE | re.MULTILINE


# `## Done when …`, `**Done when**`, `Done when:`; not a sentence (`Done when: the test passes.`)
DONE_WHEN_RE = re.compile(r"^(?:(#{1,6}\s+)\**done[ -]when\b|\**done[ -]when\b[^.]{0,60}?(?::\**|\*\*:?)\s*$)",
                          re.IGNORECASE)
# What ends it: a heading, or a bold or `Label:` line of its own
LABEL_RE = re.compile(r"^(?:#{1,6}\s+\S|\*\*[^*\d][^*]*\*\*|[A-Z][^.:|]{0,60}:\s*$)")


def prompt_parts(body: str) -> list[int]:
    """The numbers of the body's parts: its numbered headings where it has them (the highest
    level that lists any), and then no list under them; else its top-level numbered lines."""
    heads: dict[int, list[int]] = {}
    for line in _unfenced(body):
        if m := HEAD_PART_RE.match(line):
            heads.setdefault(len(m.group(1)), []).append(int(m.group(2)))
    return next((found for level in sorted(heads) if (found := _list(heads[level]))), None) or _line_parts(body)


def _unfenced(body: str):
    """The body's lines outside code fences."""
    fenced = False
    for line in body.splitlines():
        if FENCE_RE.match(line):
            fenced = not fenced
        elif not fenced:
            yield line


def _line_parts(body: str) -> list[int]:
    """The numbers of the body's top-level numbered lines, outside code fences; [] unless
    there are at least two and they start at 1 (a single `1.` is no list of parts). A list
    under a *Done when* heading is what finishing means, not parts, unless it is the only one."""
    nums, bars, done_when = [], [], 0       # done_when: its heading's level; 7 for a label
    for line in _unfenced(body):
        if m := DONE_WHEN_RE.match(line):
            done_when = len(m.group(1).strip()) if m.group(1) else 7
        elif done_when and LABEL_RE.match(line):
            level = len(line) - len(line.lstrip("#")) or 7
            done_when = done_when if level > done_when else 0
        if m := PART_RE.match(line):
            n = int(m.group(1))
            if done_when and not bars and n != 1:
                done_when = 0           # its list starts at 1: this is the parts' own, going on
            (bars if done_when else nums).append(n)
    return _list(nums) or _list(bars)


def _list(nums: list[int]) -> list[int]:
    found = sorted(set(nums))
    return found if len(found) >= 2 and found[0] == 1 else []


def _line(report: str, label: str) -> bool:
    """A `<label>[ (title)]: <status>` line, or a heading naming the label
    (`## A14863 (Blocks display): done`) with a status word on it or opening the
    next non-blank line."""
    if re.search(LEAD + label + TITLE + SEP + STATUS, report, FLAGS):
        return True
    for m in re.finditer(HEADING + label + r"(?!\d)(.*)$", report, FLAGS):
        if re.search(r"\b" + STATUS, m.group(1), re.IGNORECASE):
            return True
        nxt = report[m.end():].lstrip("\r\n \t")
        if re.match(r"[\s>*\-+|]*(?:\*\*)?(?:status\s*:\s*)?" + STATUS, nxt, re.IGNORECASE):
            return True
    return False


def _part(n: int) -> str:
    return rf"(?:part\s*)?{n}"


def _amend(aid: int) -> str:
    return rf"(?:A\s*#?|amendment\s*#?|#){aid}"


def accounted(report: str, n: int) -> bool:
    """Does a line of the report start with part `n`'s id, whatever follows (`2: …`, `2 — …`,
    `Part 2 …`, a heading `## 2. …`)? A plain list item (`2. …`) or a table cell needs the
    status word too: any numbered list or table in the report would stand for the parts."""
    return bool(_line(report, _part(n))
                or re.search(rf"^[\s>*\-+]*{n}{TITLE}[*`]*(?::|\s*[–—]|\s+-\s)(?!\s*\d)", report, FLAGS)
                or re.search(rf"^[\s>*\-+|#]*part\s*{n}(?!\d)", report, FLAGS)
                or re.search(rf"{HEADING}{n}{TITLE}[*`]*[.):](?!\d)", report, FLAGS))


def amend_accounted(report: str, aid: int) -> bool:
    """Does a line start with the amendment's id, whatever follows: `A<id>`, `A#<id>`,
    `amendment #<id>`, `#<id>`, in a bullet, table cell or heading too?"""
    return bool(re.search(rf"^[\s>*\-+|#]*{_amend(aid)}(?!\d)", report, FLAGS))


def missing(body: str, report: str, amendments: list[int]) -> str | None:
    """The `parts:` warning part for what the report leaves unaccounted, or None."""
    parts = [n for n in prompt_parts(body) if not accounted(report, n)]
    amends = [a for a in amendments if not amend_accounted(report, a)]
    if not parts and not amends:
        return None
    what = ([f"prompt part{'s' * (len(parts) > 1)} {', '.join(map(str, parts))}"] if parts else []) + \
           ([f"amendment{'s' * (len(amends) > 1)} {', '.join(f'#{a}' for a in amends)}"] if amends else [])
    return (f"{KIND}: report has no line for {' and '.join(what)} "
            "(one each: done / partly / not done + why)")


def note(body: str, report: str, amendments: list[int]) -> str | None:
    """What the executor hears as it writes the report: each part and amendment with no
    line, or with one that lacks the status word; None when every one has both."""
    owed = [str(n) for n in prompt_parts(body) if not _line(report, _part(n))] + \
           [f"A{a}" for a in amendments if not _line(report, _amend(a))]
    if not owed:
        return None
    return (f"conductor: your report has no status line yet for {', '.join(owed)} (a numbered part of your prompt "
            "by its number, an amendment as `A<id>`). Before you finish, give each a line of its own: "
            f"`{owed[0]}: done — <why>`, or `partly` or `not done`.")
