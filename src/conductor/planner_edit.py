"""`edit_state`'s text work for the planner's MCP server (`planner_mcp`, docs/mcp.md): an
edit widened to whole lines, a `## ` section or a top-level bullet found by name, a missed
edit's nearest lines, several kinds of change in one call, and whether edits go to the daemon
as edit blocks or a whole file."""

from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from os.path import commonprefix

from . import planner_read as rd
from . import request

NEAR = 4                    # lines either side of a missed edit's best match
GUARDED = ("state.md", "paged.md", "habits.md")     # a `content` write may not halve these unflagged
SHRINK_FLOOR = 0.5
MIX_ORDER = ("sections", "bullets", "edits", "append")      # how the kinds of one call apply
MIX_LABEL = {"sections": "section op", "bullets": "bullet op", "edits": "edit"}


class Refused(Exception):
    """A write not made: the text says why (and the accepted form where there is one)."""


class HalfLine(Refused):
    """An empty `new` that would leave half a line: it shows that line, so no lines near it follow."""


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
    its size, unless `shrink: true` (a placeholder sent as the whole content is caught here,
    not left to the client's own check)."""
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


def bullet_op(rel: str, cur: str, op: dict, n: int) -> tuple[int, int, str, str]:
    """One `bullets` operation on `cur`: (start line, end line, the text that replaces them,
    what was done); refused as `bullet_edits` says."""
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
    new = ""
    if kind == "replace":
        if not (body := (op.get("body") or "").replace("\r\n", "\n").strip("\n")):
            raise Refused(f"bullet op {n}: a replace needs `body`, the new bullet (to drop it: delete)")
        new = body + "\n"
    return a, b, new, f"{'drop' if kind == 'delete' else 'rewrite'} bullet {rd._cut(lines[a].strip(), 50)!r}"


def bullet_edits(rel: str, text: str, ops: list) -> tuple[dict, dict, str]:
    """`bullets` of `edit_state`, in order (so dropping an entry never means retyping it):
    {op: delete | replace, match: a phrase in one top-level bullet's first line (case and
    spacing free), section: a `## ` heading to look under, body: a replace's new bullet}. The
    bullet goes with its sub-bullets. None or several matching refuses, naming them; nothing
    is written."""
    edits, cur, said = [], text, []
    for n, op in enumerate(ops, 1):
        a, b, new, did = bullet_op(rel, cur, op, n)
        lines = cur.splitlines(keepends=True)
        old = "".join(lines[a:b])
        old = old if old.endswith("\n") else old + "\n"
        said.append(did)
        edits.append((old, new))
        cur = "".join(lines[:a]) + new + "".join(lines[b:])
        cur = cur if cur.endswith("\n") or not cur else cur + "\n"
    pairs, whole = blocks_or_whole(rel, text, edits, cur, {})
    return pairs, whole, "; ".join(said)


def section_op(rel: str, texts: dict[str, str], whole: dict[str, str], op: dict, n: int, dest) -> tuple[str, str, str]:
    """One `sections` operation on `texts[rel]`, which it changes, as it does a move's
    destination (in `texts` and `whole`): (old text, new text, what was done). `dest(to)`
    checks a move's destination and returns (its path, its text now)."""
    kind, name = str(op.get("op") or "").lower(), str(op.get("section") or "")
    if kind not in ("delete", "move", "replace"):
        raise Refused(f"section op {n}: `op` is delete, move or replace, not {kind!r}")
    old, head = find_section(texts[rel], name, rel, n)
    new, said = "", f"drop *{head}*"
    if kind == "replace":
        body = (op.get("body") or "").replace("\r\n", "\n").strip("\n")
        new = f"## {head}\n\n{body}\n\n" if body else f"## {head}\n\n"
        said = f"rewrite *{head}*"
    elif kind == "move":
        to, now = dest(op.get("to") or "")
        if to == rel:
            raise Refused(f"section op {n}: a move needs another file than {rel}")
        base = texts.get(to, now).rstrip("\n")
        texts[to] = whole[to] = (base + "\n\n" if base else "") + old.rstrip("\n") + "\n"
        said = f"move *{head}* to {to}"
    texts[rel] = texts[rel].replace(old, new, 1)
    return old, new, said


def section_edits(rel: str, text: str, ops: list, dest) -> tuple[dict, dict, str]:
    """`sections` of `edit_state`, in order: {op: delete | move | replace, section: a `## `
    heading's start, to: the file a move appends it to (created if missing), body: a
    replace's new text under the heading}. Returns (edit pairs, whole files, what was done).
    A section not found names those that exist; nothing is written."""
    texts, whole = {rel: text}, {}
    done = [section_op(rel, texts, whole, op, n, dest) for n, op in enumerate(ops, 1)]
    return (*blocks_or_whole(rel, text, [(o, new) for o, new, _ in done], texts[rel], whole),
            "; ".join(said for *_, said in done))


def text_edits(rel: str, text: str, edits: list) -> tuple[dict, dict, str, list[str]]:
    """`edits` of `edit_state`, in order; also the numbers of those whose `old` was a piece of
    a line."""
    out, pieces = [], []
    for n, e in enumerate(edits, 1):
        try:
            old, new = widen_edit(text, e)
        except HalfLine as exc:
            raise Refused(f"edit {n} for {rel}: {exc}\nNothing was written.") from None
        except Refused as exc:
            raise Refused(f"edit {n} for {rel}: {exc}\nNothing was written. The lines of {rel} nearest "
                          f"edit {n}'s old text, now:\n{near(text, str(e.get('old') or ''))}") from None
        out.append((old, new))
        if old != _lines(str(e.get("old") or "")):
            pieces.append(str(n))
        text = text.replace(old, new, 1)
    return {rel: out}, {}, "planner edit", pieces


def append_edits(rel: str, text: str, body: str, section: str = "") -> tuple[dict, dict, str]:
    """`append` of `edit_state` (so an addition costs no read for an anchor line): `body`
    after the last line of the file, or of the `## ` or `### ` section `section` names, with no anchor
    typed. A bullet after a bullet goes straight under it, anything else
    after a blank line. The edit's old side is found here: the section whole, or the file's
    last lines until they occur once."""
    if not (body := body.replace("\r\n", "\n").strip("\n")):
        raise Refused("`append` needs text")
    lines = text.splitlines(keepends=True)
    if section.strip():
        head, lo, hi = append_span(text, section, rel)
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


class _Mix:
    """A file while a call's several kinds of change apply in turn. `origin` holds, per line of
    `cur`, its line in the file as it was, or the (kind, op) that wrote it; `gone`, per line
    of the file as it was, the (kind, op) that changed or removed it."""

    def __init__(self, rel: str, text: str):
        self.rel, self.text = rel, text
        self.cur = text if not text or text.endswith("\n") else text + "\n"
        self.origin: list = list(range(len(self.cur.splitlines())))
        self.gone: dict[int, tuple[str, str]] = {}

    def set(self, cur: str, a: int, b: int, count: int, by: tuple[str, str]) -> None:
        """Lines a..b of the text became `count` lines, written by `by`; the text is `cur`."""
        self.gone.update({i: by for i in self.origin[a:b] if isinstance(i, int)})
        self.origin[a:b] = [by] * count
        self.cur = cur

    def named(self, kind: str, op: dict, text: str) -> set[int]:
        """The lines of `text` that `op` names: its section's heading, its bullet or its `old`.
        What it doesn't find there is left out."""
        found: set[int] = set()
        try:
            if kind != "edits" and (sec := str(op.get("section") or "").strip()):
                if kind == "append":
                    found.add(append_span(text, sec, self.rel)[1])
                else:
                    _, head = find_section(text, sec, self.rel, 1)
                    found.add(next(a for h, a, _ in rd.sections(text) if h == head))
            if kind == "bullets":
                a, b, *_ = bullet_op(self.rel, text, op, 1)
                found.update(range(a, b))
            elif kind == "edits":
                old, _ = widen_edit(text, op)
                a = _line_at(text, text.index(old))
                found.update(range(a, a + len(old.splitlines())))
        except Refused:
            pass
        return found

    def clash(self, kind: str, op: dict) -> str:
        """The op of another kind that changed text `op` names (in the file as it was, or
        in what that op wrote), or ''. An `append` only adds, so only its heading counts."""
        by = [self.gone.get(i) for i in self._solid(self.text, self.named(kind, op, self.text))]
        if kind != "append":
            by += [self.origin[i] for i in self._solid(self.cur, self.named(kind, op, self.cur))]
        return next((b[1] for b in by if isinstance(b, tuple) and b[0] != kind), "")

    @staticmethod
    def _solid(text: str, found: set[int]) -> list[int]:
        lines = text.splitlines()
        return [i for i in sorted(found) if lines[i].strip()]


def _line_at(text: str, i: int) -> int:
    return len((text[:i] + "x").splitlines()) - 1


def mixed_edits(rel: str, text: str, parts: dict[str, list], dest) -> tuple[dict, dict, str, list[str]]:
    """Several kinds of change in one call (`parts`: kind to its operations, an `append` as
    {body, section}), in `MIX_ORDER`, each seeing the result of those before. All or nothing:
    every operation is tried, and one refusal names all that failed. Two kinds that touch
    the same text are refused, never settled by the order."""
    mix = _Mix(rel, text)
    texts, whole = {rel: mix.cur}, {}
    out: list[tuple[str, str]] = []
    said, pieces, failed = [], [], []
    for kind in MIX_ORDER:
        for n, op in enumerate(parts.get(kind) or [], 1):
            label = "append" if kind == "append" else f"{MIX_LABEL[kind]} {n}"
            cur, by = mix.cur, (kind, label)
            if other := mix.clash(kind, op):
                failed.append(f"{label}: it touches text that {other} of this call changes: "
                              "make both changes in one of them, or send this one in a second call")
                continue
            try:
                if kind == "sections":
                    old, new, did = section_op(rel, texts, whole, op, n, dest)
                    a, keep = _line_at(cur, cur.index(old)), 1 if new else 0       # a replace keeps its heading
                    mix.set(texts[rel], a + keep, a + len(old.splitlines()), len(new.splitlines()) - keep, by)
                elif kind == "bullets":
                    a, b, new, did = bullet_op(rel, cur, op, n)
                    lines = cur.splitlines(keepends=True)
                    old = "".join(lines[a:b])
                    mix.set("".join(lines[:a]) + new + "".join(lines[b:]), a, b, len(new.splitlines()), by)
                elif kind == "edits":
                    old, new = widen_edit(cur, op)
                    did = f"edit {n}"
                    if old != _lines(str(op.get("old") or "")):
                        pieces.append(str(n))
                    after = cur.replace(old, new, 1)
                    was, now = cur.splitlines(), after.splitlines()
                    top = len(commonprefix([was, now]))
                    end = len(commonprefix([was[top:][::-1], now[top:][::-1]]))
                    mix.set(after, top, len(was) - end, len(now) - end - top, by)
                else:
                    pairs, full, did = append_edits(rel, cur, op["body"], op["section"])
                    out += pairs.get(rel, [])
                    mix.cur = full[rel] if rel in full else request.apply_edits(cur, rel, pairs[rel])
                    said.append(did)
                    continue
            except Refused as exc:
                why = str(exc).removeprefix(f"{label}: ").removeprefix(f"section op {n}: ")
                why = why.replace("; nothing was written", "")
                if kind == "edits" and not isinstance(exc, HalfLine):
                    why += f"\nThe lines nearest its old text:\n{near(cur, str(op.get('old') or ''))}"
                failed.append(f"{label}: {why}")
                continue
            out.append((old, new))
            said.append(did)
    if failed:
        after = " (lines as they stand after the parts of this call that did apply)" if mix.cur != text else ""
        raise Refused(f"{rel}: {len(failed)} part(s) of this call failed, so nothing was written; fix "
                      f"{'it' if len(failed) == 1 else 'them'} and send the whole call again{after}.\n"
                      + "\n".join(failed))
    return *blocks_or_whole(rel, text, out, mix.cur, whole), "; ".join(said), pieces


def state_edits(rel: str, text: str, parts: dict[str, list], dest) -> tuple[dict, dict, str, list[str]]:
    """An `edit_state` call's `parts` (as `mixed_edits` takes them) as (edit pairs per file,
    whole files, what was done, the `edits` that replaced a piece of a line)."""
    if len(parts) > 1:
        return mixed_edits(rel, text, parts, dest)
    [(kind, ops)] = parts.items()
    if kind == "edits":
        return text_edits(rel, text, ops)
    if kind == "append":
        return *append_edits(rel, text, ops[0]["body"], ops[0]["section"]), []
    return *(section_edits(rel, text, ops, dest) if kind == "sections" else bullet_edits(rel, text, ops)), []


def find_section(text: str, name: str, rel: str, n: int) -> tuple[str, str]:
    """The `## ` section of `text` whose heading is `name` (else starts with it; case and `*`
    ignored), as (its text from the heading to the next `## `, its heading); refused naming
    the sections there are when none or several match."""
    want = name.strip().lstrip("#").strip().strip("*").strip().lower()    # `## Paged` or `Paged`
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


def append_span(text: str, name: str, rel: str) -> tuple[str, int, int]:
    """The section an `append` names, as (heading, start line, end line): a `## ` one as
    `find_section` finds it, else the one `### ` heading `name` is (or starts); `### X` looks
    among those alone. A `### ` section ends at the next heading of its level or above."""
    refused = None
    if not name.strip().startswith("### "):
        try:
            _, head = find_section(text, name, rel, 1)
            return next(s for s in rd.sections(text) if s[0] == head)
        except Refused as exc:
            refused = exc
            if "sections start" in str(exc):
                raise
    want = name.strip().lstrip("#").strip().strip("*").strip().lower()
    subs = [(h, a, h.strip("*").strip().lower()) for h, a, _ in rd.sections(text, "### ")]
    hits = [s for s in subs if s[2] == want] or [s for s in subs if want and s[2].startswith(want)]
    if len(hits) != 1:
        if refused and not hits:
            raise refused
        raise Refused(f"append: {len(hits) or 'no'} `### ` section{'' if len(hits) == 1 else 's'} {name!r} in {rel}; "
                      "nothing was written. Its `### ` sections: " + ("; ".join(h for h, _, _ in subs) or "none"))
    head, a, _ = hits[0]
    lines = text.splitlines()
    return head, a, next((i for i in range(a + 1, len(lines)) if re.match(r"#{1,3} ", lines[i])), len(lines))


def widen_edit(text: str, e: dict) -> tuple[str, str]:
    """`widen` for one of a call's `edits`."""
    return widen(text, str(e.get("old") or ""), str(e.get("new") or ""), e.get("cut") is True)


def widen(text: str, old: str, new: str, cut: bool = False) -> tuple[str, str]:
    """An `edit_state` (old, new) as whole lines of `text`, as the request's edit blocks take
    them: `old` as given when its lines occur once, else a substring that occurs once, widened
    to the lines around it (state.md lines run to 2 KB, so a few words spare typing the line
    twice). Refused when it occurs no time or several. A piece is replaced alone, the
    rest of its line kept: so an empty `new` for a piece short of whole lines is refused,
    showing the line(s) to send whole instead, unless `cut` says the piece alone is to go."""
    o, n = _lines(old), _lines(new)
    raw, new = old.replace("\r\n", "\n"), new.replace("\r\n", "\n")
    if not raw.strip():
        raise Refused("its `old` is empty")
    empty = not new.strip()
    # A line's tail with an empty `new` is a piece too: dropped as `o`, it would take the line's end along.
    if text.count(o) == 1 and not (empty and (at := text.index(o)) and text[at - 1] != "\n"):
        return o, n
    count = text.count(raw)
    if count != 1:
        raise Refused(f"its old text occurs {count} times: give a longer piece of it" if count
                      else "its old text is not in the file now")
    i = text.index(raw)
    raw = raw.rstrip("\n") if empty else raw
    start, end = text.rfind("\n", 0, i) + 1, text.find("\n", i + len(raw))
    end = len(text) if end < 0 else end + 1
    whole, rest = text[start:end], text[start:i] + text[i + len(raw):end]
    if empty and rest.strip() and not cut:
        raise HalfLine(f"an empty `new` replaces only its piece, which would leave {rest.strip()[:80]!r} of the "
                      "line behind; if that is meant, add `cut: true` to the edit; to drop the line, send it whole "
                      "as `old` (it is, now): "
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
