"""`edit_state`'s text work for the planner's MCP server (`planner_mcp`, docs/mcp.md): an
edit widened to whole lines, a `## ` section or a top-level bullet found by name, a missed
edit's nearest lines, and whether edits go to the daemon as edit blocks or a whole file."""

from __future__ import annotations

import json
from difflib import SequenceMatcher

from . import planner_read as rd
from . import request

NEAR = 4                    # lines either side of a missed edit's best match
GUARDED = ("state.md", "paged.md", "habits.md")     # a `content` write may not halve these unflagged
SHRINK_FLOOR = 0.5


class Refused(Exception):
    """A write not made: the text says why (and the accepted form where there is one)."""


OP_FORMS = {"edits": '[{"old": "…", "new": "…"}]', "sections": '[{"op": "move", "section": "…", "to": "…"}]',
            "bullets": '[{"op": "delete", "match": "…"}]'}


def op_list(a: dict, key: str) -> list:
    """`edit_state`'s `edits`, `sections` or `bullets` as a list of objects. A chat whose tool list
    predates the field sends it as a JSON string (helium s21, #5790: a traceback): decoded;
    any other shape is refused with the accepted form."""
    value = a.get(key) or []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = None
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise Refused(f"`{key}` is a list of objects, like {OP_FORMS[key]}; nothing was written")
    return value


def shrink_guard(rel: str, current: str | None, new: str, flagged) -> None:
    """Refuse a `content` write that would leave state.md, paged.md or habits.md under half
    its size, unless `shrink: true` (166: helium-hustle session 23 sent paged.md a
    placeholder string as its whole content; only the client's own check stopped it)."""
    if flagged is True or rel not in GUARDED or not current:
        return
    old, size = len(current.encode()), len(new.encode())
    if size < old * SHRINK_FLOOR:
        raise Refused(f"{rel}: `content` would shrink it from {old:,} to {size:,} bytes (under half); nothing "
                      "written. To trim, use `sections` or `bullets`; if the whole-file shrink is intended, "
                      "send the same `content` with `shrink: true`.")


def blocks_or_whole(rel: str, text: str, edits: list[tuple[str, str]], final: str,
                    whole: dict[str, str]) -> tuple[dict, dict]:
    """(pairs, whole) for a request: `edits` as edit blocks if they turn `text` into `final`
    applied as the daemon applies them, else `final` as the whole file."""
    try:
        ok = (all(o.endswith("\n") for p in edits for o in p if o)
              and request.apply_edits(text, rel, edits) == final)
    except request.RequestError:
        ok = False
    if not ok:
        return {}, {**whole, rel: final}
    return {rel: edits}, whole


def bullet_edits(rel: str, text: str, ops: list) -> tuple[dict, dict, str]:
    """`bullets` of `edit_state`, in order (163: state.md only grew inside a session, since
    dropping an entry meant retyping it, 3.2 KB once): {op: delete | replace, match: a phrase
    in one top-level bullet's first line (case and spacing free), section: a `## ` heading to
    look under, body: a replace's new bullet}. The bullet goes with its sub-bullets. None or
    several matching refuses, naming them; nothing is written."""
    edits, cur, said = [], text, []
    for n, op in enumerate(ops, 1):
        kind, match = str(op.get("op") or "").lower(), " ".join(str(op.get("match") or "").split())
        if kind not in ("delete", "replace"):
            raise Refused(f"bullet op {n}: `op` is delete or replace, not {kind!r}")
        if not match:
            raise Refused(f"bullet op {n}: give `match`, a phrase in the bullet's first line")
        lines, where = cur.splitlines(keepends=True), rel
        lo, hi = 0, len(lines)
        if sec := str(op.get("section") or "").strip():
            _, head = find_section(cur, sec, rel, n)
            lo, hi = next((a, b) for h, a, b in rd.sections(cur) if h == head)
            where = f"{rel} › {head}"
        hits = [(a, b) for a, b in rd.find_bullets(cur, match, first_line=True) if lo <= a < hi]
        hits = rd.by_lead(cur, hits, match)
        if len(hits) != 1:
            raise Refused(f"bullet op {n}: {rd.bullet_misses(cur, hits, match, where)}; nothing was written")
        a, b = hits[0]
        old = "".join(lines[a:b])
        old = old if old.endswith("\n") else old + "\n"
        if kind == "replace":
            if not (body := (op.get("body") or "").replace("\r\n", "\n").strip("\n")):
                raise Refused(f"bullet op {n}: a replace needs `body`, the new bullet (to drop it: delete)")
            new = body + "\n"
        else:
            new = ""
        said.append(f"{'drop' if kind == 'delete' else 'rewrite'} bullet {rd._cut(lines[a].strip(), 50)!r}")
        edits.append((old, new))
        cur = "".join(lines[:a]) + new + "".join(lines[b:])
        cur = cur if cur.endswith("\n") or not cur else cur + "\n"
    pairs, whole = blocks_or_whole(rel, text, edits, cur, {})
    return pairs, whole, "; ".join(said)


def append_edits(rel: str, text: str, body: str, section: str = "") -> tuple[dict, dict, str]:
    """`append` of `edit_state` (165: one bullet added to paged.md cost a 5k-token read for an
    anchor line): `body` after the last line of the file, or of the `## ` section `section`
    names, with no anchor typed. A bullet after a bullet goes straight under it, anything else
    after a blank line. The edit's old side is found here: the section whole, or the file's
    last lines until they occur once."""
    if not (body := body.replace("\r\n", "\n").strip("\n")):
        raise Refused("`append` needs text")
    lines = text.splitlines(keepends=True)
    if section.strip():
        _, head = find_section(text, section, rel, 1)
        lo, hi = next((a, b) for h, a, b in rd.sections(text) if h == head)
        where = f"*{head}*"
    else:
        lo, hi, where = 0, len(lines), rel
    end = hi
    while end > lo and not lines[end - 1].strip():
        end -= 1
    if end == lo:                                   # an empty file: the text is the file
        final = body + "\n"
        return *blocks_or_whole(rel, text, [], final, {rel: final}), f"append to {where}"
    start = end - 1
    while start > lo and text.count("".join(lines[start:end])) != 1:
        start -= 1
    old = "".join(lines[start:end])
    old = old if old.endswith("\n") else old + "\n"
    last = lines[end - 1]
    tight = bool(rd.BULLET_RE.match(body)) and (bool(rd.BULLET_RE.match(last)) or last[:1] in (" ", "\t"))
    new = old + ("" if tight and end - 1 > lo else "\n") + body + "\n"
    final = "".join(lines[:start]) + new + "".join(lines[end:])
    pairs, whole = blocks_or_whole(rel, text, [(old, new)], final, {})
    return pairs, whole, f"append to {where}"


def find_section(text: str, name: str, rel: str, n: int) -> tuple[str, str]:
    """The `## ` section of `text` whose heading is `name` (else starts with it; case and `*`
    ignored), as (its text from the heading to the next `## `, its heading); refused naming
    the sections there are when none or several match."""
    want = name.strip().lstrip("#").strip().strip("*").strip().lower()    # `## Paged` or `Paged` (142)
    lines = text.splitlines(keepends=True)
    found = rd.sections(text)
    heads = [h for h, _, _ in found]
    exact = [s for s in found if s[0].strip("*").strip().lower() == want]
    hits = exact or [s for s in found if want and s[0].strip("*").strip().lower().startswith(want)]
    if len(hits) != 1:
        why = f"{len(hits)} sections start {name!r}" if hits else f"no `## ` section {name!r}"
        raise Refused(f"section op {n}: {why} in {rel}; nothing was written. Its sections: "
                      + ("; ".join(heads) or "none"))
    head, a, b = hits[0]
    return "".join(lines[a:b]), head


def widen(text: str, old: str, new: str) -> tuple[str, str]:
    """An `edit_state` (old, new) as whole lines of `text`, as the request's edit blocks take
    them: `old` as given when its lines occur once, else a substring that occurs once, widened
    to the lines around it (143: state.md lines run to 2 KB, and a few words cost the line
    typed twice). Refused when it occurs no time or several. A piece is replaced alone, the
    rest of its line kept (144: fractals' empty `new` on a line's start left the line's tail
    behind, accepted): so an empty `new` for a piece short of whole lines is refused,
    showing the line(s) to send whole instead."""
    o, n = _lines(old), _lines(new)
    raw, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
    if not raw.strip():
        raise Refused("its `old` is empty")
    if text.count(o) == 1:
        return o, n
    count = text.count(raw)
    if count != 1:
        raise Refused(f"its old text occurs {count} times: give a longer piece of it" if count
                      else "its old text is not in the file now")
    i = text.index(raw)
    start, end = text.rfind("\n", 0, i) + 1, text.find("\n", i + len(raw))
    end = len(text) if end < 0 else end + 1
    whole, rest = text[start:end], text[start:i] + text[i + len(raw):end]
    if not new.strip() and rest.strip():
        raise Refused(f"an empty `new` replaces only its piece, which would leave {rest.strip()[:80]!r} of the "
                      "line behind; to drop the line, send it whole as `old` (it is, now): "
                      f"{whole.rstrip(chr(10))}")
    return whole, text[start:i] + new + text[i + len(raw):end]


def _lines(text: str) -> str:
    """Whole lines, as the request's edit blocks take them: an empty side stays empty."""
    text = text.replace("\r\n", "\n")
    return text if not text or text.endswith("\n") else text + "\n"


def _marker(text: str) -> bool:
    return any(ln.startswith(("<<<<<<< ", request.EDIT_CLOSE)) or ln == request.EDIT_MID for ln in text.splitlines())


def near(text: str, old: str) -> str:
    """The file's lines around the line most like `old`'s first line, numbered."""
    lines = text.splitlines()
    first = next((ln for ln in old.splitlines() if ln.strip()), "")
    if not lines:
        return "(the file is empty)"
    best = max(range(len(lines)), key=lambda i: SequenceMatcher(None, lines[i], first).ratio())
    lo, hi = max(0, best - NEAR), min(len(lines), best + NEAR + 1 + max(0, len(old.splitlines()) - 1))
    return "\n".join(f"{i + 1:>4}| {lines[i]}" for i in range(lo, hi))


def insert_under(text: str, heading: str, line: str) -> str:
    """`line` at the end of `heading`'s section (the heading added at the end when missing)."""
    lines = text.splitlines()
    if heading not in lines:
        return text.rstrip("\n") + f"\n\n{heading}\n\n{line}\n"
    i = lines.index(heading) + 1
    end = next((j for j in range(i, len(lines)) if lines[j].startswith("## ")), len(lines))
    while end > i and not lines[end - 1].strip():
        end -= 1
    lines.insert(end, line)
    if end == i:                            # an empty section: a blank line after the heading
        lines.insert(i, "")
    return "\n".join(lines) + "\n"
