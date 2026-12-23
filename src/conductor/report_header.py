"""A report's header: the block of `key: value` lines it starts with, read in any order,
and where conductor's stamps go after it (`docs/reports.md`, *Report header*)."""

from __future__ import annotations

import re
from pathlib import Path

from .util import read_text

HEADER_KEYS = ("status", "blocks", "carry")
OPTIONAL_KEYS = ("slow", "friction", "warnings", "partial", "bars", "pick", "resolve", "numbers_only")     # in the header block, any order
TEXT_KEYS = ("slow", "friction", "warnings", "partial", "bars", "resolve", "numbers_only")     # kept as written; `pick` is a path
# `resolve:` is an emergency response's verdict (`daemon_emergency`).
MAX_PICKS = 12                                   # `pick:` lines a header may carry, one per picker
MAX_HEADER_LINES = 40                            # a header block longer than this ends there
STATUSES = ("done", "partial", "red")
# A status value that starts with a valid word, any case, ending at `;` `,` `:` `.` a dash, a space or
# the end, is that word; the rest is a note. Markup around the word is passed over.
STATUS_RE = re.compile(r"^[*`_\s]*(done|partial|red)[*`_]*(?:$|[\s;,:.\-–—]+(.*))$", re.IGNORECASE | re.DOTALL)
# A header block line: `key: value`, the key one word (`**key**:` too). "parked P1: done"
# (two words) or a `# heading` is not one.
KEY_LINE = re.compile(r"^\**([A-Za-z][\w-]*)\**\s*:\s*(.*)$")
HEADER_WARNING_KIND = "header"                   # a finish's `warnings:` part for a header problem


def header_block(lines: list[str]) -> list[int]:
    """Indices of a report's header block: the leading run of `key: value` lines (`KEY_LINE`),
    bare or inside `---`, ending at the first line that is not one (a blank line, a `---`,
    a heading, prose). Blank lines and a `---` before it are skipped. Order-free."""
    out = []
    for n, raw in enumerate(lines):
        s = raw.strip()
        if not s or s == "---":
            if out:
                break
            continue
        if not KEY_LINE.match(s) or len(out) == MAX_HEADER_LINES:
            break
        out.append(n)
    return out


def header_end(lines: list[str]) -> int:
    """Where a stamp goes so it never splits the header block: just after it (0 with none)."""
    block = header_block(lines)
    return block[-1] + 1 if block else 0


def read_header(report: Path) -> tuple[dict | None, str | None]:
    """(header, problem). The header block (`header_block`) is read in any order: `status`, `blocks`,
    `carry`, then `slow:` (what took long), `friction:` (what cost the item time or tokens),
    `warnings:` (what its checks tripped), `partial:` (why each unmet bar is unmet, `matt:`
    leading one that waits on his call: docs/retros.md), `bars:` (a `done`'s unmet soft bars: `bars: 2 of 6
    unmet — d0 88.5 vs ≥90`) and `pick:` lines (a picker
    manifest's path each: `pick` is the first, `picks` all of them), and `numbers_only:` (the function).
    The first of each key counts; other keys (`model:`, `conductor:`) are passed over.

    `problem` is only what makes the item red: no report, no `status:`, or one that is not
    done/partial/red. A valid status with `blocks` or `carry` missing comes back with
    `header["missing"]` (the keys): the item is judged on its status, with a warning."""
    if not report.is_file():
        return None, "no report written"
    lines = read_text(report).splitlines()
    header = {}
    for n in header_block(lines):
        m = KEY_LINE.match(lines[n].strip())
        key = m.group(1).lower()
        if key not in HEADER_KEYS + OPTIONAL_KEYS or (key in header and key != "pick"):
            continue                    # the first of each key counts
        value = m.group(2).strip()
        if key in HEADER_KEYS:
            header[key] = value
            continue
        if key in TEXT_KEYS:
            if value:
                header[key] = value
            continue
        # `pick:` as one path: a line that merely starts "Pick: went with the warmer
        # palette" is the body's.
        value = value.strip("`").strip()
        if value and len(value.split()) == 1 and len(header.setdefault("picks", [])) < MAX_PICKS:
            header.setdefault("pick", value)
            if value not in header["picks"]:
                header["picks"].append(value)
    if header.get("picks") == []:
        del header["picks"]
    if "status" not in header:
        return header or None, "report header missing status"
    m = STATUS_RE.match(header["status"])
    if not m:
        return header, f"report status {header['status']!r} is not done/partial/red"
    if note := (m.group(2) or "").strip():
        header["status_note"] = note        # "done; committed b3fe2e0 on …" is done, the rest a note
    header["status"] = m.group(1).lower()
    if numbers_only(header):
        header = {"blocks": "none", "carry": "none"} | header
    if missing := [k for k in HEADER_KEYS if k not in header]:
        header["missing"] = missing
    return header, None


def numbers_only(header: dict | None) -> bool:
    """A `done` report whose `numbers_only:` line names the repo doc that calls its change that:
    a few lines are the whole report, so no `header:` or prompt-part warning."""
    said = (header or {}).get("numbers_only") or "none"
    return (header or {}).get("status") == "done" and said.strip("`. ").lower() not in ("none", "no", "false", "n/a")


def header_warning(missing: list[str]) -> str:
    """The finish's `warnings:` part for a report whose header lacked `blocks` or `carry`."""
    return (f"{HEADER_WARNING_KIND}: report header missing {', '.join(missing)} "
            "(judged on its status: not a red)")


# The counts `stats` reads for the yield of the safety work (docs/stats.md, *Yield*).
# `findings: N found, M fixed` is a bug hunt's or cleanup's header line (its template asks);
# `Diff review: N found, M fixed, K rejected (why)` is the diff review's body line, read as
# written in practice: `12 found (8 distinct), 7 fixed`, `3 not fixed`; no rejected count is
# found less fixed.
FINDINGS_RE = re.compile(r"^[*_]*findings[*_\s]*:[*_\s]*(\d+)\s+found\W+(\d+)\s+fixed", re.IGNORECASE)
DIFF_REVIEW_RE = re.compile(r"^[-*_>\s]*diff review[*_\s]*:[*_\s]*(.*)", re.IGNORECASE)
COUNT_RE = {k: re.compile(rf"(\d+)\s+(?:\w+\s+){{0,2}}?{w}", re.IGNORECASE)
            for k, w in (("found", "found"), ("fixed", "fixed"), ("rejected", r"(?:rejected|not fixed)"))}


# `friction: <what> ~<N> min[; <another> ~<N> min]` carries what it cost. A loss under
# FRICTION_BAR_MIN minutes or under FRICTION_BAR_SHARE of the item's time reads `none`, so
# routine noise does not count. Lines without minutes read as written.
FRICTION_BAR_MIN = 15
FRICTION_BAR_SHARE = 0.10
FRICTION_COST_RE = re.compile(r"~\s*(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m)\b", re.IGNORECASE)


def friction_minutes(text: str | None) -> tuple[float, bool] | None:
    """(minutes summed over its `;` parts, every part carried minutes), or None when no part
    names a cost (`~20 min`, `~1.5 h`)."""
    if not text:
        return None
    total, every, any_ = 0.0, True, False
    for part in (p for p in text.split(";") if p.strip()):
        if m := FRICTION_COST_RE.search(part):
            total += float(m[1]) * (60 if m[2].lower().startswith("h") else 1)
            any_ = True
        else:
            every = False
    return (total, every) if any_ else None


def judge_friction(text: str | None, item_minutes: float | None) -> dict:
    """A finish's friction fields: `friction` (`none` when every part carries minutes and
    their sum is under the bar, the line kept in `friction_was`), `friction_min` (the sum,
    the executor's own rough estimate) and `friction_over` (over the bar)."""
    got = friction_minutes(text) if text and text.strip().lower().rstrip(".") != "none" else None
    if got is None:
        return {"friction": text}
    total, every = got
    over = total >= FRICTION_BAR_MIN and not (item_minutes and total < FRICTION_BAR_SHARE * item_minutes)
    out = {"friction": text, "friction_min": round(total)}
    if over:
        out["friction_over"] = True
    elif every:
        out |= {"friction": "none", "friction_was": text}
    return out


def counts(report: Path) -> dict:
    """`{"findings": [found, fixed], "diff_review": [found, fixed, rejected]}`, each only when
    the report carries it (the first `findings:` header line; the first `Diff review:` line)."""
    if not report.is_file():
        return {}
    lines = read_text(report).splitlines()
    out: dict = {}
    for n in header_block(lines):
        if m := FINDINGS_RE.match(lines[n].strip()):
            out["findings"] = [int(m[1]), int(m[2])]
            break
    for line in lines:
        if (m := DIFF_REVIEW_RE.match(line)) and (found := COUNT_RE["found"].search(m[1])) \
                and (fixed := COUNT_RE["fixed"].search(m[1].replace("not fixed", "not_fixed"))):
            n, k = int(found[1]), int(fixed[1])
            rej = COUNT_RE["rejected"].search(m[1])
            out["diff_review"] = [n, k, int(rej[1]) if rej else max(0, n - k)]
            break
    return out
