"""`read` `repo`'s search (docs/read-repo.md, *Search*): every line of a repo's tracked text
files under a folder (or one file) holding a phrase, as `path:line: text`, so the planner
finds where a rule lives in one call and then reads the paragraph it wants."""

from __future__ import annotations

from pathlib import Path

from . import globs

HITS = 40                   # lines a search shows; past it, the count and the files
LINE_CHARS = 160            # a long line is cut around its hit
FILE_BYTES = 2_000_000      # a larger tracked file is skipped (generated data, not prose)


def _trim(line: str, at: int, width: int) -> str:
    """`line` squashed to `LINE_CHARS`, keeping the hit (at `at`, `width` long) in view."""
    line = line.strip()
    if len(line) <= LINE_CHARS:
        return line
    start = max(0, min(at - LINE_CHARS // 3, len(line) - LINE_CHARS))
    cut = line[start:start + LINE_CHARS]
    return ("…" if start else "") + cut + ("…" if start + LINE_CHARS < len(line) else "")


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
