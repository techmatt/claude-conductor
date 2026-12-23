"""Prompt parts a report must account for, so a part never built nor mentioned shows without
the planner reading for it. Every top-level numbered part of the item's prompt and every
amendment gets a report line, `<n>: done | partly | not done — <why>` (`A<id>: …` for an
amendment); a missing one is a `parts:` part of the finish's `warnings` (docs/reports.md, *Parts*; warnings.md)."""

from __future__ import annotations

import re

KIND = "parts"
# A top-level numbered line: `1. …`, `2) …`, `**3.** …`; indented lines are sub-lists.
PART_RE = re.compile(r"^\**(\d{1,2})[.)]\**\s+\S")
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
    """The numbers of the body's top-level numbered parts, outside code fences; [] unless
    there are at least two and they start at 1 (a single `1.` is no list of parts). A list
    under a *Done when* heading is what finishing means, not parts, unless it is the only one."""
    nums, bars, fenced, done_when = [], [], False, 0     # done_when: its heading's level; 7 for a label
    for line in body.splitlines():
        if FENCE_RE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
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


def accounted(report: str, n: int) -> bool:
    """Does the report have a `<n>: <status>` line (`Part n`, `**n.**`, a table cell, a heading)?"""
    return _line(report, rf"(?:part\s*)?{n}")


def amend_accounted(report: str, aid: int) -> bool:
    """`A<id>: …`, `A#<id>: …`, `amendment #<id>: …`, `#<id>: …`, or a heading naming one."""
    return _line(report, rf"(?:A\s*#?|amendment\s*#?|#){aid}")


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
