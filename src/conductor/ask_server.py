"""The `ask` MCP server: one stdio server per executor, launched by Claude Code from the
`--mcp-config` conductor writes for the item.

    python -m conductor.ask_server --control <folder> --item <repo/NNN_name> --default-minutes 10

Six tools. `ask(question, options?, default?, block?)` writes the question file, then
holds the tool call open until the question resolves: an answer file appears, or (with
a default and `block` false) the default deadline passes; a message for the item hands
the call back early with the question still open, and `ask(resume=<id>)` waits on. `progress(note, eta?, done?,
remaining?, outline?)` appends a progress line (`talk.record_progress`) and returns at once; it
hands out no waiting message (the PostToolUse hook after it does, on the lead's call only).
`wait(minutes?)` is how a paused item idles: it returns once a message waits for the item
(the hook after it delivers it) or the minutes pass. `wait_for(path | pid | log + line | agent,
every?, minutes?)` replaces an executor's shell polls: it checks every ~50s and returns when the
target changes, a message waits, the subagent `agent` names finishes or already had (`launched.agents`;
only one it names, others counted in the return), the job `start` made for the `log` ends, or the
minutes pass, saying what changed. `start(command, log?)`
starts a long job detached (`procs.spawn_detached`), so it outlives the shell call, and
returns its pid at once, its own job or process group holding all it starts; `stop(pid)`
ends that whole group, and `wait_for(pid)` on it waits for the group. JSON-RPC 2.0 over
newline-delimited stdin/stdout; calls run on their own threads so `ping` and
`notifications/cancelled` are still served while one waits.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from . import git, launched, memory, procs, questions, talk, waitfor
from .util import clock, duration, now, parse_stamp

POLL_SECONDS = 1.0
# Claude Code aborts a tool call that sends no response or progress for 30 minutes
# (its MCP idle timeout), so a waiting ask reports progress well inside that.
PROGRESS_SECONDS = 60.0
SERVER_NAME = "conductor"
TOOL_NAME = "ask"
PROGRESS_NAME = "progress"
WAIT_NAME = "wait"
WAIT_FOR_NAME = "wait_for"
OUTLINE_ROWS = 12               # the preamble asks for ~8; a few more are taken, not refused
WAIT_MINUTES = 10               # `wait`'s default; at most WAIT_MAX_MINUTES, inside Claude Code's MCP idle timeout
WAIT_MAX_MINUTES = 20
WAIT_FOR_EVERY = 50             # seconds between `wait_for`'s checks of its target; mail is looked at each POLL_SECONDS
HARD_GRACE = 60                 # seconds past a wait's minutes before the supervisor answers for it
STUCK_SECONDS = 10              # a message waiting this long, the wait not handing back: answered for it
START_NAME = "start"
STOP_NAME = "stop"
SCRATCH = "out"                 # executor.SCRATCH: `start`'s default log folder

TOOL = {
    "name": TOOL_NAME,
    "description": (
        "Ask Matt (via the project's planner) a question and wait for the answer: the call holds "
        "your session until it returns, so start any background work first. Ask only "
        "when a wrong guess would waste real work or be hard to undo, or when the result rests "
        "on your reading of a scope line. Give `default` "
        "whenever a reasonable one exists: if nobody answers within the default window "
        "(minutes, set by conductor) the call returns the default and you carry on with it. "
        "Set `block` true only when every default would be worse than waiting; a blocking "
        "call waits until answered, however long, and that time does not count toward your "
        "time limit. With no default the call blocks. If `default` contradicts a line of the "
        "prompt or an amendment, start `question` with the line `default overrides prompt: "
        "<that line>`; a question naming an amendment without it is refused once, to check. A "
        "message from Matt arriving while you "
        "wait returns the call early with the question still open: act on the message, then "
        "call `ask` with `resume` set to the question's id to wait for its answer again."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "The question, self-contained: what you need decided and why."},
            "options": {"type": "array", "items": {"type": "string"}, "description": "Candidate answers, if any."},
            "default": {"type": "string", "description": "What you will do if nobody answers in time."},
            "block": {"type": "boolean", "description": "Wait until answered instead of falling back to the default.", "default": False},
            "design": {"type": "boolean", "default": False, "description": (
                "Use it whenever your `default` (needed) is safe to carry on with, and always for a stated design "
                "principle. Returns at once, you carry on with the default, his answer comes later as a message.")},
            "resume": {"type": "string", "description": ("The id of your own question a message cut short: wait for "
                                                          "its answer again (its default and deadline stand; give no other field).")},
        },
    },
}

PROGRESS_TOOL = {
    "name": PROGRESS_NAME,
    "description": (
        "Tell Matt how this item is going, in one short line; returns at once. Call it at "
        "the start (with a first `eta` as soon as you can estimate one), at real milestones, "
        "and whenever your estimate changes materially; never as chatter. Also the way to "
        "answer a message Matt sent you while you work. With `outline` it also posts your "
        "remaining sections with finish times (see the preamble's Outline rule)."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "note": {"type": "string", "description": "What is happening, one line."},
            "eta": {"type": "string", "description": ("When you expect to finish: a clock time (5:40pm) or a duration "
                                                      "(25m), its source in brackets after it: first 5:40pm (by steps), your outline's "
                                                      "steps summed, revised per step, (by rate) once a few are done; "
                                                      "(to the cap) only when you expect to use the whole time limit.")},
            "done": {"type": "number", "description": "Units done so far, when the work has countable units."},
            "remaining": {"type": "number", "description": "Units still to do."},
            "outline": {
                "type": "array", "maxItems": OUTLINE_ROWS,
                "description": ("Your remaining plan, coarse: every section of this item in order, the "
                                "report last, at most 8 rows. Titles a few words, a rough finish time "
                                "each, finished ones `done`. No descriptions; `note` may be left out."),
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "A few words."},
                        "eta": {"type": "string", "description": "Local clock time this section should finish (11:05am)."},
                        "done": {"type": "boolean", "default": False},
                    },
                    "required": ["title", "eta"],
                },
            },
            "answered": {"type": "string", "description": ("The id of your open question a message just answered: "
                                                           "closes it, so it no longer waits for Matt.")},
        },
    },
}


WAIT_TOOL = {
    "name": WAIT_NAME,
    "description": (
        "Wait, doing nothing, until a message from conductor arrives (or `minutes` pass); it is "
        "delivered as soon as this call returns. Use it only when conductor tells you to wait "
        "(a pause); never to wait for anything else."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "minutes": {"type": "number", "description": f"At most this long (default {WAIT_MINUTES}, "
                                                         f"at most {WAIT_MAX_MINUTES}); then call it again."},
        },
    },
}


WAIT_FOR_TOOL = {
    "name": WAIT_FOR_NAME,
    "description": (
        "Wait for background work without polling: until `path` exists, `pid` exits, or a line "
        "matching `line` appears in `log`. Give one of `path` or `log`, or `pid` alone; a `pid` "
        "beside either is the process doing the work, and its exit ends the wait too, with how "
        "things stand. A `log` that `start` opened needs no `pid`: its job's exit ends the wait, with the exit code and "
        "last lines. A `log` also ends the wait on a line matching `fail`, or when it still doesn't exist after about "
        "a minute and nothing is known to be writing it. Returns "
        "with what changed, or early for a message from conductor (delivered as the call "
        "returns), or after `minutes` with how things stand; then call it again if you still "
        "need to. To wait on a background subagent, give `agent` (its id, or \"any\"), alone or "
        "beside another target, with `minutes` near its expected length: only that one finishing "
        "returns early, at once if it already has; others (a Workflow's own agents) are counted in the return. To wait "
        "for its next finish, resume it with SendMessage first. Never a `path` "
        "nothing will write. `pid` is a Windows pid: Git Bash's `$!` is not one, so there use a `log` line "
        "or a marker `path` the command writes last."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "path": {"type": "string", "description": "A file or folder to wait for, absolute or relative to your working directory."},
            "pid": {"type": "integer", "description": "A process to wait out; beside `path` or `log`, the one doing the work."},
            "log": {"type": "string", "description": ("A log file to read, absolute or relative to your working directory; "
                                                      "lines already in it count unless `fresh`.")},
            "fresh": {"type": "boolean", "default": False, "description": (
                "With `log`: only lines your earlier `wait_for` on this log hasn't read (on the first, lines written "
                "after this call). For a relaunched job whose old done line is still in the log.")},
            "line": {"type": "string", "description": "With `log`: the regular expression a line must match."},
            "fail": {"type": "string", "description": ("With `log`: a line matching this regular expression ends the wait as "
                                                        "a failure (default: a failure line: `panicked`, a line starting "
                                                        "`error`, `error:` / `error[E…]:`, an `XxxError`, `FAILED`, "
                                                        "a line starting `ERROR`, a traceback; not a word like "
                                                        "`..._is_an_error_...` in a test name; \"\" for none).")},
            "agent": {"type": "string", "description": ("A background subagent's id (from the Agent call's result), "
                                                        "or \"any\" (the next to finish; returns at once when none is running).")},
            "every": {"type": "number", "description": f"Seconds between checks (default {WAIT_FOR_EVERY})."},
            "minutes": {"type": "number", "description": f"At most this long (default and most: {WAIT_MAX_MINUTES})."},
        },
    },
}


# A job started with Git Bash `&` dies with its shell call; `start` detaches it.
START_TOOL = {
    "name": START_NAME,
    "description": (
        "Start a long job (a farm, a sweep, a build or test run that may pass 10 minutes) so it "
        "outlives your shell, and return at once. A Git Bash `&`, `nohup` or a `run_in_background` "
        "command dies when Claude Code ends or reaps that shell; this one is started detached by "
        "conductor (no parent, own process group), at below-normal priority, in your working "
        "directory (or `cwd`, a folder under it: a `vite preview` for `web/` gives `cwd: \"web\"`; your shell's "
        "own `cd` does not carry over), stdin closed, output to `log` (a fresh file: one already there moves aside). Returns its Windows pid: wait with "
        "`wait_for` (`pid`, plus `log` and `line` for its done line), which counts it running while anything "
        "it started still works (an idle leftover doesn't count) and gives its exit code. Stop it with `stop` (its pid) before you finish, never `kill` or `taskkill`: those end "
        "only its shell, and what it ran goes on. What an item leaves running in its worktree is stopped when it ends."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": ("The command line, run by Git Bash as your Bash tool "
                                                          "runs it (`nice` not needed), in your working directory.")},
            "log": {"type": "string", "description": ("Its output file, relative to your working directory "
                                                      f"(default {SCRATCH}/<item>/<first word>-<time>.log), "
                                                      "never to `cwd`.")},
            "cwd": {"type": "string", "description": ("The folder it runs in, relative to your working directory "
                                                      "(default: that directory).")},
        },
        "required": ["command"],
    },
}


# A `kill` of a started job's pid ends only its bash wrapper; what it ran goes on.
STOP_TOOL = {
    "name": STOP_NAME,
    "description": (
        "Stop a job you started with `start`: everything it runs, what its shell started included (its own "
        "job on Windows, its process group elsewhere), and return once nothing of it is left, or name what "
        "survived. Use it, never `kill`/`taskkill` on the pid, which ends only the shell wrapper."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {"pid": {"type": "integer", "description": "The pid `start` returned."}},
        "required": ["pid"],
    },
}


def parse_outline(value) -> tuple[list[dict], str | None]:
    """The `outline` argument as stored rows ({title, eta, done}), or an error."""
    if not isinstance(value, list) or not value:
        return [], "`outline` must be a non-empty list of {title, eta, done} rows"
    if len(value) > OUTLINE_ROWS:
        return [], f"`outline` has {len(value)} rows; keep it coarse, at most 8"
    rows = []
    for n, row in enumerate(value, 1):
        if not isinstance(row, dict) or not isinstance(row.get("title"), str) or not row["title"].strip():
            return [], f"`outline` row {n} needs a `title`"
        done = row.get("done", False)
        if not isinstance(done, bool):
            return [], f"`outline` row {n}: `done` must be true or false"
        rows.append({"title": " ".join(row["title"].split())[:80],
                     "eta": " ".join(str(row.get("eta") or "").split())[:20], "done": done})
    return rows, None


def fresh_log(path: Path) -> Path | None:
    """`start` writes a fresh log: one already at `path` (an earlier item's or run's) moves
    aside to `<stem>.<its time><suffix>`."""
    try:
        if not path.is_file():
            return None
        aside = path.with_name(f"{path.stem}.{datetime.fromtimestamp(path.stat().st_mtime):%m%d-%H%M%S}{path.suffix}")
        path.replace(aside)
        return aside
    except OSError:
        return None


class Server:
    def __init__(self, control: Path, item: str, default_minutes: float, session_id: str | None,
                 out=sys.stdout, workdir: Path | None = None):
        self.control, self.item = control, item
        self.workdir = workdir or Path.cwd()
        self.default_minutes, self.session_id = default_minutes, session_id
        self.out = out
        self._lock = threading.Lock()
        self._cancel: dict = {}
        self._announced: set[str] = set()       # mail files an `ask` already returned early for
        self._away: dict[str, float] = {}       # question id → seconds spent off the call, on a message
        self._away_since: dict[str, float] = {}
        self._running: list[str] | None = None  # what it last heard runs beside it
        self._load_said: str | None = None      # the load stretch it was last cautioned about
        self._amend_checked: set[tuple] = set() # (question, default) already refused once (`_amendment_check`)
        self._log_read: dict[Path, int] = {}    # log → bytes its last `wait_for` read (`fresh`)
        self._siblings = self._sibling_heads()  # companion repos' HEADs at launch (`_landed`)
        self._started: dict[int, procs.Detached] = {}   # pid → what `start` started (`stop`, `wait_for`)
        self._jobs: list[tuple[Path, procs.Detached, str, float]] = []  # each `start`: log, job, command, when
        self._told: dict[str, int] = {}         # subagent id → how many of its finishes a `wait_for` has returned

    def send(self, obj: dict) -> None:
        with self._lock:
            self.out.write(json.dumps(obj) + "\n")
            self.out.flush()

    def reply(self, mid, result: dict) -> None:
        self.send({"jsonrpc": "2.0", "id": mid, "result": result})

    def error(self, mid, code: int, message: str) -> None:
        self.send({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}})

    # ------------------------------------------------------------- dispatch
    def handle(self, msg: dict) -> None:
        method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
        if method == "initialize":
            self.reply(mid, {
                "protocolVersion": params.get("protocolVersion", "2025-06-18"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": "1"},
            })
        elif method == "tools/list":
            self.reply(mid, {"tools": [TOOL, PROGRESS_TOOL, WAIT_TOOL, WAIT_FOR_TOOL, START_TOOL, STOP_TOOL]})
        elif method == "tools/call" and params.get("name") in (PROGRESS_NAME, START_NAME, STOP_NAME):
            fn = {PROGRESS_NAME: self.progress, START_NAME: self.start, STOP_NAME: self.stop}[params["name"]]
            try:
                text, is_error = fn(params.get("arguments") or {})
            except Exception as exc:      # never leave a call hanging on a bug
                text, is_error = f"{params['name']} failed: {exc}", True
            self.reply(mid, {"content": [{"type": "text", "text": text}], "isError": is_error})
        elif method == "tools/call":
            if params.get("name") not in (TOOL_NAME, WAIT_NAME, WAIT_FOR_NAME):
                self.error(mid, -32602, f"unknown tool {params.get('name')!r}")
                return
            cancel = threading.Event()
            self._cancel[mid] = cancel
            token = (params.get("_meta") or {}).get("progressToken")
            fn = {TOOL_NAME: self.ask, WAIT_NAME: self.wait, WAIT_FOR_NAME: self.wait_for}[params["name"]]
            threading.Thread(target=self._call, args=(mid, params.get("arguments") or {}, cancel, token, fn),
                             daemon=True).start()
        elif method == "notifications/cancelled":
            if ev := self._cancel.get(params.get("requestId")):
                ev.set()
        elif method == "ping":
            self.reply(mid, {})
        elif mid is not None:
            self.error(mid, -32601, f"method not found: {method}")
        # other notifications need no reply

    def _call(self, mid, args: dict, cancel: threading.Event, token=None, fn=None) -> None:
        fn = fn or self.ask
        if fn in (self.wait, self.wait_for):
            text, is_error = self._supervised(fn, args, cancel, token)
        else:
            text, is_error = self._run(fn, args, cancel, token)
        self._cancel.pop(mid, None)
        if text is not None:
            self.reply(mid, {"content": [{"type": "text", "text": text}], "isError": is_error})

    @staticmethod
    def _run(fn, args: dict, cancel: threading.Event, token) -> tuple[str | None, bool]:
        try:
            return fn(args, cancel, token)
        except Exception as exc:          # never leave a call hanging on a bug
            return f"{fn.__name__} failed: {exc}", True

    def _supervised(self, fn, args: dict, cancel: threading.Event, token) -> tuple[str | None, bool]:
        """A wait always hands back, by its minutes plus `HARD_GRACE` or `STUCK_SECONDS`
        after a message arrives, even when its body is stuck in a check or a child process."""
        minutes = args.get("minutes")
        if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or minutes <= 0:
            minutes = WAIT_MAX_MINUTES
        limit = min(minutes, WAIT_MAX_MINUTES) * 60 + HARD_GRACE
        out: list = []
        inner, done = threading.Event(), threading.Event()

        def body():
            out.append(self._run(fn, args, inner, token))
            done.set()
        threading.Thread(target=body, daemon=True).start()
        started, mail_since = time.time(), None
        while True:
            if done.wait(POLL_SECONDS):
                return out[0]
            if cancel.is_set():
                inner.set()
                return None, False
            at = time.time()
            try:
                fresh = [p.name for p in talk.pending(self.control, self.item) if p.name not in self._announced]
            except OSError:
                fresh = []
            mail_since = (mail_since or at) if fresh else None
            if mail_since is not None and at - mail_since >= STUCK_SECONDS:
                inner.set()
                self._announced.update(fresh)
                return ("A message from conductor is waiting: it reaches you as this call returns. Do what it says. "
                        "This wait was stuck and did not hand back on its own; poll what you were waiting on with "
                        f"a short check before you wait again.{self._clock()}"), False
            if at - started >= limit:
                inner.set()
                return (f"This wait gave no answer in {duration(at - started)} and conductor ended it. Check what you "
                        f"were waiting on with a short, bounded command before you wait again.{self._clock()}"), False

    # ------------------------------------------------------------- the tools
    def progress(self, args: dict) -> tuple[str, bool]:
        note, outline = args.get("note"), args.get("outline")
        entry = {}
        if outline is not None:
            rows, why = parse_outline(outline)
            if why:
                return why, True
            entry["outline"] = rows
        if note not in (None, "") or not outline:
            if not isinstance(note, str) or not note.strip():
                return "`note` must be a non-empty string (it may be left out only with an `outline`)", True
            entry["note"] = " ".join(note.split())[:500]
        if args.get("eta") not in (None, ""):
            entry["eta"] = str(args["eta"]).strip()[:80]
        for key in ("done", "remaining"):
            if args.get(key) is not None:
                if isinstance(args[key], bool) or not isinstance(args[key], (int, float)):
                    return f"`{key}` must be a number", True
                entry[key] = args[key]
        closed = ""
        if (ref := args.get("answered")) not in (None, ""):
            q, why = self._open_question(ref)
            if why:
                return why, True
            # A message answered an open ask: close it, or it sits open waiting on an answer already given.
            questions.resolve(q, "by_message", None, "executor",
                              reason="answered by a message" + (f": {entry['note']}" if entry.get("note") else ""))
            self._away_since.pop(q.id, None)
            closed = f" {q.id} is closed."
        talk.record_progress(self.control, self.item, entry)
        # Waiting mail is never handed out here: the server can't tell a helper's call from
        # the lead's, and a helper ignores it. The PostToolUse hook that
        # runs right after this call can (`talk.subagent_call`), so it delivers.
        return "Logged;" + closed + " carry on." + self._running_now(), False

    def start(self, args: dict) -> tuple[str, bool]:
        """Start `command` detached (`procs.spawn_detached`), below normal, in the working
        directory or `cwd` under it; return its pid and log at once. `log` stays relative to the
        working directory."""
        command, log, cwd = args.get("command"), args.get("log"), args.get("cwd")
        if not isinstance(command, str) or not command.strip():
            return "`command` must be a non-empty string", True
        if log not in (None, "") and not isinstance(log, str):
            return "`log` must be a path", True
        run_in = self.workdir
        if cwd not in (None, "", "."):
            if not isinstance(cwd, str) or Path(cwd).is_absolute() or ".." in Path(cwd.replace("\\", "/")).parts:
                return "`cwd` must be a folder relative to your working directory, inside it", True
            if not (run_in := self.workdir / cwd).is_dir():
                return f"`cwd` {cwd!r}: no such folder under {self.workdir}", True
        if not log:
            word = re.sub(r"[^A-Za-z0-9_-]+", "", Path(command.split()[0]).stem)[:20] or "job"
            log = f"{SCRATCH}/{self.item.rsplit('/', 1)[-1]}/{word}-{datetime.now():%H%M%S}.log"
        path = Path(log) if Path(log).is_absolute() else self.workdir / log
        moved = fresh_log(path)
        try:
            job = procs.spawn_detached(procs.shell_argv(command), run_in, path, below_normal=True, group=True)
        except OSError as exc:
            return f"could not start it: {exc}", True
        self._started[job.pid] = job
        self._jobs.append((path.resolve(), job, command, time.time()))
        aside = f" An older log there moved to {moved.name}." if moved else ""
        where = f" in {cwd}/" if run_in != self.workdir else ""
        return (f"Started{where}, pid {job.pid}, detached: it outlives your shell. Output: {log} (fresh).{aside} Wait with "
                f"`wait_for` (pid {job.pid}, log {log!r}, line <its done line>); stop it with `stop` (pid {job.pid})."
                + self._running_now()), False

    def stop(self, args: dict) -> tuple[str, bool]:
        """Stop a job `start` started, its whole group (`procs.stop_group`), and say whether
        anything survived. A pid it did not start gets a tree kill, said to reach less."""
        pid = args.get("pid")
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            return "`pid` must be the positive whole number `start` returned", True
        job = self._started.get(pid)
        if job is None:
            if not procs.alive(pid, None):
                return f"pid {pid} is not running, and it is not one `start` started in this session.", False
            procs.kill_tree(pid)
            left = procs.tree(pid)
            return ((f"pid {pid} was not started by `start` in this session: it and its descendants were killed"
                     + (f", but {len(left)} still run." if left else ".")
                     + " What it started that already left its tree is out of reach; check for it."), bool(left))
        before = procs.group_pids(job)
        left = procs.stop_group(job)
        if left:
            names = ", ".join(sorted(f"{procs.name(p)} ({p})" for p in left))
            return f"pid {pid}: {len(left)} process(es) still run after the stop: {names}.", True
        procs.release_group(job)
        self._started.pop(pid, None)
        return (f"Stopped pid {pid}: {len(before)} process(es) ended; nothing it started still runs."
                if before else f"pid {pid} had already ended, and nothing it started still runs.") + self._clock(), False

    def _open_question(self, ref) -> tuple[questions.Question | None, str | None]:
        q = questions.load(questions.qdir(self.control) / f"{ref.strip()}.md") if isinstance(ref, str) else None
        if q is None or q.item != self.item:
            return None, f"`answered`: no question {ref!r} of this item"
        if not q.is_open:
            return None, f"`answered`: {q.id} is already resolved ({q.result.get('outcome')})"
        return q, None

    def _running_now(self) -> str:
        """The wall clock and the time left to the cap (an executor that tells time by
        counting turns runs ahead), the preamble's *Running beside you now* line when
        what runs beside it changed, and the load caution once per sustained stretch."""
        return self._clock() + self._beside() + self._landed() + self._load_note()

    def _sibling_heads(self) -> dict[str, tuple[Path, str | None]]:
        """The project's other repos and their HEADs now: what `_landed` compares against."""
        from . import config as config_mod
        own = self.item.split("/", 1)[0]
        try:
            repos = config_mod.load(self.control, claim=False).repos
        except Exception:                # no config (a test's control): nothing to announce
            return {}
        return {name: (path, git.head(path)) for name, path in repos.items() if name != own}

    def _landed(self) -> str:
        """A commit landing in a companion repo while this item runs, said once on the next
        return."""
        if self._siblings is None:
            self._siblings = self._sibling_heads()
        out = []
        for name, (path, seen) in self._siblings.items():
            if not (head := git.head(path)) or head == seen:
                continue
            self._siblings[name] = (path, head)
            commits = git.commits_between(path, seen, head) if seen else []
            what = f" ({commits[0][1]})" if commits and commits[0][1] else ""
            more = f", {len(commits)} commits" if len(commits) > 1 else ""
            out.append(f"{name} {head[:9]}{what}{more}")
        return f" Landed beside you: {'; '.join(out)}." if out else ""

    def _clock(self) -> str:
        at = now()
        rec = talk.run_record(self.control, self.item)
        try:
            left = (parse_stamp(rec["deadline"]) - at).total_seconds() if rec and rec.get("deadline") else None
        except (TypeError, ValueError):
            left = None
        if left is None or rec.get("template") in ("watch", "emergency"):
            return f" Now {clock(at)}."
        cap = f"{duration(left)} left to the cap" if left > 0 else "past the cap"
        return f" Now {clock(at)}, {cap}{' (paused: the cap moves on)' if rec.get('paused_at') else ''}."

    def _load_note(self) -> str:
        high = memory.load_high(self.control / ".conductor")
        if not high or high.get("since") == self._load_said:
            return ""
        self._load_said = high.get("since")
        return (f" The box is short of threads ({high.get('free')} free, since {memory.clock(high.get('since'))}): "
                "a rate or timing read now is inflated; don't set a budget from it.")

    def _beside(self) -> str:
        if self._running is None:
            self._running = talk.told_beside(self.control, self.item)
        if self._running is None:                   # a watch, or no run record
            return ""
        now = talk.running_beside(self.control, self.item)
        if now == self._running:
            return ""
        self._running = now
        return f" Running beside you now: {', '.join(now) or 'nothing'}."

    def _resume(self, ref) -> tuple[questions.Question | None, str | None]:
        if not isinstance(ref, str) or not ref.strip():
            return None, "`resume` must be the id of your open question"
        q = questions.load(questions.qdir(self.control) / f"{ref.strip()}.md")
        if q is None or q.item != self.item:
            return None, f"no question {ref.strip()!r} of this item to resume"
        if q.design:
            return None, f"{q.id} is a design question: carry on with its default, there is nothing to wait for"
        if (since := self._away_since.pop(q.id, None)) is not None:
            self._away[q.id] = self._away.get(q.id, 0.0) + time.time() - since
        questions.set_away(q, False)
        return q, None

    def _amendment_check(self, question: str, default: str | None, block: bool) -> str | None:
        """A takeable default beside a named amendment, unflagged, is refused once: only the
        executor can tell a contradiction, so the same call again goes through."""
        key = (question, default)
        if block or default is None or key in self._amend_checked or not questions.unflagged_amendment(question, default):
            return None
        self._amend_checked.add(key)
        return ("This question names an amendment and has no `default overrides prompt:` line. Check your default "
                "against the amendment. If it contradicts it (a number or a line), start `question` with "
                "`default overrides prompt: <that line>`; if it doesn't, make the same call again.")

    def ask(self, args: dict, cancel: threading.Event, token=None) -> tuple[str | None, bool]:
        if args.get("resume") is not None:
            q, why = self._resume(args["resume"])
            if why:
                return why, True
        else:
            question = args.get("question")
            if not isinstance(question, str) or not question.strip():
                return "`question` must be a non-empty string", True
            options = args.get("options") or []
            if not isinstance(options, list) or not all(isinstance(o, str) for o in options):
                return "`options` must be a list of strings", True
            default = args.get("default")
            if default is not None and not isinstance(default, str):
                return "`default` must be a string", True
            default = default.strip() if default and default.strip() else None
            block, design = args.get("block", False), args.get("design", False)
            if not isinstance(block, bool) or not isinstance(design, bool):
                return "`block` and `design` must be true or false", True
            if design and (block or default is None):
                return "`design` needs a `default` to carry on with, and no `block`", True
            if why := self._amendment_check(question, default, block):
                return why, True
            q = questions.create(self.control, self.item, question, options, default, block,
                                 self.default_minutes, self.session_id, design)
            if design:
                return (f"{q.id} is held for Matt. Carry on with your default now: {default}\nHis answer, whenever "
                        "it comes, reaches you as a message; there is nothing to wait for."), False
        deadline = datetime.fromisoformat(q.deadline).timestamp() if q.deadline else None
        started = last_progress = time.time()
        while True:
            if token is not None and time.time() - last_progress >= PROGRESS_SECONDS:
                last_progress = time.time()
                self.send({"jsonrpc": "2.0", "method": "notifications/progress", "params": {
                    "progressToken": token, "progress": round(last_progress - started),
                    "message": f"waiting for an answer to {q.id}"}})
            away = {"away_seconds": round(self._away[q.id])} if self._away.get(q.id) else {}
            if cancel.is_set():
                questions.resolve(q, "cancelled", None, "server", reason="the tool call was cancelled", **away)
                return None, False
            q = questions.load(q.path) or q
            if q.result:
                return f"{self._text(q)}\n{self._clock().strip()}", q.result.get("outcome") not in ("answered", "default")
            answer = questions.read_answer(q)
            if answer is not None:
                questions.resolve(q, "answered", answer, "server", **away)
                continue
            if deadline is not None and time.time() >= deadline:
                questions.resolve(q, "default", q.default, "server", **away)
                continue
            # A message is never an answer: the call hands back so the hook after it delivers
            # the message, and the question stays open for `resume`. Each mail file cuts a wait
            # short once, so a helper's ask (the hook never delivers to one) can't spin.
            if fresh := [p.name for p in talk.pending(self.control, self.item) if p.name not in self._announced]:
                self._announced.update(fresh)
                self._away_since[q.id] = time.time()
                questions.set_away(q, True)
                return self._cut_short(q), False
            time.sleep(POLL_SECONDS)

    def _cut_short(self, q: questions.Question) -> str:
        when = (f"its default still applies at {clock(q.deadline)}"
                if q.deadline else "it blocks until answered")
        return (f"{q.id} is still open: nobody has answered it. A message from conductor is waiting and "
                f"reaches you as this call returns. Act on it (it is not the answer), then call `ask` with "
                f"`resume: \"{q.id}\"` to wait for the answer again; {when}.{self._clock()}")

    def wait(self, args: dict, cancel: threading.Event, token=None) -> tuple[str | None, bool]:
        """Return once a message waits in the item's mailbox (the PostToolUse hook right
        after this call delivers it), or after `minutes`."""
        minutes = args.get("minutes", WAIT_MINUTES)
        if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or minutes <= 0:
            return "`minutes` must be a positive number", True
        started = last_progress = time.time()
        end = started + min(minutes, WAIT_MAX_MINUTES) * 60
        while not cancel.is_set():
            if talk.pending(self.control, self.item):
                return ("A message from conductor is waiting: it reaches you as this call returns. Do what it says."
                        + self._clock()), False
            if time.time() >= end:
                return ("No message yet. If conductor told you to wait, call `wait` again; do nothing else."
                        + self._clock()), False
            if token is not None and time.time() - last_progress >= PROGRESS_SECONDS:
                last_progress = time.time()
                self.send({"jsonrpc": "2.0", "method": "notifications/progress", "params": {
                    "progressToken": token, "progress": round(last_progress - started), "message": "waiting"}})
            time.sleep(POLL_SECONDS)
        return None, False

    def wait_for(self, args: dict, cancel: threading.Event, token=None) -> tuple[str | None, bool]:
        """Return when the target changes, a message waits (once per mail file, as `ask`: a
        helper's call must not spin on mail the hook won't give it), or after `minutes`."""
        target, why = waitfor.target(args, self.workdir, self._log_read, self._started)
        if why:
            return why, True
        if isinstance(target, waitfor.LogTarget):       # no `pid` given
            target = self._with_writer(target)
        try:
            return self._wait_for(target, args, cancel, token)
        finally:
            if log := waitfor.log_of(target):       # a `fresh` wait on it later starts here
                self._log_read[log.path.resolve()] = log.consumed

    def _with_writer(self, target: waitfor.LogTarget):
        """A log wait with no `pid`: the newest `start` job for that log ends it, unless something
        launched since writes there too; with no such job, a file that never appears does."""
        log = target.path.resolve()
        job, since = next(((j, at) for p, j, _, at in reversed(self._jobs) if p == log), (None, 0.0))
        if job:
            later = [c for _, _, c, at in self._jobs if at > since] + launched.shells(self.control, self.item, since)
            if any(launched.writes(c, log) for c in later):
                return target
            return waitfor.Worker(target, waitfor.PidTarget(job.pid, job), found=True)

        def writer() -> bool:
            if any(launched.names(c, log) for c in launched.shells(self.control, self.item)):
                return True
            now_ = launched.agents(self.control, self.item)
            return bool(now_.running) or now_.workflow or any(
                procs.group_pids(j) for _, j, _, _ in self._jobs)
        return waitfor.Unwritten(target, writer)

    def _already_over(self, agent: str, target) -> str | None:
        """What a wait on `agent` returns at once: the one it names is not running and has
        finished (`any`: none is running). Beside another target that is said once per finish,
        so a second call waits on the rest; `any` beside one never ends it here."""
        alone = isinstance(target, waitfor.AgentTarget)
        stand = launched.agents(self.control, self.item)
        again = "To wait for its next finish, resume it with SendMessage, then call `wait_for` again."
        if agent == "any":
            if not alone or stand.running or stand.workflow:
                return None
            return f"No subagent is running, so none can finish: read the results of those you launched. {again}"
        over = [r for r in stand.last.values() if waitfor.named(agent, r)]
        if not over or any(waitfor.named(agent, {"agent_id": a}) for a in stand.running):
            return None
        d = max(over, key=lambda r: r.get("at") or 0)
        aid = d["agent_id"]
        if not alone and self._told.get(aid) == stand.finishes[aid]:
            return None
        self._told[aid] = stand.finishes[aid]
        at = d.get("at")
        when = f" at {clock(datetime.fromtimestamp(at).astimezone())}" if isinstance(at, (int, float)) else ""
        rest = "" if alone else f" So far: {target.state()}; call again to wait on that."
        return f"Subagent {aid} ({d.get('agent_type') or 'subagent'}) had already finished{when}: read its result. {again}{rest}"

    def _wait_for(self, target, args: dict, cancel: threading.Event, token) -> tuple[str | None, bool]:
        every, minutes = args.get("every", WAIT_FOR_EVERY), args.get("minutes", WAIT_MAX_MINUTES)
        for name, value in (("every", every), ("minutes", minutes)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                return f"`{name}` must be a positive number", True
        started = last_progress = time.time()
        end, checked = started + min(minutes, WAIT_MAX_MINUTES) * 60, 0.0
        mark = talk.subagent_mark(self.control, self.item)     # subagents finishing after this count
        agent = (args.get("agent") or "").strip()
        looked = not agent          # whether `agent` had finished before the call: looked at once
        while not cancel.is_set():
            at = time.time()
            if at - checked >= every or at >= end:      # a last look: it may have ended since the last one
                checked = at
                if hit := target.check():
                    return (f"{hit} (after {round(at - started)}s).{waitfor.advice(hit)}{self._meanwhile(mark)}"
                            f"{self._running_now()}"), False
            if fresh := [p.name for p in talk.pending(self.control, self.item) if p.name not in self._announced]:
                self._announced.update(fresh)
                return (f"A message from conductor is waiting: it reaches you as this call returns. Do what it "
                        f"says, then call `wait_for` again if you still need to. So far: {target.state()}."
                        f"{self._meanwhile(mark)}{self._running_now()}"), False
            if not looked:
                looked = True
                if over := self._already_over(agent, target):
                    return f"{over}{self._running_now()}", False
            # SubagentStop. Only the one `agent` names ends it: a Workflow's inner agents
            # would otherwise return every call early.
            if agent and (done := [d for d in talk.subagents_done(self.control, self.item, mark)
                                   if waitfor.named(agent, d)]):
                d = done[0]
                self._told[d.get("agent_id") or ""] = launched.agents(self.control, self.item).finishes[d.get("agent_id")]
                far = "" if isinstance(target, waitfor.AgentTarget) else f" So far: {target.state()}."
                return (f"Subagent {d.get('agent_id') or '?'} ({d.get('agent_type') or 'subagent'}) finished after "
                        f"{round(at - started)}s: read its result as this call returns, then call `wait_for` "
                        f"again if you still need to.{far}{self._running_now()}"), False
            if at >= end:
                return (f"Nothing yet after {round(at - started)}s: {target.state()}.{self._meanwhile(mark)}"
                        f"{self._running_now()}"), False
            if token is not None and at - last_progress >= PROGRESS_SECONDS:
                last_progress = at
                self.send({"jsonrpc": "2.0", "method": "notifications/progress", "params": {
                    "progressToken": token, "progress": round(at - started), "message": "waiting"}})
            time.sleep(min(POLL_SECONDS, every))
        return None, False

    def _meanwhile(self, mark: int) -> str:
        """The subagents that finished during a wait without ending it, as one sentence."""
        done = talk.subagents_done(self.control, self.item, mark)
        if not done:
            return ""
        named = [f"{d.get('agent_type') or 'subagent'} {d.get('agent_id') or '?'}" for d in done[-5:]]
        more = f" and {len(done) - 5} more" if len(done) > 5 else ""
        return f" Meanwhile {len(done)} subagent(s) finished: {', '.join(named)}{more}."

    def _text(self, q: questions.Question) -> str:
        r = q.result
        match r.get("outcome"):
            case "answered":
                return f"Answer to {q.id}:\n{r.get('text')}"
            case "default":
                return (f"Nobody answered {q.id} within {self.default_minutes:g} minutes, so the "
                        f"default was taken: {q.default}\nProceed with the default. A later answer "
                        "will not reach you; say in your report that the default was used.")
            case outcome:
                return f"{q.id} was {outcome} without an answer: {r.get('reason', '')}".strip()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="conductor.ask_server")
    p.add_argument("--control", required=True)
    p.add_argument("--item", required=True)
    p.add_argument("--default-minutes", type=float, default=10.0)
    p.add_argument("--session-id")
    p.add_argument("--workdir")
    args = p.parse_args(argv)
    server = Server(Path(args.control), args.item, args.default_minutes, args.session_id,
                    workdir=Path(args.workdir) if args.workdir else None)
    return serve_stdio(server)


def private_stdin():
    """Stdin moved to a private, uninheritable handle, with fd 0 (and the process's standard
    input handle) pointed at the null device. A child started from a call's thread
    (`git`, `_landed`) would inherit the pipe while the main thread sits in a read on it; on
    Windows the child then blocks at startup until that read completes, and Claude Code
    sends nothing more while it waits for the reply, so `wait_for` would hang."""
    try:
        fd = os.dup(sys.stdin.fileno())
        null = os.open(os.devnull, os.O_RDONLY)
        os.dup2(null, 0)
        os.close(null)
    except (OSError, ValueError):       # no real stdin (a test's StringIO): read it as it is
        sys.stdin.reconfigure(encoding="utf-8")
        return sys.stdin
    return open(fd, encoding="utf-8", newline=None)


def serve_stdio(server) -> int:
    """Feed newline-delimited JSON-RPC from stdin to `server.handle` until stdin closes
    (also `planner_mcp`'s loop)."""
    stdin = private_stdin()
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            server.error(None, -32700, "parse error")
            continue
        if isinstance(msg, dict):
            server.handle(msg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
