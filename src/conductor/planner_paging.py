"""A long read cut into parts, asked for from the start (`part=2`) or the end (`part=-1`) (docs/mcp.md, *read*)."""

from __future__ import annotations

CAP = 8000                  # bytes a read returns per part


def parts(text: str, cap: int = CAP) -> list[str]:
    """`text` cut at line ends into pieces of at most `cap` bytes (a longer line is cut)."""
    out, cur, size = [], [], 0
    for ln in text.splitlines(keepends=True):
        b = len(ln.encode("utf-8"))
        while b > cap:                      # one huge line: cut it
            if cur:
                out.append("".join(cur))
                cur, size = [], 0
            head = ln.encode("utf-8")[:cap].decode("utf-8", "ignore")
            out.append(head)
            ln = ln[len(head):]
            b = len(ln.encode("utf-8"))
        if size + b > cap and cur:
            out.append("".join(cur))
            cur, size = [], 0
        cur.append(ln)
        size += b
    if cur or not out:
        out.append("".join(cur))
    return out


class PastEnd(Exception):
    """A `part` past the last one (or, from the end, before the first); `read` answers with the message, alone."""

    def __init__(self, part: int, count: int):
        super().__init__(f"no part {part}: this read has {count} part{'s' * (count != 1)}; `part=-1` is the last")


def _tail(piece: str, room: int) -> str:
    """The whole lines ending `piece` that fit in `room` bytes; the last bytes of its last line if none does."""
    lines, start = piece.splitlines(keepends=True), len(piece)
    for ln in reversed(lines):
        room -= len(ln.encode("utf-8"))
        if room < 0:
            break
        start -= len(ln)
    if start < len(piece):
        return piece[start:]
    room += len(lines[-1].encode("utf-8"))
    return lines[-1].encode("utf-8")[-room:].decode("utf-8", "ignore")


def paged(text: str, part: int, again: str, cap: int = CAP) -> str:
    """Part `part` of `text` (1-based; -1 the last, -2 the one before it), with a footer naming the
    call for the next part, or from the end the one before. A part that starts inside a line says
    so. A short last part asked for as -1 is filled up with the end of the part before it.
    Raises `PastEnd` when there are fewer."""
    pieces = parts(text, cap)
    n = len(pieces) + 1 + part if part < 0 else max(1, part)
    if not 1 <= n <= len(pieces):
        raise PastEnd(part, len(pieces))
    body = pieces[n - 1]
    if len(pieces) == 1:
        return body.rstrip("\n")
    before, filled = "".join(pieces[:n - 1]), ""
    if part == -1 and (size := len(body.encode("utf-8"))) < cap // 2:
        more = _tail(pieces[n - 2], cap - size)
        body, before, filled = more + body, before[:len(before) - len(more)], f", under the end of part {n - 1}"
    line = len(before.splitlines())
    inside = f"(starts inside line {line})\n" if before and len((before + "x").splitlines()) == line else ""
    if part < 0 and n > 1:
        more = f"; before it: {again.format(part=n - 1)}"
    else:
        more = f"; next: {again.format(part=n + 1)}" if n < len(pieces) else "; that was the last"
    return inside + body.rstrip("\n") + f"\n\n[part {n} of {len(pieces)}{filled}{more}]"
