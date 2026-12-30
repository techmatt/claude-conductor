"""`read` `repo`'s search (docs/read-repo.md, *Search*): every line of a repo's tracked text
files under a folder (or one file) holding a phrase, as `path:line: text`, so the planner
finds where a rule lives in one call and then reads the paragraph it wants. `line_search` is
`data`'s: the lines of one file, JSON lines by chosen `fields`."""

from __future__ import annotations

import json
from pathlib import Path

from . import globs
from .planner_json import _cell, _has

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


def line_search(text: str, label: str, match: str, fields: str = "") -> tuple[str, bool]:
    """Every line of `text` holding `match`, case and spacing free, by number, a long one cut around
    it. `fields`: of a JSON line only those keys (dotted for nested), a row a line, blank where it
    lacks one; a line that is no JSON object keeps its text."""
    want = " ".join(match.split()).lower()
    if not want:
        return "a search needs `match`: the phrase to find", True
    lines = text.split("\n")            # not splitlines: a JSON string may hold U+2028
    hits = []
    for n, line in enumerate(lines, 1):
        flat = " ".join(line.split())
        if (at := flat.lower().find(want)) >= 0:
            hits.append((n, line, _trim(flat, at, len(want), DATA_CHARS)))
    count = len(lines) - (not lines[-1])
    if not hits:
        return f"no line of {label} holds {match!r} ({count} searched)", True
    head = [f"{len(hits)} of {count} lines in {label} hold {match!r}"
            + (f" (the first {HITS} shown: lengthen `match`)" if len(hits) > HITS else "") + ":"]
    if not (keys := [f.strip() for f in fields.split(",") if f.strip()]):
        return "\n".join(head + [f"{n}: {shown}" for n, _, shown in hits[:HITS]]), False
    recs = [(n, _record(line), shown) for n, line, shown in hits]
    objects = [rec for _, rec, _ in recs if rec is not None]
    if not objects:
        return (f"{head[0][:-1]}, none a JSON object: `fields` reads JSON lines (one object a line); "
                "search without it"), True
    if missing := [k for k in keys if not any(_has(rec, k) for rec in objects)]:
        there = sorted({k for rec in objects for k in rec})
        head.append(f"no line found has {', '.join(missing)}; their keys: {', '.join(there)}")
    head.append(" | ".join(["line", *keys]))
    for n, rec, shown in recs[:HITS]:
        cells = [_trim(" ".join(_cell(rec, k).split()), 0, 0, DATA_CHARS) if _has(rec, k) else "" for k in keys
                 ] if rec is not None else [shown]
        head.append(" | ".join([str(n), *cells]).rstrip())
    return "\n".join(head), False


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
