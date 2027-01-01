"""`read` `repo`'s search (docs/read-repo.md, *Search*): every line of a repo's tracked text
files under a folder (or one file) holding a phrase, as `path:line: text`, so the planner
finds where a rule lives in one call and then reads the paragraph it wants. `line_search` is
`data`'s: the lines of one file, JSON lines by chosen `fields`, picked by `where`."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import globs
from .planner_json import _cell, _dig, _has
from .planner_paging import CAP

HITS = 40                   # lines a search shows; past it, the count and the files
LINE_CHARS = 160            # a long line is cut around its hit
DATA_CHARS = 300            # the same, for a line of a data file (a log's snapshot)
FILE_BYTES = 2_000_000      # a larger tracked file is skipped (generated data, not prose)


def _trim(line: str, at: int, width: int, most: int = LINE_CHARS) -> str:
    """`line` squashed to `most`, keeping the hit (at `at`, `width` long) in view."""
    line = line.strip()
    if len(line) <= most:
        return line
    start = max(0, min(at - most // 3, len(line) - most))
    cut = line[start:start + most]
    return ("…" if start else "") + cut + ("…" if start + most < len(line) else "")


def _record(line: str) -> dict | None:
    """A JSON line's object; None for any other line."""
    try:
        rec = json.loads(line)
    except ValueError:
        return None
    return rec if isinstance(rec, dict) else None


WHERE_FORM = '`where` is `field=value` or `field=low..high` (numbers, either end may be left out), joined by commas: ' \
             '`where="kind=snapshot, run=4, day=860..5150"`; a value holding a comma or `..` goes in double quotes'
NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")


def _number(s: str) -> int | float | None:
    """The number a condition writes, None for any other text. A whole one stays exact."""
    if not NUMBER.fullmatch(s):
        return None
    return int(s) if s.lstrip("+-").isdigit() else float(s)


def conditions(where: str) -> list[tuple[str, str, object]] | str:
    """`where` as (the condition as written, its field, its test of a value), or why it isn't one."""
    out = []
    for cond in (c.strip() for c in re.findall(r'(?:"[^"]*"|[^,"]|")+', where)):
        if not cond:
            continue
        field, eq, value = (x.strip() for x in cond.partition("="))
        if not eq or not value or not re.fullmatch(r'[^<>!="]*[^<>!="\s]', field):
            return f"{cond!r} is no condition: {WHERE_FORM}"
        quoted = len(value) > 1 and value[0] == value[-1] == '"'
        if quoted:
            value = value[1:-1]
        if ".." in value and not quoted:
            ends = [x.strip() for x in value.split("..", 1)]
            low, high = (_number(x) for x in ends)
            if not any(ends) or any(x and n is None for x, n in zip(ends, (low, high))):
                return f"{cond!r} is no range of numbers: {WHERE_FORM}"
            if low is not None and high is not None and low > high:
                return f"{cond!r} is an empty range: the low end goes first"
            out.append((cond, field, lambda v, low=low, high=high: type(v) in (int, float)
                        and (low is None or v >= low) and (high is None or v <= high)))
        else:
            number = None if quoted else _number(value)
            out.append((cond, field, lambda v, value=value, number=number: number is not None and type(v) in (int, float)
                        and v == number or (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)) == value))
    return out


def _nothing(label: str, count: int, recs: list[dict], tests: list, match: str) -> str:
    """Why no line passed: how many are left after each condition in turn, to the one that leaves none."""
    left, steps = recs, []
    for cond, field, test in tests:
        has = [rec for rec in left if _has(rec, field)]
        kept = [rec for rec in has if test(_dig(rec, field))]
        steps.append(f"{cond} leaves {len(kept) or 'none'}")
        if not kept:
            if not has:
                there = sorted({k for rec in left for k in rec})
                steps[-1] += f" (no line {'left ' if len(steps) > 1 else ''}has {field}; their keys: {', '.join(there)})"
            break
        left = kept
    else:
        steps.append(f"none of those holds {match!r}")
    return f"no line of {label} passes `where` ({count} searched, {len(recs)} JSON objects): " + ", then ".join(steps)


def _spaced(rows: list, k: int) -> list:
    """`k` of `rows` (2 or more) evenly over them all, the first and the last included."""
    return [rows[round(i * (len(rows) - 1) / (k - 1))] for i in range(k)]


def line_search(text: str, label: str, match: str, fields: str = "", where: str = "",
                spread: bool = False) -> tuple[str, bool]:
    """Every line of `text` holding `match`, case and spacing free, by number, a long one cut around
    it. `fields`: of a JSON line only those keys (dotted for nested), a row a line, blank where it
    lacks one; a line that is no JSON object keeps its text. `where` (`conditions`): only JSON lines
    passing every one, `match` then optional. `spread`: when more lines match than one part shows, as many
    as fit, evenly over all of them, instead of the first `HITS`."""
    want = " ".join(match.split()).lower()
    tests = conditions(where)
    if isinstance(tests, str):
        return tests, True
    if not want and not tests:
        return "a search needs `match`: the phrase to find (or, for JSON lines, `where`)", True
    lines = text.split("\n")            # not splitlines: a JSON string may hold U+2028
    hits, objs = [], []
    for n, line in enumerate(lines, 1):
        if tests:
            if (rec := _record(line)) is None:
                continue
            objs.append(rec)
            if not all(_has(rec, f) and test(_dig(rec, f)) for _, f, test in tests):
                continue
        flat = " ".join(line.split())
        if (at := flat.lower().find(want)) >= 0:
            hits.append((n, line, _trim(flat, at, len(want), DATA_CHARS)))
    count = len(lines) - (not lines[-1])
    if tests and not objs:
        return f"no line of {label} is a JSON object ({count} searched): `where` reads JSON lines; search by `match`", True
    if not hits:
        return (_nothing(label, count, objs, tests, match) if tests else
                f"no line of {label} holds {match!r} ({count} searched)"), True
    said = " and ".join([f"pass {', '.join(c for c, _, _ in tests)}"] * bool(tests) + [f"hold {match!r}"] * bool(want))
    lead, head = f"{len(hits)} of {count} lines in {label} {said}", []
    keys = [f.strip() for f in fields.split(",") if f.strip()]
    if keys:
        hits = [(n, _record(line), shown) for n, line, shown in hits]
        objects = [rec for _, rec, _ in hits if rec is not None]
        if not objects:
            return (f"{lead}, none a JSON object: `fields` reads JSON lines (one object a line); "
                    "search without it"), True
        if missing := [k for k in keys if not any(_has(rec, k) for rec in objects)]:
            there = sorted({k for rec in objects for k in rec})
            head.append(f"no line found has {', '.join(missing)}; their keys: {', '.join(there)}")
        head.append(" | ".join(["line", *keys]))
    if not spread:
        narrow = "narrow `where`" if tests else "lengthen `match`"
        note = (f" (the first {HITS} shown: {narrow}, or `spread=true` for rows evenly over all {len(hits)})"
                if len(hits) > HITS else "")
        return "\n".join([f"{lead}{note}:", *head, *(_row(hit, keys) for hit in hits[:HITS])]), False
    k = min(HITS, len(hits))
    while True:
        rows = hits if k == len(hits) else _spaced(hits, k)
        note = (f" ({k} shown, evenly spread, about 1 in {(len(hits) - 1) / (k - 1):.3g}, the first and last included)"
                if k < len(hits) else "")
        got = "\n".join([f"{lead}{note}:", *head, *(_row(hit, keys) for hit in rows)])
        if k <= 2 or len(got.encode("utf-8")) <= CAP:
            return got, False
        k -= 1


def _row(hit: tuple, keys: list[str]) -> str:
    """A found line as text, or with `keys` (its second part then the line's object) as their cells."""
    n, rec, shown = hit
    if not keys:
        return f"{n}: {shown}"
    cells = [_trim(" ".join(_cell(rec, k).split()), 0, 0, DATA_CHARS) if _has(rec, k) else "" for k in keys
             ] if rec is not None else [shown]
    return " | ".join([str(n), *cells]).rstrip()


def search(root: Path, label: str, files: list[str], match: str,
           skip: tuple[str, ...] = (), left_out: list[str] = ()) -> tuple[str, bool]:
    """Every line of `files` (tracked paths under `root`) holding `match`, case and spacing
    free; images (`skip` endings), binaries, non-UTF-8 and huge files are passed over. Hits in a
    file a `left_out` glob covers (the repo's `search_skip`) are only counted."""
    want = " ".join(match.split()).lower()
    if not want:
        return "a search needs `match`: the phrase to find", True
    hits, seen, searched, out = [], set(), 0, {}
    for rel in sorted(files):
        if rel.lower().endswith(skip):
            continue
        try:
            path = root / rel
            if path.stat().st_size > FILE_BYTES:
                continue
            data = path.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8000]:
            continue
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            continue
        quiet = any(globs.matches(rel, g) for g in left_out)
        searched += not quiet
        for n, line in enumerate(text.splitlines(), 1):
            flat = " ".join(line.split())
            if quiet:
                if want in flat.lower():
                    out[rel] = out.get(rel, 0) + 1
                continue
            if (at := flat.lower().find(want)) >= 0:
                hits.append(f"{rel}:{n}: {_trim(flat, at, len(want))}")
                seen.add(rel)
    less = (f"Left out by `search_skip`: {sum(out.values())} lines in "
            + ", ".join(f"{f} ({n})" for f, n in out.items()) + " (name a file to search it).") if out else ""
    if not hits:
        return f"{match!r} is in no tracked text file under {label} ({searched} searched)" + (f". {less}" if less else ""), True
    head = f"{len(hits)} lines in {len(seen)} files under {label} hold {match!r} ({searched} searched)"
    more = []
    if len(hits) > HITS:
        rest = sorted({h.split(":", 1)[0] for h in hits[HITS:]})
        more = [f"… {len(hits) - HITS} more, in: {', '.join(rest[:20])}{' …' if len(rest) > 20 else ''}"
                " (narrow `name` to a folder, or lengthen `match`)"]
    tail = "Read one with `match` and its file as `name`, or a `section`."
    return "\n".join([head + ":", *hits[:HITS], *more, *([less] if less else []), "", tail]), False
