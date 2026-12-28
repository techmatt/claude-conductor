"""Claude Code transcripts of finished items: `<config>/projects/<folder>/<session>.jsonl` and
the `<session>/` folder beside it (subagents, long tool results). The hourly disk sweep
(`disk.py`) removes them `KEEP_DAYS` after the item finished, once its run log is stored.

What goes is found by session id from conductor's own events, never by folder name: a
session conductor did not start is never touched, even in the same folder. A folder goes only
when that leaves it empty (Claude Code's `memory/` stays). What may still resume a session
keeps it: see `due`."""

from __future__ import annotations

import re
import time
from datetime import datetime
from pathlib import Path

from .config import Config
from .events import EventLog
from .resume import projects_dir
from .runlog import stored_log

KEEP_DAYS = 7.0         # `ask X` and `post-audit X` fork a session: 92 of the first 94 came within 2.5 days
KINDS = ("start", "stage", "finish", "resolve")     # events naming a session conductor started for an item
RESUME_RE = re.compile(r"^resume:\s*[\"']?([^\s\"'#]+)", re.M)


def _wanted(cfg: Config) -> set[str]:
    """The items a queued, proposed or running `resume:` item names."""
    out: set[str] = set()
    for where in ("queue", "proposed", "running"):
        for p in cfg.path(where).glob("**/*.md"):
            try:
                out |= set(RESUME_RE.findall(p.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                pass
    return out


def due(cfg: Config, log: EventLog, live: set[str], now: float | None = None) -> set[str]:
    """The session ids whose transcripts can go. Each item a session belongs to finished
    `KEEP_DAYS` ago or more and has not started since, isn't `live`, has its run log in
    `reports/`, has no kept worktree (`retry:` resumes a red one there), and is named by no
    waiting or running `resume:` item."""
    cutoff = (time.time() if now is None else now) - KEEP_DAYS * 86400
    sessions: dict[str, set[str]] = {}
    last = {}
    for ev in log.query(kinds=KINDS):
        if not ev.item:
            continue
        last[ev.item] = ev
        if sid := ev.detail.get("session_id"):
            sessions.setdefault(str(sid), set()).add(ev.item)
    wanted = _wanted(cfg) | live

    def done_with(item: str) -> bool:
        ev = last[item]
        repo, _, name = item.partition("/")
        return (ev.kind == "finish" and datetime.fromisoformat(ev.ts).timestamp() <= cutoff
                and item not in wanted and not cfg.worktree(repo, name).exists()
                and stored_log(cfg.report_path(repo, name).with_suffix(".log")) is not None)
    ok = {item for item in last if done_with(item)}
    return {sid for sid, items in sessions.items() if items <= ok}


def prune(cfg: Config, log: EventLog, live: set[str], dry: bool = False, now: float | None = None) -> dict:
    """Remove what is `due`; the sweep's row. A transcript written to within `KEEP_DAYS` (a
    session Matt reopened by hand) stays."""
    from .remote.retention import remove, size
    now = time.time() if now is None else now
    row = {"what": "transcripts", "removed": 0, "bytes": 0, "names": [], "kept": 0, "kept_bytes": 0}
    root = projects_dir()
    if not root.is_dir():
        return row
    gone = due(cfg, log, live, now)
    ours = {str(ev.detail.get("session_id")) for ev in log.query(kinds=KINDS)}
    for path in sorted(root.glob("*/*.jsonl")):
        sid = path.stem
        if sid not in ours:
            continue
        side = path.with_suffix("")
        try:
            n = path.stat().st_size + (size(side) if side.is_dir() else 0)
            if sid not in gone or path.stat().st_mtime > now - KEEP_DAYS * 86400:
                row["kept"], row["kept_bytes"] = row["kept"] + 1, row["kept_bytes"] + n
                continue
            if not dry:
                remove(side)            # first: a failure leaves the .jsonl, so the next sweep finds it
                remove(path)
        except OSError:
            continue                    # held open: the next sweep tries again
        row["removed"], row["bytes"] = row["removed"] + 1, row["bytes"] + n
        if len(row["names"]) < 20:
            row["names"].append(f"{path.parent.name}/{sid}")
        if not dry:
            try:
                path.parent.rmdir()     # only an empty folder goes
            except OSError:
                pass
    return row
