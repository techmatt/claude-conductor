"""`conductor mcp`: the planner's MCP server (docs/mcp.md), reached by a claude.ai planner
chat linked to this machine through the Claude desktop app.

    conductor mcp [--control <folder> ...]

Every tool that changes something writes the file the planner wrote over the file bridge
(a signal, request, queue item, amendment, answer or parked line, `by:
planner`), marked first as the server's (`daemon_receipts.mark`: its events carry `via:
mcp`), waits for its receipt and returns it. A project whose daemon is down is said before
anything is written. Reads are in `planner_read`, `edit_state`'s text work in `planner_edit`. The projects are `--control` folders, else
the app's remembered list, else the `*-control` folders beside this repo; their control
folders, their code repos' tracked files (read only) and conductor's own planner files and
reports are reachable. The desktop app runs `mcp_launcher`, which runs this code fresh.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from pathlib import Path

import yaml

from . import config as config_mod
from . import daemon_receipts as receipts
from . import git, grace, images, items, memory_notes, open_rulings, picks, questions, request, session, stale, state, waits
from . import planner_read as rd
from .app import actions
from .daemon_receipts import rel_for
from .events import EventLog
from .nightshift import queue_name
from .planner_edit import (Refused, _marker, bullet_edits, find_section, insert_under, op_list,  # noqa: F401 (callers' names)
                           shrink_guard, state_edits, widen)
from .remote import hide_token
from .util import FrontMatterError, read_text, split_front_matter

SERVER_NAME = "conductor"
BY = "planner"
RECEIPT_SECONDS = 30.0      # a receipt lands within seconds with the daemon up (receipts.md, *How long*)
RECEIPT_POLL = 0.2
# Every call answers within this of its arrival: the bridge gives up at 80 s, and an answer
# after that is lost. A write still queued
# behind its project's others with under `CALL_MIN_LEFT` left is refused, nothing written.
CALL_BUDGET = 65.0
CALL_MIN_LEFT = 8.0
RECEIPT_LINES = 4           # event lines a write returns
EVENT_CHARS = 120           # each cut to this once accepted; a refusal or a wait keeps them whole
EDITABLE = ("state.md", "paged.md", "habits.md")    # creatable even before they are tracked
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
NOTE_KINDS = ("conductor_prompt", "prompt_support", "planner_note", "reviewed_mark", "planner_idea")
READ_TOOLS = ("status", "read")     # run at once; every other tool is a write, in its project's lane
READERS = 8
_counter = iter(range(1, 10**9))
_counter_lock = threading.Lock()


def _next() -> int:
    with _counter_lock:
        return next(_counter)


def fresh(cfg: config_mod.Config, name) -> Path:
    """`name(n)` (a control-relative path) for the first counter value whose file and receipt
    are both absent: the daemon deletes what it takes but keeps the receipt, and a new server
    process starts its counter at 1 again, so a write in the same second would read the old one."""
    while True:
        path = cfg.control / name(_next())
        if not path.exists() and not (cfg.control / rel_for(cfg.rel(path))).exists():
            return path

P = {"type": "string", "description": "The project (its conductor.toml `project`)."}
S = {"type": "integer", "description": "Your own session's number: the N in the `# <project> session N` heading "
                                      "start_session returned. A closed or superseded session's writes are refused."}
TOOLS = [
    {"name": "status", "description": (
        "Conductor's live state, read-only. With `project`: daemon (alive, heartbeat, last event), per repo the "
        "running item (elapsed, latest progress, outline), staged, queue, red holds; proposed; open questions. "
        "Without: one line per project."),
     "inputSchema": {"type": "object", "properties": {"project": P}}},
    {"name": "start_session", "description": (
        "Start a planner session: the `session: start` signal, then planner.md (the rules) and session.md "
        "(the digest) in one return. The first call of every session. project=\"conductor\": a chat on conductor "
        "itself (no signal): planner.md, conductor's reports past the mark, the ledger, planner-notes, HANDOFF *Open*. "
        "Refused while the last session has not closed out: `override` = Matt's words saying to start anyway, never yours."),
     "inputSchema": {"type": "object", "properties": {"project": P, "label": {"type": "string"},
                                                      "override": {"type": "string"}}, "required": ["project"]}},
    {"name": "read", "description": (
        "Read by name, capped ~8 KB a part (`part` for the next; part=-1 the last, -2 the one before it). `match` = a phrase: just the top-level bullet "
        "(with its sub-bullets) holding it, else a table row under its header, else its paragraph (a long one: the "
        "block around the matched line, numbered), in any file read; held by 2 or 3, each whole; a paragraph's bold lead gives that paragraph. "
        "A bare read of a repo or doc page over 4 KB gives its outline (sections, bold leads for `match`); section=\"all\" or a `part`: its text. "
        "what: progress (name = an item: its last 10 notes whole, reply tags) | item (name = NNN: front-matter, "
        "prompt, amendments, staging questions) | file (name = a tracked control file) | data (name = a [data] name, "
        "or <name>/<path>: the project's declared files outside git; none lists them; a folder: its 10 newest names and the total, the rest by `part` or `match`; "
        "<folder>/newest: its last changed file; section=\"search\" with `match`: "
        "every line of the file holding it, numbered (40 shown), and of JSON lines just `fields` = \"a, b.c\", a row a line; "
        "`where` = \"kind=snapshot, run=4, day=860..5150\" (equal, or a number range; all must hold) picks JSON lines, with or without `match`; "
        "spread=true: when more match than fit, rows evenly over all, first and last included) | state | paged | habits | inbox (brief: "
        "questions, reds, warnings, unreviewed reports; section=\"all\" for the whole) | review | "
        "session | remote-diag (control files; `section` = a ## heading) | report (name = NNN or repo/NNN_name: "
        "header and section list first, then `section`, or \"all\") | audit | question (id) | picks (picker name: a "
        "line a row, nothing picked on one line, its on_pick output; fields=\"files\" each pick's file; section=\"json\" "
        "the saved file) | kept (name = an item: its kept files, `.conductor/kept/` and `out/keep/`; <item>/<path>: one) | "
        "receipt (a write's path; no name: the server's writes of the last 2 h, for a call that never answered) | stats (`weeks`, default 4: items per week and model, spend by kind, "
        "corrections, planner writes per session by route) | repo (name = <repo>/<path>: a tracked text file of "
        "a code repo, read-only; a folder lists its names; section=\"search\" with `match` on a folder or file: every "
        "line holding it as path:line (40 shown); images stay on the file bridge; `fields` = \"a, b\" "
        "reads a JSON file's records as one row each, `records` the dotted path to them (without `fields`: the value there, alone); `match` on a JSON file: "
        "the records holding it, whole or just `fields`) | planner | vocab | "
        "bridge | new-project | planner-notes | planner-ideas | ledger (conductor prompts run and waiting) | doc "
        "(name = a conductor docs/ topic) | conductor-report (name = NNN or a name: header first, as report; "
        "none: what is past the planner's mark) | handoff (conductor's HANDOFF.md: *Open*; section = a heading, "
        "\"all\" its outline)."),
     "inputSchema": {"type": "object", "properties": {
         "project": P, "what": {"type": "string"}, "name": {"type": "string"},
         "section": {"type": "string"}, "part": {"type": "integer"}, "weeks": {"type": "integer"},
         "fields": {"type": "string"}, "records": {"type": "string"}, "match": {"type": "string"},
         "where": {"type": "string"}, "spread": {"type": "boolean"}}, "required": ["what"]}},
    {"name": "queue_item", "description": (
        "Write a queue item (or, `held`, a proposed one). `name`: a slug (numbered next) or NNN_slug (an existing "
        "one is rewritten). `meta`: front-matter beyond repo (template, max_hours, alongside, images: picture "
        "files saved in the control folder's images/, copied into the item's worktree; waits_for, held only: "
        "<project>/<repo>/<NNN_name>, whose finish announces this one as ready to approve, …). `meta` without `body` (or an empty "
        "one), for an item still queued or proposed: only those keys change (null drops one), its body kept. A "
        "refused rewrite changes nothing. Returns the "
        "receipt: the id taken and when it starts, or what a rewrite changed."),
     "inputSchema": {"type": "object", "properties": {
         "project": P, "repo": {"type": "string"}, "name": {"type": "string"}, "body": {"type": "string"},
         "meta": {"type": "object"}, "held": {"type": "boolean"}}, "required": ["project", "repo", "name"]}},
    {"name": "amend", "description": (
        "Add to a held, queued, staged or running item's instructions. `answers`: the staging questions it rules on, "
        "by the number the digests show (`[2]`, or \"all\"); only those close. Without it none close. `images`: "
        "picture files saved in the control folder's images/ it cites, copied into the item's worktree. `needs_pick`: a "
        "picker's name (or a list) whose saved choices are appended, as at a launch: never retype them. Returns "
        "the receipt, which lists the staging questions still open."),
     "inputSchema": {"type": "object", "properties": {
         "project": P, "item": {"type": "string", "description": "repo/NNN_name, NNN_name or NNN"},
         "text": {"type": "string"},
         "images": {"type": "array", "items": {"type": "string"}, "description": "file names in images/"},
         "needs_pick": {"anyOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
         "answers": {"description": "staging question numbers this answers, or \"all\"",
                     "anyOf": [{"type": "array", "items": {"type": "integer"}}, {"type": "string"}]}},
        "required": ["project", "item", "text"]}},
    {"name": "signal", "description": (
        "Write one signal file (`by: planner` is added): `lines` are the verb lines in order, as planner.md's "
        "vocab names them (`reviewed: R/NNN_x`, `cancel: …`, `tell: …`). Returns the receipt, a refusal ending "
        "with the accepted form; `review: all | next | R/NNN_x` returns the review itself after it."),
     "inputSchema": {"type": "object", "properties": {
         "project": P, "lines": {"type": "array", "items": {"type": "string"}}}, "required": ["project", "lines"]}},
    {"name": "edit_state", "description": (
        "Change a tracked control file (state.md, paged.md, habits.md, conductor.toml, …) by request. `sections`, "
        "`bullets`, `edits` and `append` go together in one call, one commit: applied in that order, each on "
        "the result of the one before, all or nothing (a refusal names every part that failed; two kinds "
        "touching the same text are refused); `content` and `delete` go alone. "
        "`edits`, old/new pairs checked against the file now, `old` whole lines or a piece found once (a miss "
        "or several returns the lines near it, nothing written); a piece's `new` replaces that piece alone, "
        "the rest of its line kept, so an empty `new` needs `old` to be whole lines, or `cut: true` on that edit to drop just the piece; `sections`, in order, {op: delete | move | replace, section: a ## heading, with or without `## `, to: the "
        "file a move appends it to (a new .md is created), body: a replace's text under the heading}: text "
        "moves without retyping it, and a miss names the sections there are; `bullets`, in order, {op: delete | "
        "replace, match: a phrase in one top-level bullet's first line, section: a ## heading to look in, body: "
        "a replace's new bullet}: the bullet and its sub-bullets go untyped; `append`, text added after the "
        "file's last line, or with `section` (a ## heading) after that section's, no anchor read or typed; "
        "or `content`, the whole file (under half the size of state.md, paged.md or habits.md is refused "
        "unless `shrink: true`); `content` naming a new top-level .md creates it, tracked from then on; "
        "or `delete: true`, the file removed (a top-level .md only, never state.md, paged.md, habits.md or "
        "conductor.toml). Returns the receipt."),
     "inputSchema": {"type": "object", "properties": {
         "project": P, "file": {"type": "string"},
         "bullets": {"type": "array", "items": {"type": "object", "properties": {
             "op": {"type": "string", "enum": ["delete", "replace"]}, "match": {"type": "string"},
             "section": {"type": "string"}, "body": {"type": "string"}}, "required": ["op", "match"]}},
         "edits": {"type": "array", "items": {"type": "object", "properties": {
             "old": {"type": "string"}, "new": {"type": "string"}, "cut": {"type": "boolean"}},
             "required": ["old", "new"]}},
         "sections": {"type": "array", "items": {"type": "object", "properties": {
             "op": {"type": "string", "enum": ["delete", "move", "replace"]}, "section": {"type": "string"},
             "to": {"type": "string"}, "body": {"type": "string"}}, "required": ["op", "section"]}},
         "append": {"type": "string"}, "section": {"type": "string", "description": "with `append`: the ## (or ###) section"},
         "content": {"type": "string"}, "shrink": {"type": "boolean", "description": "with `content`: the shrink "
                                                    "is intended"},
         "delete": {"type": "boolean", "description": "true: remove the file (a top-level .md, not a core file)"},
         "message": {"type": "string"}}, "required": ["project", "file"]}},
    {"name": "answer", "description": "Answer an open question (its id or a suffix). Returns the receipt.",
     "inputSchema": {"type": "object", "properties": {
         "project": P, "question": {"type": "string"}, "text": {"type": "string"}},
         "required": ["project", "question", "text"]}},
    {"name": "park", "description": (
        "A repo's parked edits: op add (the default: `line`, `[rules]` first for a rules edit) | remove (`match`: "
        "a piece found in one waiting line) | replace (`match`, and `line` the new line). Returns the receipt, "
        "listing every line that waits after."),
     "inputSchema": {"type": "object", "properties": {
         "project": P, "repo": {"type": "string"}, "line": {"type": "string"},
         "op": {"type": "string", "enum": ["add", "remove", "replace"]}, "match": {"type": "string"}},
         "required": ["project", "repo"]}},
    {"name": "memory_note", "description": (
        "Change a repo's executor memory note (Claude Code's memory under ~/.claude, which no item may write): "
        "op read (the note and its MEMORY.md line, at once) | write (body: the whole note; description: its "
        "MEMORY.md line, needed for a new one) | edit (edits: old/new, each old a unique piece of the note; a miss "
        "quotes the note) | delete. The daemon makes a change. Returns the receipt."),
     "inputSchema": {"type": "object", "properties": {
         "project": P, "repo": {"type": "string"}, "note": {"type": "string", "description": "file name, no .md"},
         "op": {"type": "string", "enum": ["read", "write", "edit", "delete"]}, "body": {"type": "string"},
         "description": {"type": "string"},
         "edits": {"type": "array", "items": {"type": "object", "properties": {
             "old": {"type": "string"}, "new": {"type": "string"}}, "required": ["old", "new"]}}},
         "required": ["project", "repo", "note", "op"]}},
    {"name": "note", "description": (
        "The rarer writes. kind: conductor_prompt "
        "(name = slug, body: into conductor's prompts/inbox) | prompt_support (name = file name, body: "
        "prompts/support) | planner_note (text: a *For HANDOFF Open* line) | reviewed_mark (text: the last "
        "conductor report reviewed) | planner_idea (text: a planner-ideas.md line)."),
     "inputSchema": {"type": "object", "properties": {
         "kind": {"type": "string"}, "project": P, "name": {"type": "string"},
         "body": {"type": "string"}, "text": {"type": "string"}}, "required": ["kind"]}},
]
for _t in TOOLS:                        # every write but start_session and note names its session
    if _t["name"] not in stale.EXEMPT:
        _t["inputSchema"]["properties"]["session"] = S
        _t["inputSchema"]["required"].append("session")
TOOL_NAMES = [t["name"] for t in TOOLS]
# The tool list's fingerprint, in serverInfo.version: the launcher tells the client to list again on a change
TOOLS_VERSION = "2+" + hashlib.sha1(json.dumps(TOOLS, sort_keys=True).encode()).hexdigest()[:12]


# ----------------------------------------------------------------- files
def write_file(path: Path, text: str) -> int:
    """`text` with LF endings, as `.tmp` then renamed (the daemon skips `.tmp`); its mtime in ms."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text.replace("\r\n", "\n"))
    os.replace(tmp, path)
    return path.stat().st_mtime_ns // 1_000_000


def item_text(meta: dict, body: str) -> str:
    head = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, default_flow_style=False, width=1000).strip()
    return f"---\n{head}\n---\n{body.strip()}\n"


def stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


# ----------------------------------------------------------------- receipts
def receipt(cfg: config_mod.Config, write_rel: str, since_ms: int | None = None,
            timeout: float = RECEIPT_SECONDS) -> str:
    """Wait for the receipt of `write_rel` (one at least `since_ms` new, for a rewritable file)
    and say what it says, lean; a `pending` one is waited out to `timeout`."""
    path = cfg.control / rel_for(write_rel)
    end, last = time.monotonic() + timeout, None
    while True:
        try:
            meta, body = split_front_matter(read_text(path))
        except (OSError, UnicodeDecodeError, FrontMatterError):
            meta, body = None, ""
        if meta and (since_ms is None or (meta.get("written_ms") or 0) >= since_ms):
            last = (meta, body)
            if meta.get("outcome") != "pending":
                break
        if time.monotonic() >= end:
            break
        time.sleep(RECEIPT_POLL)
    if last is None:
        return (f"wrote {write_rel}; no receipt after {timeout:.0f}s: the daemon may be busy launching, or "
                f"not taking writes (`status`). Later: read(what=\"receipt\", name=\"{write_rel}\").")
    return say_receipt(*last)


def say_receipt(meta: dict, body: str) -> str:
    outcome = meta.get("outcome")
    if outcome == "refused":
        out = f"REFUSED: {meta.get('reason')}"
        if meta.get("applied"):
            out += f"\napplied before it: {meta['applied']}"
    elif outcome == "pending":
        out = f"pending ({meta.get('write')}): {meta.get('result')}"
    else:
        out = f"accepted: {meta.get('result')}"
    if meta.get("warning"):
        out += f"\nWARNING: {meta['warning']}"
    # An event's line, not a bullet of the body it quotes.
    lines = [ln for ln in body.splitlines() if re.match(r"- #\d+ ", ln)]
    if outcome not in ("refused", "pending"):   # the planner wrote that text; ids and a gist do
        lines = [ln if len(ln) <= EVENT_CHARS else ln[:EVENT_CHARS - 1] + "…" for ln in lines]
    return out + "".join(f"\n{ln}" for ln in lines[:RECEIPT_LINES]) + (
        f"\n- … {len(lines) - RECEIPT_LINES} more" if len(lines) > RECEIPT_LINES else "")


# ----------------------------------------------------------------- the server
class PlannerServer:
    """Calls run as they arrive: reads at once, on a pool; the writes for one project
    one after another, in the order they came (a lane each); `initialize`, `tools/list` and
    `ping` inline. Every reply goes out whole, a line each, under one lock."""

    def __init__(self, controls: list[Path], out=sys.stdout, receipt_seconds: float = RECEIPT_SECONDS):
        self.controls, self.out = controls, out
        self.receipt_seconds = receipt_seconds
        self.out_lock = threading.Lock()
        self.pool = ThreadPoolExecutor(READERS, thread_name_prefix="mcp-read")
        self.lanes: dict[str, ThreadPoolExecutor] = {}
        self.lanes_lock = threading.Lock()
        self.call_budget = CALL_BUDGET
        self.local = threading.local()      # this thread's call: `deadline` (monotonic)

    def left(self) -> float:
        """Seconds the current call has before its answer is due (`CALL_BUDGET`)."""
        return getattr(self.local, "deadline", float("inf")) - time.monotonic()

    def send(self, obj: dict) -> None:
        with self.out_lock:
            self.out.write(json.dumps(obj) + "\n")
            self.out.flush()

    def lane(self, msg: dict) -> ThreadPoolExecutor | None:
        """Where a call runs: None inline, the read pool, or its project's write lane."""
        if msg.get("method") != "tools/call":
            return None
        params = msg.get("params") or {}
        args = params.get("arguments") or {}
        if params.get("name") in READ_TOOLS:
            return self.pool
        name = ("conductor" if params.get("name") == "note" else str(args.get("project") or "").strip().lower())
        with self.lanes_lock:
            if name not in self.lanes:
                self.lanes[name] = ThreadPoolExecutor(1, thread_name_prefix=f"mcp-write-{name or 'default'}")
            return self.lanes[name]

    def submit(self, msg: dict) -> None:
        """`handle` now or on its lane; a reply is sent either way."""
        msg.setdefault("_arrived", time.monotonic())
        where = self.lane(msg)
        if where is None:
            self.handle(msg)
            return
        where.submit(self._guarded, msg)

    def _guarded(self, msg: dict) -> None:
        try:
            self.handle(msg)
        except BaseException as exc:            # `handle` answers its own failures; this is the last net
            if msg.get("id") is not None:
                self.error(msg["id"], -32603, f"conductor's MCP worker failed: {type(exc).__name__}: {exc}")

    def drain(self) -> None:
        """Every call taken finished and answered (at stdin's end)."""
        self.pool.shutdown(wait=True)
        with self.lanes_lock:
            lanes = list(self.lanes.values())
        for lane in lanes:
            lane.shutdown(wait=True)

    def error(self, mid, code: int, message: str) -> None:
        self.send({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}})

    def handle(self, msg: dict) -> None:
        method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                      "capabilities": {"tools": {"listChanged": True}},
                      "serverInfo": {"name": SERVER_NAME, "version": TOOLS_VERSION}}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name = params.get("name")
            if name not in TOOL_NAMES:
                self.error(mid, -32602, f"unknown tool {name!r}")
                return
            self.local.deadline = msg.get("_arrived", time.monotonic()) + self.call_budget
            try:
                if name not in READ_TOOLS and (left := self.left()) < CALL_MIN_LEFT:
                    raise Refused(f"not written: this call waited {self.call_budget - left:.0f}s behind the "
                                  f"project's other writes, too long to answer before the bridge gives up. "
                                  f"Nothing was written; send it again (recent writes: read(what=\"receipt\")).")
                text, is_error = self.call(name, params.get("arguments") or {}), False
            except Refused as exc:
                text, is_error = str(exc), True
            except Exception as exc:            # never leave a call hanging on a bug
                text, is_error = f"{name} failed: {type(exc).__name__}: {exc}", True
            result = {"content": [{"type": "text", "text": hide_token(text)}], "isError": is_error}
        elif method == "ping":
            result = {}
        elif mid is not None:
            self.error(mid, -32601, f"method not found: {method}")
            return
        else:
            return                              # notifications need no reply
        self.send({"jsonrpc": "2.0", "id": mid, "result": result})

    # ------------------------------------------------------------- helpers
    def project(self, args: dict, live: bool = True) -> config_mod.Config:
        """The named project; with `live`, refused at once when its daemon takes no writes."""
        cfgs, _ = rd.configs(self.controls)
        name = args.get("project") or ""
        if not name and len(cfgs) == 1:
            return cfgs[0]
        cfg = rd.find_project(cfgs, name)
        if cfg is None:
            raise Refused(rd.unknown(name, cfgs))
        if live and (why := rd.down(cfg)):
            raise Refused(f"{why} Nothing was written.")
        return cfg

    def repo(self, cfg: config_mod.Config, repo: str) -> str:
        if repo not in cfg.repos:
            raise Refused(f"no repo {repo!r} in {cfg.project}; repos: {', '.join(cfg.repos)}")
        return repo

    def view(self, cfg: config_mod.Config) -> state.View:
        log = EventLog(cfg.events_db)
        try:
            return state.scan(cfg, log)
        finally:
            log.close()

    def wait(self, cfg: config_mod.Config, rel: str, since_ms: int | None = None) -> str:
        """The receipt, waited for no longer than the call's budget leaves (`CALL_BUDGET`)."""
        got = receipt(cfg, rel, since_ms, max(1.0, min(self.receipt_seconds, self.left() - 3)))
        log = EventLog(cfg.events_db)
        try:                                # another chat's writes show in the count
            head = rd.session_writes(log)
        finally:
            log.close()
        return got + (f"\n({head[0].split(' (')[0]}; `status` names the newest)" if head else "")

    @staticmethod
    def mark(cfg: config_mod.Config, path: Path) -> None:
        """Mark the write about to land at `path` as the server's (`daemon_receipts.mark`)."""
        receipts.mark(cfg.control, cfg.rel(path))

    def marker(self, cfg: config_mod.Config):
        """`before=` for `actions.write_signal` / `actions.amend`: the mark, just before the rename."""
        return lambda path: self.mark(cfg, path)

    # ------------------------------------------------------------- dispatch
    def seen(self, a: dict) -> None:
        """Mark the planner chat active in the project a call names, or every one (`grace.py`)."""
        try:
            cfgs, _ = rd.configs(self.controls)
            one = rd.find_project(cfgs, a.get("project") or "") if a.get("project") else None
            for cfg in [one] if one else cfgs:
                grace.touch_planner(cfg.control)
        except Exception:                   # a marker, never a failed call
            pass

    def call(self, name: str, a: dict) -> str:
        self.seen(a)
        if name == "status":
            return rd.status(self.controls, a.get("project"))
        if name == "read":
            what = (a.get("what") or "").lower()
            cfg = None if what in rd.CONDUCTOR_KINDS else self.project(a, live=False)
            text, err = rd.read(cfg, what, a.get("name") or "", a.get("section") or "", int(a.get("part") or 0),
                                int(a["weeks"]) if a.get("weeks") else None, a.get("fields") or "",
                                a.get("records") or "", a.get("match") or "", a.get("where") or "", bool(a.get("spread")))
            if err:
                raise Refused(text)
            return text
        if name == "start_session" and (a.get("project") or "").strip().lower() == "conductor":
            return self.conductor_session()
        if name == "note":
            if a.get("kind") not in NOTE_KINDS:
                raise Refused(f"unknown kind {a.get('kind')!r}: {', '.join(NOTE_KINDS)}")
            return self.conductor_note(a)
        cfg = self.project(a)
        if stale.checked(name, a):
            self.check_session(cfg, name, a)
        said = getattr(self, name)(cfg, a)
        return said + open_rulings.after_write(cfg, a, said) if name in open_rulings.WRITES else said

    def check_session(self, cfg: config_mod.Config, name: str, a: dict) -> None:
        """Refuse a write from a closed or superseded session (`stale.py`); an `exception:`
        signal passes, with the session written into its line for the daemon."""
        n = stale.number(a)
        if n is not None and name == "signal" and self.exception_lines(a, n):
            return
        log = EventLog(cfg.events_db)
        try:                                # a project with no session yet has nothing to check
            why = None if not stale.sessions(log) else stale.MISSING if n is None else stale.refusal(log, n, cfg.name)
        finally:
            log.close()
        if why:
            raise Refused(why)

    @staticmethod
    def exception_lines(a: dict, n: int) -> bool:
        """Write `session <n>: ` into each `exception:` line of a signal call; whether there was one."""
        lines = a.get("lines") or []
        lines = [lines] if isinstance(lines, str) else list(lines)
        found = False
        for i, ln in enumerate(lines):
            key, sep, value = str(ln).strip().partition(":")
            if sep and key.strip().lower() == "exception":
                lines[i], found = f"exception: session {n}: {value.strip()}", True
        a["lines"] = lines
        return found

    # ------------------------------------------------------------- tools
    def start_session(self, cfg: config_mod.Config, a: dict) -> str:
        with closing(EventLog(cfg.events_db)) as log:
            why, label = stale.opening(log, cfg.name, " ".join((a.get("label") or "start").split()), a.get("override"))
        if why:
            raise Refused(why)
        path = actions.write_signal(cfg.control, f"session: {label}", by=BY, before=self.marker(cfg))
        rel = cfg.rel(path)
        got = self.wait(cfg, rel)
        if got.startswith("REFUSED"):
            return got
        digest = cfg.control / "session.md"
        end = time.monotonic() + max(1.0, min(self.receipt_seconds, self.left() - 3))
        while time.monotonic() < end:           # its header names the signal it was written for
            if rel in (rd._text(digest) or "")[:2000]:
                break
            time.sleep(RECEIPT_POLL)
        rules = rd._text(rd.ROOT / rd.PLANNER_FILES["planner"]) or "planner.md doesn't read: read(what=\"planner\")"
        text, _ = rd.read(cfg, "session")       # the rules come whole; the digest pages at the cap
        habits = "\n".join(session.planner_habits(cfg.control))     # with the rules, not the digest
        return f"{rules}\n\n{habits}\n\n=====\n\n{text}" if habits else f"{rules}\n\n=====\n\n{text}"

    @staticmethod
    def conductor_session() -> str:
        """`start_session("conductor")`: a chat on conductor itself, no project and no signal.
        What it reads at start, in one return: planner.md, conductor's reports past the
        planner's mark, the ledger, planner-notes and HANDOFF *Open*."""
        rules = rd._text(rd.ROOT / rd.PLANNER_FILES["planner"]) or "planner.md doesn't read"   # whole, as start_session
        reads = [(f"===== {title}\n\n" + rd.read(None, what)[0]) for title, what in (
            ("Conductor reports", "conductor-report"), ("Ledger", "ledger"), ("planner-notes.md", "planner-notes"),
            ("HANDOFF.md › Open", "handoff"))]
        return "\n\n".join([rules, *reads])

    def queue_item(self, cfg: config_mod.Config, a: dict) -> str:
        repo = self.repo(cfg, a.get("repo") or "")
        name = (a.get("name") or "").strip().removesuffix(".md")
        if not SLUG_RE.match(name):
            raise Refused(f"name {name!r}: a slug (`fix_menu`) or NNN_slug, letters, digits, _ . -")
        held = bool(a.get("held"))
        meta = {"repo": repo, **{k: v for k, v in (a.get("meta") or {}).items() if k != "repo"}}
        folder = cfg.path("proposed") if held else cfg.path("queue", repo)
        if not items.NAME_RE.match(name):
            existing = [p.stem for p in [*items.item_files(cfg.path("queue", repo)), *items.item_files(cfg.path("proposed"))]
                        if p.stem.split("_", 1)[-1] == name]
            name = existing[0] if len(existing) == 1 else queue_name(cfg, self.view(cfg), repo, name)
        path, body = folder / f"{name}.md", a.get("body")
        other = (cfg.path("queue", repo) if held else cfg.path("proposed")) / f"{name}.md"
        if other.is_file():
            raise Refused(f"{name} is {'queued' if held else 'proposed'} already: rewrite it there "
                          f"(held={str(not held).lower()}), or signal `approve:` / `cancel:`")
        if not (body or "").strip() and (path.is_file() or not meta.get("template")):   # a new template needs none
            meta, body = self.queued_text(cfg, path, repo, a.get("meta") or {})
        self.check_images(cfg, meta.get("images"))
        self.check_waits_for(cfg, meta if held else a.get("meta") or {}, held)
        deps = meta.get("depends_on")
        if not held and deps and (late := state.later_in_queue(
                self.view(cfg), repo, name, deps if isinstance(deps, list) else [deps])):
            names = ", ".join(dep.split("/", 1)[1] for _, dep in late)
            raise Refused(f"depends_on {', '.join(f'`{r}`' for r, _ in late)} names {names}, later in {repo}'s queue "
                          f"than {name}: it would hold forever. Nothing was written. Queue it after {names} instead "
                          f"(a slug `name` is numbered last; same-repo order already serializes, so drop depends_on), "
                          f"or put {names} first with a signal `reorder: {repo} <the items in their new order>`")
        text = item_text(meta, body or "")
        if path.is_file():
            self.check_rewrite(cfg, path, repo, text, held)
        self.mark(cfg, path)
        ms = write_file(path, text)
        return self.wait(cfg, cfg.rel(path), ms) + warn(body or "", meta)

    def check_rewrite(self, cfg: config_mod.Config, path: Path, repo: str, text: str, held: bool) -> None:
        """Refuse, before it is written, a rewrite the daemon would find invalid."""
        item = items.parse(path, repo, text)
        if not held:
            with closing(EventLog(cfg.events_db)) as log:
                state.check_items(cfg, log, state.scan(cfg, log), [item])
        if item.errors:
            raise Refused(f"{'; '.join(item.errors)}. Nothing was written: {path.stem} is as it was")

    @staticmethod
    def check_waits_for(cfg: config_mod.Config, meta: dict, held: bool) -> None:
        """`waits_for` is a held item's, and names an item that exists (docs/held-items.md)."""
        if (ref := meta.get("waits_for")) is None:
            return
        if not held:
            raise Refused("`waits_for` is for a held item (`held: true`): in the queue it would hold nothing; "
                          "nothing was written")
        if isinstance(ref, str) and items.WAITS_RE.match(ref.strip()) and (why := waits.problem(cfg, ref.strip())):
            raise Refused(f"{why}; nothing was written")     # a malformed one: the daemon's receipt says so

    def queued_text(self, cfg: config_mod.Config, path: Path, repo: str, change: dict) -> tuple[dict, str]:
        """A waiting item's front-matter with `change` made (None drops a key), and its body."""
        waiting = path.parent == cfg.path("proposed") or any(
            i.name == path.stem for i in self.view(cfg).queued.get(repo, []))
        if not change or not waiting or not path.is_file():
            raise Refused("no `body`: that changes only the front-matter (`meta`) of an item still waiting, and "
                          + (f"{cfg.rel(path)} is not one; a new item needs `body`" if change else "`meta` is empty")
                          + "; nothing was written")
        try:
            meta, body = split_front_matter(read_text(path))
        except (OSError, UnicodeDecodeError, FrontMatterError) as exc:
            raise Refused(f"{cfg.rel(path)} doesn't read ({exc}): send `body` too; nothing was written") from None
        return {k: v for k, v in {**meta, **change, "repo": repo}.items() if v is not None}, body

    def amend(self, cfg: config_mod.Config, a: dict) -> str:
        view = self.view(cfg)
        live = sorted({*items.proposed(cfg), *view.running, *view.staged, *(i.id for q in view.queued.values() for i in q)})
        ref = a.get("item") or ""
        hits = sorted({h for r in cfg.repos for h in items.ref_matches(ref, r, live)})
        if len(hits) != 1:
            raise Refused(f"{ref!r} is ambiguous: {', '.join(hits)}" if hits else
                          f"no held, queued, staged or running item {ref!r}; a correction to finished work is a new item")
        names, errs = self.check_images(cfg, a.get("images")), []
        pickers = items.pick_names(a["needs_pick"], errs) if a.get("needs_pick") not in (None, "", []) else []
        if why := errs[0] if errs else picks.unsaved(cfg, view, pickers):
            raise Refused(f"{why}; nothing was written")
        try:
            path = actions.amend(cfg.control, hits[0], a.get("text") or "", by=BY, before=self.marker(cfg),
                                 answers=a.get("answers"), images=names, needs_pick=pickers)
        except ValueError as exc:
            raise Refused(str(exc)) from None
        return self.wait(cfg, cfg.rel(path)) + warn(a.get("text") or "")

    @staticmethod
    def check_images(cfg: config_mod.Config, value) -> list[str]:
        """An `images` list: names well formed and every file saved in the control folder's `images/`."""
        if value in (None, [], ""):
            return []
        errs: list[str] = []
        names = items.image_names(value, errs)
        if errs:
            raise Refused(errs[0])
        if gone := images.missing(cfg.control, names):
            raise Refused(f"images not saved yet: {', '.join(gone)}. Commit each over the file bridge to "
                          f"{cfg.control / images.DIR}\\<name> first (planner.md, *Images*); nothing was written")
        return names

    def signal(self, cfg: config_mod.Config, a: dict) -> str:
        lines = a.get("lines") or []
        lines = [lines] if isinstance(lines, str) else lines
        lines = [ln.strip() for chunk in lines for ln in str(chunk).splitlines() if ln.strip()]
        lines = [ln for ln in lines if not ln.lower().startswith("by:")]
        if not lines:
            raise Refused("no signal lines")
        path = actions.write_signal(cfg.control, *lines, by=BY, before=self.marker(cfg))
        got = self.wait(cfg, cfg.rel(path))
        if got.startswith("accepted") and any(ln.lower().startswith("review:") for ln in lines):
            got += "\n\n=====\n\n" + rd.read(cfg, "review")[0]      # review.md itself: no second call
        return got

    def answer(self, cfg: config_mod.Config, a: dict) -> str:
        q = questions.find(cfg.control, a.get("question") or "")
        if q is None:
            open_qs = [x.id for x in questions.scan(cfg.control) if x.is_open]
            raise Refused(f"no question {a.get('question')!r}; open: {', '.join(open_qs) or 'none'}")
        if not (a.get("text") or "").strip():
            raise Refused("the answer is empty")
        self.mark(cfg, q.answer_path)
        questions.write_answer(q, a["text"], by=BY)
        return self.wait(cfg, cfg.rel(q.answer_path))

    def park(self, cfg: config_mod.Config, a: dict) -> str:
        repo = self.repo(cfg, a.get("repo") or "")
        line = " ".join((a.get("line") or "").split()).removeprefix("- ")
        op = (a.get("op") or "add").strip().lower()
        if op in ("remove", "replace"):        # the daemon changes the file, by a `park:` signal
            match = " ".join((a.get("match") or "").split())
            if not match or "=>" in match:
                raise Refused(f"{op} needs `match`: a piece of one waiting line (without `=>`)")
            if op == "replace" and not line:
                raise Refused("replace needs `line`: the new line")
            return self.signal(cfg, {"lines": [f"park: {repo} {op} {match}" + (f" => {line}" if op == "replace" else "")]})
        if op != "add":
            raise Refused(f"op {op!r}: add (the default), remove or replace")
        if not line:
            raise Refused("the parked line is empty")
        path = cfg.path("parked", f"{repo}.md")
        old = rd._text(path) or ""
        self.mark(cfg, path)
        ms = write_file(path, old + ("" if not old or old.endswith("\n") else "\n") + f"- {line}\n")
        return self.wait(cfg, cfg.rel(path), ms)

    def memory_note(self, cfg: config_mod.Config, a: dict) -> str:
        """A request the daemon carries out (`memory_notes`): the file, then its receipt."""
        repo = self.repo(cfg, a.get("repo") or "")
        meta = {"repo": repo, "note": (a.get("note") or "").strip().removesuffix(".md"),
                "op": (a.get("op") or "").strip().lower()}
        if meta["op"] == "read":                # read here, no request (the note is a local file)
            try:
                return memory_notes.read(cfg.repos[repo], meta["note"])
            except memory_notes.NoteRefused as exc:
                raise Refused(str(exc)) from None
        if a.get("description"):
            meta["description"] = " ".join(str(a["description"]).split())
        if a.get("edits"):
            meta["edits"] = [{"old": e.get("old") or "", "new": e.get("new") or ""} for e in a["edits"]]
        s = stamp()
        path = fresh(cfg, lambda n: f"{memory_notes.ROOT}/{s}-{n:03d}.md")
        self.mark(cfg, path)
        write_file(path, item_text(meta, a.get("body") or ""))
        return self.wait(cfg, cfg.rel(path))

    def tracked_file(self, cfg: config_mod.Config, rel: str, tracked: set[str], new_ok: bool = False) -> str:
        """`rel` checked: a tracked control file (or one of `EDITABLE`); with `new_ok`, also a
        new `.md` file that doesn't exist yet (a move's destination)."""
        rel = (rel or "").replace("\\", "/").strip("/")
        fresh = new_ok and rel.endswith(".md") and not (cfg.control / rel).exists()
        try:
            request._check_target(rel)
        except request.RequestError as exc:
            raise Refused(str(exc)) from None
        if rel not in tracked and rel not in EDITABLE and not fresh:
            raise Refused(f"{rel!r} is not a tracked control file"
                          + (" (nor a new .md file)" if new_ok else
                             "; to create a new top-level .md, send its whole text as `content`") + "; tracked: "
                          + ", ".join(sorted(t for t in tracked if t.endswith((".md", ".toml")))[:20]))
        return rel

    def edit_state(self, cfg: config_mod.Config, a: dict) -> str:
        tracked = set(git.ls_files(cfg.control))
        # `content` may create a new top-level .md; a folder's files are the daemon's.
        name = (a.get("file") or "").replace("\\", "/").strip("/")
        rel = self.tracked_file(cfg, name, tracked, new_ok=a.get("content") is not None and "/" not in name)
        content, append, delete = a.get("content"), a.get("append"), a.get("delete") is True
        parts = {k: ops for k in ("sections", "bullets", "edits") if (ops := op_list(a, k))}
        if append is not None:
            parts["append"] = [{"body": str(append), "section": str(a.get("section") or "")}]
        if (content is not None) + delete + bool(parts) != 1:
            raise Refused("`content` (the whole file) and `delete: true` each go alone in a call; otherwise give at "
                          "least one of `edits` (old/new pairs), `sections` (section operations), `bullets` "
                          "(bullet operations) and `append` (text to add), together if you like")
        if delete:
            try:
                request.check_delete(rel)
            except request.RequestError as exc:
                raise Refused(str(exc)) from None
            if rel not in tracked:
                raise Refused(f"{rel} is not tracked: nothing to delete")
            return self.send_request(cfg, {}, {}, " ".join((a.get("message") or f"{Path(rel).stem}: deleted").split()),
                                     deletes=[rel])
        if a.get("section") and append is None:
            raise Refused("`section` goes with `append`; a section operation is `sections`")
        current = rd._text(cfg.control / rel)
        pairs: dict[str, list[tuple[str, str]]] = {}
        whole: dict[str, str] = {}
        said, pieces = "planner edit", []       # `pieces`: edits whose `old` was a piece of a line
        if parts:
            if current is None:
                raise Refused(f"{rel} doesn't exist yet: " + (
                    "nothing to take sections from" if "sections" in parts else
                    "no bullets to change" if "bullets" in parts else "send `content` to create it"))

            def dest(to: str) -> tuple[str, str]:
                to = self.tracked_file(cfg, to, tracked, new_ok=True)
                return to, rd._text(cfg.control / to) or ""
            pairs, whole, said, pieces = state_edits(rel, current, parts, dest)
        else:
            whole[rel] = content if content.endswith("\n") else content + "\n"
            shrink_guard(rel, current, whole[rel], a.get("shrink"))
        default = f"{Path(rel).stem}: {said}"
        if all(request.apply_edits(rd._text(cfg.control / t) or "", t, p) == rd._text(cfg.control / t)
               for t, p in pairs.items()) and all(rd._text(cfg.control / t) == text for t, text in whole.items()):
            return f"no change: {', '.join([*pairs, *whole])} already read(s) that way; nothing written"
        said = self.send_request(cfg, pairs, whole, " ".join((a.get("message") or default).split()))
        if pieces and not said.startswith("REFUSED"):
            said += (f"\nedit{'s' if len(pieces) > 1 else ''} {', '.join(pieces)}: replaced only the piece "
                     "given, the rest of its line kept")
        return said

    def send_request(self, cfg: config_mod.Config, pairs: dict[str, list[tuple[str, str]]],
                     whole: dict[str, str], message: str, deletes: list[str] = ()) -> str:
        """One request (`request.py`): edit blocks for `pairs` (applied by the daemon against the
        live copy), whole files for `whole` (written before `request.md`), `deletes` removed;
        marked, waited for."""
        if any(_marker(t) for ps in pairs.values() for p in ps for t in p):
            for t, ps in pairs.items():         # a conflict marker in the text: those go whole
                whole[t] = request.apply_edits(rd._text(cfg.control / t) or "", t, ps)
            pairs = {}
        now = datetime.now()
        d = fresh(cfg, lambda n: f"requests/{now:%Y%m%d-%H%M}-mcp{now:%S}{n:03d}")
        self.mark(cfg, d)
        for t, text in whole.items():           # whole files first, request.md last
            write_file(d / t, text)
        blocks = "".join(f"<<<<<<< {t}\n{old}=======\n{new}>>>>>>>\n" for t, ps in pairs.items() for old, new in ps)
        head = yaml.safe_dump({"targets": [*pairs, *whole, *deletes], "message": message,
                               **({"delete": list(deletes)} if deletes else {})}, sort_keys=False, allow_unicode=True)
        write_file(d / "request.md", f"---\n{head}---\n{blocks}")
        return self.wait(cfg, cfg.rel(d))

    def conductor_note(self, a: dict) -> str:
        kind = a["kind"]
        if kind in ("conductor_prompt", "prompt_support"):
            name = (a.get("name") or "").removesuffix(".md")
            body = a.get("body") or ""
            # the project's real name (`my-game`) maps to the file name's form (`my_game`),
            # so a hyphen is never refused after the body is sent
            project = re.sub(r"[^A-Za-z0-9_]+", "_", (a.get("project") or "conductor").strip()).strip("_")
            if not SLUG_RE.match(name) or not body.strip():
                raise Refused("give `name` (a slug) and `body`")
            if kind == "prompt_support":
                path = rd.ROOT / "prompts" / "support" / (a.get("name") or "")
                if "/" in a.get("name", "") or "\\" in a.get("name", ""):
                    raise Refused("a support file's name is a bare file name")
            else:
                if not project:
                    raise Refused(f"project {a.get('project')!r}: no letters or digits to name the file by")
                path = rd.ROOT / "prompts" / "inbox" / f"{stamp()}-{project}-{name}.md"
            write_file(path, body.rstrip() + "\n")
            return f"wrote {path.relative_to(rd.ROOT).as_posix()} (no receipt: Matt runs it with \"run next prompt\")"
        text = " ".join((a.get("text") or "").split()).removeprefix("- ")
        if not text:
            raise Refused("give `text`")
        if kind == "reviewed_mark":
            path = rd.ROOT / "planner-notes.md"
            old = rd._text(path) or ""
            line = f"Last report reviewed by the planner: {text}"
            new = re.sub(r"^Last report reviewed by the planner: .*$", line, old, count=1, flags=re.M)
            write_file(path, new if new != old or line in old else old.rstrip("\n") + f"\n\n{line}\n")
            return f"planner-notes.md: {line}"
        path, heading = ((rd.ROOT / "planner-notes.md", "## For HANDOFF Open") if kind == "planner_note"
                         else (rd.ROOT / "planner-ideas.md", "## Waiting on evidence"))
        write_file(path, insert_under(rd._text(path) or "", heading, f"- {text}"))
        return f"{path.name}: added under {heading.removeprefix('## ')}"


# ----------------------------------------------------------------- prompt checks
# A prompt asking to write under ~/.claude, which the hook refuses every executor.
HOME_CLAUDE_RE = re.compile(r"~[/\\]\.claude\b|\.claude[/\\](projects|memory|CLAUDE\.md)|\bmemory note", re.I)
FARM_RE = re.compile(r"farm-seeds|\bremote workers?\b", re.I)


def warn(text: str, meta: dict | None = None) -> str:
    """WARNING lines for a prompt or amendment that asks what its executor can't do."""
    out = []
    if HOME_CLAUDE_RE.search(text):
        out.append("WARNING: this asks the executor to write under ~/.claude (memory or a CLAUDE.md), which the hook "
                   "refuses every item: change an executor memory note with `memory_note` instead")
    # A body naming farm-seeds or remote workers farms, readonly or not (`remote.wants`);
    # only `remote: false` keeps such a body off the farm.
    if meta and meta.get("remote") is False and FARM_RE.search(text):
        out.append("WARNING: `remote: false` keeps this item off the farm, and it names farm-seeds or remote "
                   "workers: drop the flag (rewrite it with the same name)")
    return "".join(f"\n{w}" for w in out)


def serve(server: PlannerServer, stdin=None) -> int:
    """Newline-delimited JSON-RPC from stdin, each call handed to `server.submit`; at stdin's
    end, every call taken is answered before this returns."""
    stdin = stdin or sys.stdin
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            server.error(None, -32700, "parse error")
            continue
        for m in (msg if isinstance(msg, list) else [msg]):
            if isinstance(m, dict):
                server.submit(m)
    server.drain()
    return 0


def private_stdio():
    """The protocol's pipes as private copies, fds 0 and 1 pointed at NUL. On Windows a
    child started on a call's thread (git) inherits the std handles, and doing so blocks
    while another thread reads the stdin pipe: a call that runs git while the main
    thread waits for the next line never finishes. A child's stray output can't
    reach the protocol either."""
    sys.stdout.flush()
    fin, fout = os.dup(0), os.dup(1)            # non-inheritable copies
    nul_in, nul_out = os.open(os.devnull, os.O_RDONLY), os.open(os.devnull, os.O_WRONLY)
    os.dup2(nul_in, 0)
    os.dup2(nul_out, 1)
    os.close(nul_in)
    os.close(nul_out)
    if os.name == "nt":                         # the CRT's dup2 doesn't always move the Win32 std handles
        import ctypes
        import msvcrt
        k32 = ctypes.windll.kernel32
        k32.SetStdHandle(-10, msvcrt.get_osfhandle(0))
        k32.SetStdHandle(-11, msvcrt.get_osfhandle(1))
    stdin = open(fin, "r", encoding="utf-8", newline=None)
    stdout = open(fout, "w", encoding="utf-8", newline="\n")
    sys.stdin = open(os.devnull, encoding="utf-8")
    sys.stdout = sys.stderr                     # a stray print can't corrupt the protocol
    return stdin, stdout


def main(controls: list[str] | None = None) -> int:
    stdin, stdout = private_stdio()
    return serve(PlannerServer([Path(c) for c in controls or []], out=stdout), stdin)
