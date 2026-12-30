"""Run logs on disk: where a finished item's log is (plain or gzipped), its result line,
and shrinking it once the item is done (compacting, then gzip). Kept out of `executor.py`
for its size budget; `executor` re-exports the names its callers use."""

from __future__ import annotations

import gzip
import json
import os
import shutil
from pathlib import Path


def gz_path(log: Path) -> Path:
    return log.with_name(log.name + ".gz")


def stored_log(log: Path) -> Path | None:
    """Where a run log is now: `log` itself, or `log.gz` once its item finished
    (`gzip_log`), or None."""
    for p in (log, gz_path(log)):
        if p.is_file():
            return p
    return None


def open_log(log: Path):
    """A run log opened for reading in binary, gzipped or not; OSError when it has neither form."""
    p = stored_log(log)
    if p is None:
        raise FileNotFoundError(str(log))
    return gzip.open(p, "rb") if p.suffix == ".gz" else open(p, "rb")


def message_content(obj) -> list:
    """A stream-json line's `message.content` blocks that are dicts; [] for any other shape.
    Not every line's `message` is an object: a `system` `permission_denied` line carries the
    denial as a plain string."""
    msg = obj.get("message") if isinstance(obj, dict) else None
    content = msg.get("content") if isinstance(msg, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def read_result(log: Path) -> dict | None:
    """The final `{"type": "result", ...}` line of a stream-json log, or None."""
    if stored_log(log) is None:
        return None
    result = None
    with open_log(log) as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw.startswith(b"{"):
                continue
            try:
                obj = json.loads(raw)
            except ValueError:
                continue
            if isinstance(obj, dict) and obj.get("type") == "result":
                result = obj
    return result


COMPACT_MIN_BYTES = 1 << 20     # a log smaller than this is left as it is
DROPPED = "dropped_by_conductor"


def _compact(obj, top: bool = True) -> int:
    """Strip the bulk out of one stream-json line in place: base64 payloads (an image
    the executor read, twice over: the tool result and `tool_use_result.file`) and
    `tool_use_result.originalFile` (a whole file before each edit). Returns the
    characters dropped. Both are copies of files that stay in the repo."""
    dropped = 0
    if isinstance(obj, dict):
        if top and isinstance(tur := obj.get("tool_use_result"), dict) \
                and isinstance(tur.get("originalFile"), str) and len(tur["originalFile"]) > 1024:
            dropped += len(tur["originalFile"])
            tur["originalFile"], tur[DROPPED] = "", len(tur["originalFile"])
        for key in ("data", "base64"):
            value = obj.get(key)
            if isinstance(value, str) and len(value) > 1024 and (key == "base64" or obj.get("type") == "base64"):
                dropped += len(value)
                obj[key], obj[DROPPED] = "", len(value)
        for value in obj.values():
            dropped += _compact(value, False)
    elif isinstance(obj, list):
        for value in obj:
            dropped += _compact(value, False)
    return dropped


def compact_log(log: Path) -> tuple[int, int] | None:
    """Shrink a finished item's stream-json log in place (see `_compact`); everything
    conductor and the app read from it (the result line, what was said, each tool call)
    stays. Returns (bytes before, bytes after), or None when it was left alone."""
    try:
        before = log.stat().st_size
    except OSError:
        return None
    if before < COMPACT_MIN_BYTES:
        return None
    out, dropped = [], 0
    with open(log, "rb") as fh:
        for raw in fh:
            try:
                obj = json.loads(raw)
            except ValueError:
                out.append(raw)
                continue
            n = _compact(obj)
            dropped += n
            out.append(json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n" if n else raw)
    if not dropped:
        return None
    tmp = log.with_name(log.name + ".compact")
    tmp.write_bytes(b"".join(out))
    os.replace(tmp, log)
    return before, log.stat().st_size


STEPS_HEAD = """# Steps of {name}

One line per tool call of the lead session, from `{name}.log.gz` (`{name}.log` under 256 KB):
its local time (when the result came back), `L<n>` the stream-json line holding the call, the
tool and what it was given. `progress` notes are in bold; `+N inner` counts a subagent's own
calls under it. A line's call and result: `gzip -dcf <log> | sed -n '<n>,<n+1>p'`.

"""
STEP_CHARS = 140


def _what(tool: str, ti: dict) -> str:
    for key in ("command", "file_path", "note", "description", "pattern", "path", "log", "pid", "query",
                "prompt", "url"):
        if ti.get(key) not in (None, ""):
            text = str(ti[key])
            break
    else:
        text = json.dumps(ti, ensure_ascii=False)[:STEP_CHARS]
    text = " ".join(text.split())
    return text if len(text) <= STEP_CHARS else text[:STEP_CHARS - 1] + "…"


def steps_path(log: Path) -> Path:
    return log.with_name(log.name.removesuffix(".log") + ".steps.md")


def index_log(log: Path) -> Path | None:
    """Write `<name>.steps.md` beside a finished run log, so a later reader
    has an index by step, not only the gzip. Returns its path, or
    None when there is no log or the index is already there."""
    from datetime import datetime
    from .util import clock
    out = steps_path(log)
    if out.is_file() or stored_log(log) is None:
        return None
    steps, by_id, inner = [], {}, {}
    with open_log(log) as fh:
        for n, raw in enumerate(fh, 1):
            try:
                obj = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(obj, dict) or not isinstance(msg := obj.get("message"), dict):
                continue
            parent = obj.get("parent_tool_use_id")
            for block in msg.get("content") or []:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "tool_use" and obj.get("type") == "assistant":
                    if parent:
                        inner[parent] = inner.get(parent, 0) + 1
                        continue
                    step = {"n": n, "id": block.get("id"), "tool": str(block.get("name", "?")), "when": "",
                            "what": _what(str(block.get("name")), block.get("input") or {})}
                    steps.append(step)
                    by_id[block.get("id")] = step
                elif block.get("type") == "tool_result" and (step := by_id.get(block.get("tool_use_id"))):
                    try:
                        dt = datetime.fromisoformat(str(obj.get("timestamp")).replace("Z", "+00:00")).astimezone()
                        step["when"] = clock(dt, dt)        # the time alone; the header's log has the date
                    except ValueError:
                        pass
    lines = []
    for i, s in enumerate(steps, 1):
        tool = s["tool"].removeprefix("mcp__conductor__")
        more = f" (+{inner[s['id']]} inner)" if s["id"] in inner else ""
        row = f"{i}. {s['when'] or '?'} L{s['n']} {tool}: {s['what']}{more}"
        lines.append(f"**{row}**" if tool == "progress" else row)
    text = STEPS_HEAD.format(name=log.name.removesuffix(".log")) + "\n".join(lines) + "\n"
    out.write_text(text, encoding="utf-8", newline="\n")
    return out


TAIL_BYTES = 4 << 20            # the end of a log read first for its last tool result


def _result_time(raw: bytes):
    """A stream-json line's timestamp when it carries a tool result, else None."""
    from datetime import datetime
    if b'"tool_result"' not in raw:
        return None
    try:
        obj = json.loads(raw)
        msg = obj.get("message") if isinstance(obj, dict) else None
        if not isinstance(msg, dict) or not any(isinstance(b, dict) and b.get("type") == "tool_result"
                                                for b in msg.get("content") or []):
            return None
        return datetime.fromisoformat(str(obj.get("timestamp")).replace("Z", "+00:00")).astimezone()
    except (ValueError, TypeError, AttributeError):
        return None


def last_result_time(log: Path):
    """When the run log's last tool result came, the executor's last sign of life (the
    log's mtime on Windows can stay at its open, so it cannot say). None when there is none or no log."""
    try:
        with open(log, "rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            for start in ([max(0, size - TAIL_BYTES)] + ([0] if size > TAIL_BYTES else [])):
                fh.seek(start)
                lines = fh.read(size - start).split(b"\n")
                for raw in reversed(lines[1:] if start else lines):     # a cut first line is skipped
                    if (dt := _result_time(raw.strip())) is not None:
                        return dt
    except OSError:
        return None
    return None


WAIT_TOOLS = ("mcp__conductor__wait_for", "mcp__conductor__wait")
WAIT_TAIL_BYTES = 1 << 20       # a hung wait's log grows by a ~300-byte heartbeat per 30s


def open_wait(log: Path) -> dict | None:
    """The lead's `wait` or `wait_for` call still open at the end of the run log: {id, tool,
    seconds}, `seconds` from Claude Code's last heartbeat for it (0 when it has none yet).
    None when every such call has its result, or there is no log. Of several open, the first with a heartbeat, else the first:
    Claude Code runs a message's calls one after another, so a later one has not begun
    (helium-hustle 545: two 20-minute waits in one message read as one of 30)."""
    try:
        with open(log, "rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            start = max(0, size - WAIT_TAIL_BYTES)
            fh.seek(start)
            lines = fh.read(size - start).split(b"\n")
    except OSError:
        return None
    calls: dict[str, dict] = {}
    beaten = set()
    for raw in lines[1:] if start else lines:
        if b"tool_" not in raw:
            continue
        try:
            obj = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("type") == "tool_progress":
            if obj.get("tool_name") in WAIT_TOOLS and (parent := obj.get("parent_tool_use_id")):
                try:
                    seconds = float(obj.get("elapsed_time_seconds") or 0)
                except (TypeError, ValueError):
                    seconds = 0.0
                beaten.add(parent)
                calls[parent] = {"id": parent, "tool": obj["tool_name"], "seconds": seconds}
            continue
        for part in message_content(obj):
            if (part.get("type") == "tool_use" and part.get("name") in WAIT_TOOLS
                    and not obj.get("parent_tool_use_id")):
                calls.setdefault(part.get("id"), {"id": part.get("id"), "tool": part["name"], "seconds": 0.0})
            elif part.get("type") == "tool_result":
                calls.pop(part.get("tool_use_id"), None)
    return next((c for i, c in calls.items() if i in beaten), next(iter(calls.values()), None))


GZIP_MIN_BYTES = 256 << 10     # a finished log smaller than this stays plain text


def gzip_log(log: Path) -> tuple[int, int] | None:
    """Replace a finished item's run log with `log.gz` (after `compact_log`): stream-json
    shrinks ~10×, and a bug hunt's log is 8-23 MB even compacted. Every reader goes
    through `stored_log` / `open_log`. Returns (bytes before, bytes after), or None."""
    try:
        before = log.stat().st_size
    except OSError:
        return None
    if before < GZIP_MIN_BYTES:
        return None
    gz = gz_path(log)
    tmp = gz.with_name(gz.name + ".tmp")
    with open(log, "rb") as src, gzip.open(tmp, "wb", compresslevel=6) as dst:
        shutil.copyfileobj(src, dst, 1 << 20)
    os.replace(tmp, gz)
    log.unlink()
    return before, gz.stat().st_size
