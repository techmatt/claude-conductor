"""The planner MCP server's reads (docs/mcp.md): `status` and `read`, plain text, capped.

A read returns at most `CAP` bytes of a file, cut at a line; the rest comes as further parts
(`part`). Every path is inside a known project's control folder, is one of conductor's own
planner files or reports, or is a tracked text file of a project's code repo (`repo_file`).
"""

from __future__ import annotations

import json
import re
import time
import tomllib
from datetime import datetime
from pathlib import Path

from . import config as config_mod
from . import globs, items, questions, remote, report_header, session, spend, state, waits
from .events import EventLog
from .inbox import latest_outline, outline_line, progress_line
from .planner_json import MATCH_RECORDS, json_fields, json_match, json_value  # noqa: F401 (MATCH_RECORDS for tests)
from .planner_match import (BULLET_RE, _cut, _squash, bullet_misses, bullet_read, bullets,  # noqa: F401 (callers' names)
                            by_lead, find_bullets, heading_of, page_outline, section_span, section_text, sections,
                            table_read)
from .util import FrontMatterError, clock, duration, now, parse_stamp, read_text, split_front_matter

CAP = 8000                  # bytes a read returns per part
REVIEW_CAP = 24000          # `review.md`'s: its whole reports (`review.ALL_WHOLE`) and the lines around them in one
STATUS_CHARS = 1500         # `status` lands in the planner's context every call
NOTE_CHARS = 160
QUEUE_SHOWN = 6
ROOT = Path(__file__).resolve().parents[2]
SETTINGS_KEY = "controls"   # app.window.SETTINGS_KEY
# Conductor's own planner files a read may name (`read("doc", name)` also takes any `docs/<name>.md`).
PLANNER_FILES = {"planner": "planner.md", "vocab": "planner-vocab.md", "bridge": "planner-bridge.md",
                 "new-project": "claude-ai-new-project.md", "planner-notes": "planner-notes.md",
                 "planner-ideas": "planner-ideas.md"}
CONTROL_FILES = {"state": "state.md", "paged": "paged.md", "habits": "habits.md", "inbox": "inbox.md",
                 "review": "review.md", "session": "session.md", "remote-diag": "remote-diag.md"}
READ_KINDS = (*CONTROL_FILES, "report", "audit", "question", "picks", "kept", "receipt", "stats", "repo", "progress",
              "item", "file", "data", *PLANNER_FILES,
              "ledger", "doc", "conductor-report", "handoff")
CONDUCTOR_KINDS = (*PLANNER_FILES, "doc", "ledger", "conductor-report", "handoff")    # no project needed
LEDGER_LINES = 12
WRITES_HOURS = 2            # `read("receipt")` with no name: the server's writes this far back
WRITES_SHOWN = 20
STATUS_WRITES = 4           # planner writes since the session start that `status` names
WRITE_CHARS = 70
MARKS_DIR = ".mcp"          # daemon_receipts.MARKS
# A repo file the planner has to look at itself, over the file bridge (`read("repo")` refuses it).
IMAGES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".ico", ".tif", ".tiff", ".svg", ".pdf")
LISTED = 200                # names a folder read lists
MARKDOWN = (".md", ".markdown")     # a repo read of one comes header-first, as a report
SMALL_DOC = 4096            # a page this small comes whole, on a bare read or a missed section; a longer one, its outline


# ----------------------------------------------------------------- paging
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
    """A `part` past the last one; `read` answers with the message, alone."""

    def __init__(self, part: int, count: int):
        super().__init__(f"no part {part}: this read has {count} part{'s' * (count != 1)}")


def paged(text: str, part: int, again: str, cap: int = CAP) -> str:
    """Part `part` (1-based) of `text`, with a footer naming the call for the next part.
    Raises `PastEnd` when there are fewer."""
    pieces = parts(text, cap)
    part = max(1, part)
    if part > len(pieces):
        raise PastEnd(part, len(pieces))
    body = pieces[part - 1].rstrip("\n")
    if len(pieces) == 1:
        return body
    more = f"; next: {again.format(part=part + 1)}" if part < len(pieces) else "; that was the last"
    return f"{body}\n\n[part {part} of {len(pieces)}{more}]"


# ----------------------------------------------------------------- projects
def remembered() -> list[Path]:
    """The app's remembered projects (QSettings); [] if Qt can't say."""
    try:
        from PySide6.QtCore import QSettings           # QtCore only: app.window would pull in the GUI
        value = QSettings("conductor", "conductor-app").value(SETTINGS_KEY, [])
    except Exception:
        return []
    value = [value] if isinstance(value, str) else value or []
    return [Path(v) for v in value]


def siblings() -> list[Path]:
    return sorted(p for p in ROOT.parent.glob("*-control") if (p / config_mod.CONFIG_NAME).is_file())


def configs(controls: list[Path]) -> tuple[list[config_mod.Config], list[str]]:
    found, bad = [], []
    for c in controls or remembered() or siblings():
        try:
            found.append(config_mod.load(Path(c)))
        except Exception as exc:            # a folder that won't load is named, not fatal
            bad.append(f"{c}: {exc}")
    return found, bad


def find_project(cfgs: list[config_mod.Config], name: str) -> config_mod.Config | None:
    want = (name or "").strip().lower()
    for c in cfgs:
        if want in (c.project.lower(), c.control.name.lower(), c.control.name.lower().removesuffix("-control")):
            return c
    return None


# ----------------------------------------------------------------- status
def ago(ts: str | None) -> str:
    if not ts:
        return "never"
    try:
        secs = (now() - parse_stamp(ts)).total_seconds()
        return f"{secs / 86400:.1f} days ago" if secs >= 2 * 86400 else f"{duration(secs)} ago"
    except ValueError:
        return ts


def down(cfg: config_mod.Config) -> str | None:
    """Why `cfg`'s daemon takes no writes now, with how to start it; None when it is alive."""
    d = state.daemon_info(cfg)
    if d.alive and not d.stale:
        return None
    start = (f"Start it: the app's Start daemon, or `uv run conductor run --detach {cfg.control}` "
             "in C:\\Code\\claude-conductor.")
    if d.alive:
        return f"{cfg.project}'s daemon is NOT ANSWERING (pid {d.pid}, last heartbeat {ago(d.beat)}). {start}"
    how = f"it died (pid {d.pid}, last heartbeat {ago(d.beat)})" if d.died else "it is stopped"
    return f"{cfg.project}'s daemon is DOWN: {how}. {start}"


def daemon_line(cfg: config_mod.Config, log: EventLog) -> str:
    d = state.daemon_info(cfg)
    row = log.conn.execute("SELECT id, ts, kind FROM events ORDER BY id DESC LIMIT 1").fetchone()
    last = f"last event #{row[0]} {row[2]} {ago(row[1])}" if row else "no events yet"
    ended = f"; {e}" if (e := state.abnormal_end(d)) else ""
    if d.alive and not d.stale:
        return f"daemon alive (pid {d.pid}, since {clock(d.started)}); heartbeat {ago(d.beat)}; {last}{ended}"
    if d.alive:
        return (f"daemon NOT ANSWERING: pid {d.pid} lives but its last heartbeat was {ago(d.beat)}; {last}. "
                "Nothing new launches while it hangs.")
    how = (f"it died (pid {d.pid}, last heartbeat {clock(d.beat) if d.beat else 'never'}, {ago(d.beat)}; never stopped cleanly)"
           if d.died else "stopped")
    return (f"daemon DOWN: {how}{ended}; {last}. Nothing launches, finishes or commits until it is started "
            "(the app's Start daemon, or `conductor run <control> --detach`).")


def project_status(cfg: config_mod.Config) -> str:
    log = EventLog(cfg.events_db)
    try:
        out = [f"{cfg.project} — {daemon_line(cfg, log)}"]
        if head := session_writes(log):     # the count; lines only for writes not the server's
            out += [head[0], *(f"  {ln}" for ln in [ln for ln in head[1] if ln.endswith("(bridge)")][-STATUS_WRITES:])]
        view = state.scan(cfg, log)
        out += repo_lines(cfg, log, view)
        proposed = sorted(cfg.path("proposed").glob("*.md")) if cfg.path("proposed").is_dir() else []
        out.append(f"proposed: {', '.join(p.stem for p in proposed) or 'none'}")
        out += [f"  {ln}" for ln in waits.lines(cfg, log, waiting=True)]
        out += remote.alone_lines(cfg.control, view.running)
        if open_qs := [q.id for q in questions.scan(cfg.control) if q.is_open]:
            out.append(f"questions open: {', '.join(open_qs)}")
        if line := state.unreviewed_line(cfg, view):
            out.append(line)
    finally:
        log.close()
    text = "\n".join(out)
    return text if len(text) <= STATUS_CHARS else text[:STATUS_CHARS - 12] + "\n…(cut)"


def repo_lines(cfg: config_mod.Config, log: EventLog, view: state.View) -> list[str]:
    """What runs, is staged, queued or held, per repo: `status`'s lines, and a review's *Now*."""
    out, decisions = [], state.decide(cfg, view)
    for repo in cfg.repos:
        out.append(f"{repo}:")
        busy = False
        for item_id, rec in view.running.items():
            if rec["repo"] != repo:
                continue
            busy = True
            age = duration((now() - parse_stamp(rec["started"])).total_seconds())
            phase = rec.get("phase")
            what = "merging" if phase == "merge" else "setup" if phase == "setup" else "running"
            line = f"  {what} {rec['name']} {age}"
            if what == "running" and rec.get("deadline"):
                line += f", kill at {clock(rec['deadline'])}"
            out.append(line)
            # The newest line with a note: an outline-only update has none.
            if p := log.last("progress", item=item_id, has="note"):
                out.append(f"    progress {clock(p.ts)}: {_cut(progress_line(p))}")
            if o := latest_outline(log, item_id):
                out.append(f"    {_cut(outline_line(o))}")
        for rec in view.staged.values():
            if rec["repo"] == repo:
                busy = True
                out.append(f"  staged {rec['name']} ({rec.get('phase')})")
        queue = view.queue(repo)
        if queue:
            busy = True
            names = [i.name for i in queue[:QUEUE_SHOWN]]
            more = f" +{len(queue) - QUEUE_SHOWN} more" if len(queue) > QUEUE_SHOWN else ""
            dec = decisions[repo]
            head = f" (next: {dec.action}{': ' + dec.reason if dec.reason else ''})" if dec.action in (
                "hold", "wait") else ""
            out.append(f"  queued {', '.join(names)}{more}{head}")
        if ev := view.red_hold.get(repo):
            busy = True
            er = view.emergency.get(repo)       # not held yet
            out.append(f"  red {ev.item}: emergency response {er} running" if er else f"  held after red {ev.item}")
        if not busy:
            out.append("  idle")
    return out


def session_writes(log: EventLog) -> tuple[str, list[str]] | None:
    """(head, lines) for the planner writes since the newest session start, oldest first,
    or None with no session yet. One launcher serves every linked
    chat, so the server can't tell whose a write was: a count past a chat's own writes, a
    bridge write, or a session number newer than its digest's means another chat (`status`
    lists only the bridge's lines: the rest would echo the chat's own receipts)."""
    cp = log.last("checkpoint", has="session")
    if cp is None:
        return None
    lines = []
    evs = log.query(since_id=cp.id)
    # Conductor's own queue writes (a retro, a watch) and an `approve:`'s move
    # are no planner's.
    conductor_queued = {e.item for e in evs if e.kind in ("retro", "watch", "approve")}
    for ev in evs:
        via = "mcp" if ev.detail.get("via") == "mcp" else "bridge"
        d = ev.detail
        if ev.kind == "request":
            what = f"request: {d.get('message') or ', '.join(d.get('targets') or [])}"
        elif ev.kind == "reorder" and d.get("by") != "app":       # the app's is Matt's
            # its renames' enqueues are this one write, by its route (below they're skipped)
            moved = sum(1 for o, n in zip(d.get("before") or [], d.get("after") or []) if o != n)
            what = f"reorder {ev.repo}: {moved} renamed"
        elif ev.kind == "enqueue" and d.get("reordered_from"):
            continue
        elif ev.kind == "enqueue" and d.get("template") != "watch" and ev.item and ev.item not in conductor_queued:
            what = f"queued {ev.item}"
        elif ev.kind == "memory_note":
            what = f"memory note {d.get('repo')}/{d.get('note')}: {d.get('op')}"
        elif ev.kind == "edited" and ev.item:
            what = f"rewrote {ev.item}"
        elif ev.kind in ("amended", "answer", "reviewed") and d.get("by") == "planner":
            what = {"amended": f"amended {ev.item} #{ev.id}", "answer": f"answered {d.get('question') or ev.item}",
                    "reviewed": f"reviewed {ev.item}"}[ev.kind]
        elif ev.kind == "planner_write":
            what = f"wrote {d.get('what')}" + (f" {ev.paths[0]}" if ev.paths else "")
        else:
            continue
        lines.append(f"{clock(ev.ts)} {_cut(what, WRITE_CHARS)} ({via})")
    bridge = sum(1 for ln in lines if ln.endswith("(bridge)"))
    head = (f"planner writes since session #{cp.detail.get('number') or '?'} began {clock(cp.ts)}: {len(lines)}"
            + (f", {bridge} over the bridge (below)" if bridge else ""))
    return head, lines


def one_line(cfg: config_mod.Config) -> str:
    d = state.daemon_info(cfg)
    daemon = ("daemon alive" if d.alive and not d.stale else "daemon NOT ANSWERING" if d.alive
              else "daemon DOWN")
    running = queued = 0
    try:
        for repo in cfg.repos:
            rdir = cfg.path("running", repo)
            running += len(list(rdir.glob("*.run.json"))) if rdir.is_dir() else 0
            queued += len(items.item_files(cfg.path("queue", repo)))
    except OSError:
        pass
    return f"{cfg.project}: {daemon}, {running} running, {queued} queued ({cfg.control})"


def status(controls: list[Path], project: str | None) -> str:
    cfgs, bad = configs(controls)
    if not (project or "").strip():
        lines = [one_line(c) for c in cfgs] + [f"not loaded: {b}" for b in bad]
        return "\n".join(lines) or "no projects known"
    if cfg := find_project(cfgs, project):
        return project_status(cfg)
    return unknown(project, cfgs)


def unlisted(project: str, cfgs: list[config_mod.Config]) -> Path | None:
    """The control folder of a project no list holds, looked for beside the known ones (beside
    this checkout when none is known): `<project>-control`, else one whose `project` is that name."""
    want = (project or "").strip().lower()
    if not want:
        return None
    parents = dict.fromkeys(c.control.parent for c in cfgs) or [ROOT.parent]
    folders = [f.parent for p in parents for f in sorted(p.glob(f"*/{config_mod.CONFIG_NAME}"))]
    for folder in folders:
        if folder.name.lower() in (want, f"{want}-control"):
            return folder
    for folder in folders:
        try:
            if str(tomllib.loads(read_text(folder / config_mod.CONFIG_NAME)).get("project")).lower() == want:
                return folder
        except (OSError, ValueError):       # another project's broken config is its own
            continue
    return None


def unknown(project: str, cfgs: list[config_mod.Config]) -> str:
    """The refusal of a project not known here; of one that exists, where it is and how Matt adds it."""
    known = f"known: {', '.join(c.project for c in cfgs) or 'none'}"
    folder = unlisted(project, cfgs)
    if folder is None:
        return f"no project {project!r}, nor a control folder for it; {known}"
    where = f"{project!r} is not in the app's list, but exists: {folder / config_mod.CONFIG_NAME}"
    try:
        config_mod.load(folder, claim=False)
    except Exception as exc:                # adding it would fail the same way
        return f"{where}, which does not load ({exc}). Tell Matt: it needs fixing first; {known}"
    return (f"{where}. Tell Matt: in the app, Add project… and pick {folder}, then Start daemon on its tab "
            f"if it is down; then call again; {known}")


# ----------------------------------------------------------------- read
def outline(text: str) -> str:
    """A report's header and its section list: what a first read of a report returns."""
    head, body = "", text
    if text.startswith("---\n") and (end := text.find("\n---\n", 4)) != -1:
        head, body = text[:end + 5], text[end + 5:]
    else:                                   # a report opens with `status:` and header lines
        lines = text.splitlines()
        n = next((i for i, ln in enumerate(lines) if not re.match(r"^[a-z_]+:", ln)), len(lines))
        head, body = "\n".join(lines[:n]) + "\n", "\n".join(lines[n:])
    heads = [f"- {h} ({len(chr(10).join(body.splitlines()[a:b]).encode('utf-8'))} bytes)"
             for h, a, b in sections(body)]
    title = next((ln for ln in body.splitlines() if ln.startswith("# ")), "")
    return (("\n".join(s for s in (head.strip("\n"), title) if s) + "\n\nSections:\n").lstrip("\n")
            + ("\n".join(heads) or "- (none)")
            + f"\n\nWhole: {len(text.encode('utf-8'))} bytes. Read one with `section`, or `section: \"all\"`.")


# A report's sections a first read (and `review: all`) returns whole: what Matt decides, what blocks
# and what a retro asks the planner to carry to conductor (*About conductor*).
DECIDES = re.compile(r"for matt|decision|default|question|deferred|block|partial|\bred\b|about conductor", re.I)
# And what the planner acts on in the same turn: what missed or comes next, the design doc's lines.
ACTS = re.compile(r"still off|off target|design doc", re.I)
REVIEW_LIST = re.compile(r"^\s*(- )?\**diff review\b", re.I)


def compact(text: str) -> str:
    """A report as `section="all"` gives it: header lines saying `none` and `model:` go,
    a diff review keeps its count line (its found / fixed / rejected lists go), and the
    `Report written to` line goes. `section="full"` is the file as written."""
    out, skipping = [], False
    for ln in text.splitlines():
        if skipping and (ln.startswith(("  ", "\t")) and ln.strip()):
            continue
        skipping = False
        if re.match(r"^[a-z_]+: none\s*$|^model: ", ln) or ln.startswith("Report written to "):
            continue
        out.append(ln)
        skipping = bool(REVIEW_LIST.match(ln))
    return "\n".join(out).rstrip() + "\n"


def brief(text: str, call: str = "", opening: bool = True) -> str:
    """A report's first read: its header, its opening (what stands before the first section),
    the sections that ask Matt, block, missed or change the design doc, whole, and the rest by
    name and size. `call`: the read that names it (`review: all`); without `opening`, a bundle
    short of room, that is listed instead."""
    body = compact(text)
    lines = body.splitlines()
    n = next((i for i, ln in enumerate(lines) if not re.match(r"^[a-z_]+:", ln)), len(lines))
    rest = "\n".join(lines[n:])
    title = next((ln for ln in rest.splitlines() if ln.startswith("# ")), "")
    whole, listed, rows = [], [], rest.splitlines()
    found = sections(rest)
    top = "\n".join(ln for ln in rows[:found[0][1] if found else len(rows)] if ln != title).strip()
    if top and opening:
        whole.append(top)
    elif top:
        listed.append(f"- its opening, before the first section ({len(top.encode('utf-8'))} bytes): "
                      "left out for room, in `\"all\"`")
    for h, a, b in found:
        chunk = "\n".join(rows[a:b]).rstrip()
        if DECIDES.search(h) or ACTS.search(h):
            whole.append(chunk)
        else:
            listed.append(f"- {h} ({len(chunk.encode('utf-8'))} bytes)")
    out = "\n".join(s for s in ("\n".join(lines[:n]), title) if s)
    if whole:
        out += "\n\n" + "\n\n".join(whole)
    return (out + "\n\nOther sections:\n" + ("\n".join(listed) or "- (none)")
            + f"\n\nRead one with {call + ' and ' if call else ''}`section`; `\"all\"`: the report bar diff-review lists ({len(body.encode('utf-8'))}"
            f" bytes); `\"full\"`: as written ({len(text.encode('utf-8'))} bytes).")


# What a review needs of the inbox; the whole inbox is mostly Night shift, Now, a commit list
# and the chat's own amendments echoed back.
BRIEF_SECTIONS = ("questions", "staging questions: open rulings", "held items", "farming alone", "red", "warnings", "unreviewed reports")
BRIEF_DROP = re.compile(r"^\s+(Answer|Matt): write `questions/|^\s+Each stays unreviewed until|^\s+Conductor's stay until")


def brief_inbox(text: str) -> str:
    """The inbox as `read inbox` gives it first: its title, when it was generated and its top
    event id, then open questions, staging rulings, reds, warnings and unreviewed reports;
    the other sections by name and line count. `section="all"` is the whole file."""
    lines = text.splitlines()
    title = next((ln for ln in lines if ln.startswith("# ")), "# Inbox")
    gen = next((ln for ln in lines if ln.startswith("Generated ")), "")
    m = re.match(r"Generated (\S+) .*?through #(\d+)", gen)
    head = f"{title} (brief)" + (f" · generated {m[1]}, through #{m[2]}" if m else "")
    kept, left = [], []
    for h, a, b in sections(text):
        body = [ln for ln in lines[a + 1:b] if ln.strip()]
        if h.lower() in BRIEF_SECTIONS:
            kept += ["", f"## {h}", *(ln for ln in body if not BRIEF_DROP.match(ln))]
        elif body:
            left.append(f"{h} ({len(body)})")
    return "\n".join([head, *(kept or ["", "No open questions, held items to approve, reds, warnings or unreviewed reports."]), "",
                      f"Not shown: {', '.join(left) or 'nothing'}. `section=\"all\"`: the whole inbox; "
                      "`section`: one by name."])


def _missing(cfg: config_mod.Config, ref: str, repos: list[str]) -> str | None:
    """Why an item `ref` names has no report, in one answer: running, or finished without
    one (`missing; red: <reasons>`); None when `ref` names no single item."""
    log = EventLog(cfg.events_db)
    try:
        fins = {e.item: e for e in log.query(kinds=["finish"]) if e.item}
        view = state.scan(cfg, log)
    finally:
        log.close()
    known = sorted({*fins, *view.running})
    hits = sorted({h for r in repos for h in items.ref_matches(ref, r, known)})
    if len(hits) != 1:
        return None
    if hits[0] in view.running:
        return f"no report for {hits[0]} yet: it is running"
    d = fins[hits[0]].detail
    return (f"no report for {hits[0]}: missing; {d.get('status')}: "
            f"{'; '.join(map(str, d.get('reasons') or [])) or 'no reason logged'}")


def _report(cfg: config_mod.Config, ref: str, suffix: str) -> Path | str:
    """A report (or its audit notes) by `repo/NNN_name`, `NNN_name` or `NNN`."""
    reports = cfg.path("reports")
    # Not `.prompt.md`, `.audit.md` or a resume's prompt (`.api2.md`, `.retry1.md`): API retries
    # would make a number ambiguous while its report is missing.
    names = [p.name[:-len(suffix)].replace("__", "/", 1) for p in reports.glob(f"*__*{suffix}")
             if p.name.endswith(suffix) and (suffix != ".md" or not re.search(r"\.[a-z]+\d*\.md$", p.name))]
    repos = [ref.split("/", 1)[0]] if "/" in ref else list(cfg.repos)
    hits = sorted({h for r in repos for h in items.ref_matches(ref, r, names)})
    if not hits and suffix == ".md" and (why := _missing(cfg, ref, repos)):
        return why
    if len(hits) != 1:
        return (f"no report {ref!r}" if not hits else f"{ref!r} names several: {', '.join(hits)}")
    repo, name = hits[0].split("/", 1)
    return reports / f"{repo}__{name}{suffix}"


def _with_cost(cfg: config_mod.Config, path: Path, text: str) -> str:
    """A project report's text with conductor's `cost:` line after its header (`spend.cost_line`);
    the file has none."""
    log = EventLog(cfg.events_db)
    try:
        line = spend.cost_line(log, path.stem.replace("__", "/", 1))
    finally:
        log.close()
    rows = text.splitlines()
    n = report_header.header_end(rows)
    return "\n".join([*rows[:n], line, *rows[n:]]) + "\n" * text.endswith("\n") if line else text


def read(cfg: config_mod.Config | None, what: str, name: str = "", section: str = "", part: int = 0,
         weeks: int | None = None, fields: str = "", records: str = "", match: str = "") -> tuple[str, bool]:
    """(text, is_error) for `read`; `part` 0: none asked, so a long page gives its outline. A part past the last is one line with the count, also for
    an answer that never pages (a report's brief, a folder's names)."""
    try:
        text, err = _read(cfg, what, name, section, part, weeks, fields, records, match)
        if part > 1 and not err and not re.search(rf"^\[part {part} of \d+; ", text, re.M):
            raise PastEnd(part, 1)
    except PastEnd as exc:
        return str(exc), False
    return text, err


def _read(cfg: config_mod.Config | None, what: str, name: str, section: str, part: int,
          weeks: int | None, fields: str, records: str, match: str) -> tuple[str, bool]:
    """`read`, bar a part past the end. `cfg` is None only for conductor's own files. `match`:
    the one top-level bullet holding that phrase, within `section` if one is named."""
    what = (what or "").strip().lower()
    again = f'read(what="{what}"' + (f', name="{name}"' if name else "") + (
        f', section="{section}"' if section else "") + (f', fields="{fields}"' if fields else "") + (
        f', records="{records}"' if records else "") + (f', match="{match.strip()}"' if match.strip() else "")
    again = again.replace("{", "{{").replace("}", "}}") + ", part={part})"      # a JSON phrase holds braces
    match = match.strip()
    json_repo = what in ("repo", "data") and name.strip().lower().endswith(".json")
    if match and (what in ("stats", "picks", "ledger", "progress") or (what == "receipt" and not name.strip())
                  or (fields.strip() and not json_repo and what != "data")):      # `data_read` has its own
        return f"`match` reads a bullet of a file, not {'records' if fields.strip() else what}", True
    if what == "ledger":                    # read before writing a conductor prompt: what ran, what waits
        tail = (_text(ROOT / "prompts" / "ledger.md") or "").splitlines()[-LEDGER_LINES:]
        waiting = sorted(p.name for p in (ROOT / "prompts" / "inbox").glob("*.md"))
        return "\n".join(tail) + f"\n\nwaiting in prompts/inbox: {', '.join(waiting) or 'none'}", False
    if what == "conductor-report":
        return conductor_report(name, section, part, again, match)
    if what == "handoff":                   # conductor's HANDOFF.md: *Open*, a named section, or `all`: its outline
        text = _text(ROOT / "HANDOFF.md")
        if text is None:
            return "HANDOFF.md doesn't read", True
        if section == "all" and not match:
            return outline(text), False
        return _text_read(text, "HANDOFF.md", "" if section == "full" else section or "Open", part, again, match)
    if what in PLANNER_FILES or what == "doc":
        rel = PLANNER_FILES.get(what) or f"docs/{Path(name).stem}.md"
        path = ROOT / rel
        if what == "doc" and (not name or "/" in name or "\\" in name or not path.is_file()):
            docs = ", ".join(sorted(p.stem for p in (ROOT / "docs").glob("*.md")))
            return f"no conductor doc {name!r}; docs: {docs}", True
        if what == "doc" and (text := _text(path)) is not None and _bare(text, section, part, match):
            return page_outline(text, rel, True), False
        return _file(path, section, part, again, match)
    if cfg is None:
        return "name a `project` for that read", True
    if what in CONTROL_FILES:
        path = cfg.control / CONTROL_FILES[what]
        if what in ("paged", "habits") and not path.is_file():
            body = session.state_sections(_text(cfg.control / "state.md") or "").get(
                "planner habits" if what == "habits" else "paged")
            if body is None:
                return f"no {path.name}, and `state.md` has no *{'Planner habits' if what == 'habits' else 'Paged'}*", True
            if match:
                return bullet_read("\n".join(body), match, f"state.md › {'Planner habits' if what == 'habits' else 'Paged'}")
            return paged("\n".join(body).strip("\n") + f"\n\n(from state.md: {path.name} doesn't exist yet)", part, again), False
        if what == "inbox" and not section and not match:      # brief first, as a report
            return (brief_inbox(text), False) if (text := _text(path)) is not None else _file(path, "", part, again)
        return _file(path, section, part, again, match, REVIEW_CAP if what == "review" else CAP)
    if what == "stats":                   # `conductor stats` (docs/stats.md); `name` may carry the weeks
        from . import stats
        if weeks is None and name.strip().isdigit():
            weeks = int(name)
        log = EventLog(cfg.events_db)
        try:
            return paged(stats.report(log, cfg.project, weeks or stats.WEEKS), part, again), False
        finally:
            log.close()
    if what in ("report", "audit"):
        if not name:
            return "name the report: `repo/NNN_name`, `NNN_name` or `NNN`", True
        found = _report(cfg, name, ".audit.md" if what == "audit" else ".md")
        if isinstance(found, str):
            return found, True
        text = _text(found)
        if text is None:
            return f"{found.name} doesn't read", True
        if what == "report" and not match and (section.strip().lower() == "all" or not section and not sections(text)):
            # a report with no `## ` sections comes whole at once (its brief would be empty)
            note = "" if section else "\n\n(no `## ` sections: the report whole, bar diff-review lists)"
            return paged(_with_cost(cfg, found, compact(text)).rstrip("\n") + note, part, again), False
        if what == "report" and not section and not match:
            return _with_cost(cfg, found, brief(text)), False
        return _file(found, "" if section.strip().lower() in ("all", "full") else section, part, again, match)
    if what == "repo":
        return repo_file(cfg, name, section, part, again, fields, records, match)
    if what == "data":                      # planner_items: `[data]` files outside git, read only
        from . import planner_items
        return planner_items.data_read(cfg, name, section, part, again, fields, records, match)
    if what in ("progress", "item", "file"):       # planner_items
        from . import planner_items
        if what == "progress":
            return planner_items.progress(cfg, name, part, again)
        return getattr(planner_items, "item" if what == "item" else "control_file")(cfg, name, section, part, again, match)
    if what == "question":
        q = questions.find(cfg.control, name) if name else None
        if q is None:
            open_qs = [x.id for x in questions.scan(cfg.control) if x.is_open]
            return f"no question {name!r}; open: {', '.join(open_qs) or 'none'}", True
        return _file(q.path, "", part, again, match)
    if what in ("picks", "kept"):           # planner_items: compact picks; an item's kept files
        from . import planner_items
        if what == "picks":
            return planner_items.picks_read(cfg, name, fields, section, part, again)
        return planner_items.kept_read(cfg, name, section, part, again, match)
    if what == "receipt":
        if not name.strip():
            return recent_writes(cfg), False
        write = _write_rel(name)
        path = cfg.control / _receipt_rel(write)
        if ".." not in write and path.is_file():
            return _file(path, "", part, again, match)
        if ".." not in write and (said := _unreceipted(cfg, write)):     # the listing's paths
            return said, False
        return (f"no receipt {name!r} (name the write's path: `signals/planner-….signal`, "
                "`queue/<repo>/NNN_x.md`, `requests/<stamp>`)"), True
    return f"unknown `what` {what!r}; one of: {', '.join(READ_KINDS)}", True


def _write_rel(name: str) -> str:
    """A write's path as the planner may name it: the write itself, the listing's form, or its
    receipt's path (`receipts/…`), a failed request's folder (`….failed`) too."""
    rel = name.strip().replace("\\", "/").strip("/").removeprefix("receipts/").removesuffix(".failed")
    return rel.removesuffix(".md") if rel.startswith("requests/") else rel


def _receipt_rel(write: str) -> str:
    """daemon_receipts.rel_for, without importing the daemon's side."""
    p = Path(write)
    stem = next((p.name.removesuffix(s) for s in (".signal", ".md") if p.name.endswith(s)), p.name)
    return (Path("receipts") / p.parent / f"{stem}.md").as_posix()


def _failed_request(cfg: config_mod.Config, write: str) -> str | None:
    """`failed: <reason>` for a request the daemon refused, from its `request_failed` event."""
    if not write.startswith("requests/"):
        return None
    log = EventLog(cfg.events_db)
    try:
        row = log.conn.execute("SELECT detail FROM events WHERE kind = 'request_failed' AND json_extract(detail, "
                               "'$.request') = ? ORDER BY id DESC LIMIT 1", (write.split("/", 1)[1],)).fetchone()
    finally:
        log.close()
    if d := json.loads(row[0] or "{}") if row else None:
        return f"failed: {d.get('error')}" + (f"; putting the control folder back failed too: {d['restore_failed']}"
                                              if d.get("restore_failed") else "")
    return "failed (set aside as `.failed`; no event says why)" if (cfg.control / f"{write}.failed").exists() else None


def _unreceipted(cfg: config_mod.Config, write: str) -> str | None:
    """What is known of a write with no receipt: a failed request, or a mark not yet taken."""
    if failed := _failed_request(cfg, write):
        return f"`{write}`: {failed}"
    marked = (cfg.control / "receipts" / MARKS_DIR / write.replace("/", "~")).exists()
    return f"`{write}`: written, no receipt yet (the daemon hasn't taken it: `status`)" if marked else None


def recent_writes(cfg: config_mod.Config, hours: float = WRITES_HOURS) -> str:
    """The server's writes to this project in the last `hours`, newest first, so a call
    that timed out at the bridge can tell what landed: a receipt marked
    `via: mcp` with its outcome, or a mark no receipt has taken yet (written, not yet taken)."""
    root = cfg.control / "receipts"
    cutoff, rows = time.time() - hours * 3600, []
    for p in root.rglob("*.md") if root.is_dir() else []:
        try:
            if MARKS_DIR in p.parts or p.stat().st_mtime < cutoff:
                continue
            meta, _ = split_front_matter(_text(p) or "")
        except (OSError, FrontMatterError):
            continue
        if (meta or {}).get("via") == "mcp":
            rows.append((p.stat().st_mtime, f"- {clock(datetime.fromtimestamp(p.stat().st_mtime))} "
                                            f"`{meta.get('write')}`: {say_outcome(meta)}"))
    marks = root / MARKS_DIR
    for p in marks.iterdir() if marks.is_dir() else []:
        try:
            if p.stat().st_mtime >= cutoff:
                write = p.name.replace("~", "/")
                said = _failed_request(cfg, write) or "written, no receipt yet (the daemon hasn't taken it: `status`)"
                rows.append((p.stat().st_mtime, f"- {clock(datetime.fromtimestamp(p.stat().st_mtime))} "
                                                f"`{write}`: {said}"))
        except OSError:
            continue
    rows.sort(reverse=True)
    head = f"The server's writes to {cfg.project} in the last {hours:g} h, newest first"
    if not rows:
        return f"{head}: none."
    shown = [r for _, r in rows[:WRITES_SHOWN]]
    more = [f"- … {len(rows) - WRITES_SHOWN} more"] if len(rows) > WRITES_SHOWN else []
    return "\n".join([f"{head} (one: read(what=\"receipt\", name=<path>)):", *shown, *more])


def say_outcome(meta: dict) -> str:
    out = meta.get("outcome") or "?"
    said = meta.get("reason") if out == "refused" else meta.get("result")
    return f"{out}: {' '.join(str(said or '').split())[:NOTE_CHARS]}"


def unreviewed() -> str:
    """Conductor's own reports past the planner's mark (`session.reports_past_marker`)."""
    past = session.reports_past_marker(ROOT)
    if past is None:
        return f"(no {session.NOTES}: no mark to count from)"
    marker, found = past
    if marker is None:
        return f"(no `{session.MARKER}` line in {session.NOTES})"
    return (f"Past the mark ({marker}): {', '.join(n for n, _ in found)}" if found
            else f"Past the mark ({marker}): none")


def conductor_report(name: str, section: str, part: int, again: str, match: str = "") -> tuple[str, bool]:
    """Conductor's own `reports/<name>_report.md` (git-ignored, beside its prompts) by number
    (`139`), name or prefix: header and sections first, as a project report reads; with no
    name, what is past the planner's mark. Every read ends with that line."""
    reports = {p.name.removesuffix("_report.md"): p for p in (ROOT / "reports").glob("*_report.md")}
    want = name.strip().removesuffix(".md").removesuffix("_report")
    if not want:
        return unreviewed() + "\n\nName one: `NNN`, `NNN_name`, or a cleanup pass's name.", False
    if want in reports:
        hits = [want]
    elif want.isdigit():                    # `139` is `139_x`, never `1390_y`
        hits = sorted(n for n in reports if (m := re.match(r"(\d+)_", n)) and int(m[1]) == int(want))
    else:
        hits = sorted(n for n in reports if n.startswith(want))
    if len(hits) != 1:
        recent = ", ".join(sorted(reports, key=lambda n: reports[n].stat().st_mtime)[-8:])
        why = f"{name!r} names several: {', '.join(hits)}" if hits else f"no conductor report {name!r}"
        return f"{why}; newest: {recent}", True
    text = _text(reports[hits[0]])
    if text is None:
        return f"{reports[hits[0]].name} doesn't read", True
    tail = f"\n\n{unreviewed()}"
    if not section and not match and sections(text):
        return outline(text) + tail, False
    got, err = _file(reports[hits[0]], "" if section in ("all", "full") else section, part, again, match)
    return (got if err else got + tail), err


def repo_file(cfg: config_mod.Config, name: str, section: str, part: int, again: str,
              fields: str = "", records: str = "", match: str = "") -> tuple[str, bool]:
    """A tracked text file of one of the project's code repos, read-only, by `<repo>/<path>`
    (`section` a `## ` heading, or `search` with `match`: every line holding it under a folder or
    file; `fields` a JSON file's records, `json_fields`); a folder
    (`<repo>/<dir>/`, or `<repo>`) lists its tracked names. Refused: a path outside the repo,
    untracked or git-ignored, an image or binary."""
    from . import git
    ref = name.replace("\\", "/").strip()
    repo, _, rel = ref.partition("/")
    if repo not in cfg.repos:
        return f"name `<repo>/<path>`: no repo {repo!r} in {cfg.project}; repos: {', '.join(cfg.repos)}", True
    root = Path(cfg.repos[repo])
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if ".." in parts or ":" in rel or rel.startswith("/") or (parts and parts[0] == ".git"):
        return f"{ref!r} is outside {repo}: a path inside the repo, as `git ls-files` names it", True
    rel = "/".join(parts)
    try:
        tracked = git.run(root, "ls-files", "-z", "--", rel or ".").split("\0")
    except Exception as exc:
        return f"{repo} doesn't answer git ({exc})", True
    tracked = [t for t in tracked if t]
    if section.strip().lower() == "search":     # every line holding `match`, file:line (planner_search)
        if not tracked:
            return f"no tracked file or folder {repo}/{rel}", True
        from .planner_search import search
        skip = [g for g in cfg.opts(repo).search_skip if not globs.matches(rel, g)]     # one named itself is searched
        got, err = search(root, f"{repo}/{rel}" if rel else repo, tracked, match, IMAGES, skip)
        return (got, True) if err else (paged(got, part, again), False)
    if rel not in tracked:
        if tracked:                         # a folder: its names, one level down
            cut = len(rel) + 1 if rel else 0
            below = sorted({t[cut:].split("/", 1)[0] + ("/" if "/" in t[cut:] else "") for t in tracked})
            more = f"\n… and {len(below) - LISTED} more" if len(below) > LISTED else ""
            return f"{repo}/{rel + '/' if rel else ''} (tracked):\n" + "\n".join(below[:LISTED]) + more, False
        target = root / rel
        if target.exists():
            why = "git-ignored" if git.run(root, "check-ignore", "--", rel, check=False).strip() else "untracked"
            kept = (f"; an item's kept file reads by `kept`: name=\"{repo}/{'/'.join(parts[2:])}\""
                    if parts[:2] == ["out", "keep"] and len(parts) > 2 else "")
            return f"{repo}/{rel} is {why}: only tracked files read{kept}", True
        return f"no tracked file or folder {repo}/{rel}", True
    if rel.lower().endswith(IMAGES):
        return (f"{repo}/{rel} is an image: the planner looks at it itself, over the file bridge "
                "(planner-bridge.md)"), True
    return disk_file(root / rel, f"{repo}/{rel}", section, part, again, fields, records, match, outlined=True)


def _bare(text: str, section: str, part: int, match: str) -> bool:
    """A page past `SMALL_DOC` read with nothing asked of it: its outline (`page_outline`) answers."""
    return not section and not match and part < 1 and len(text.encode("utf-8")) > SMALL_DOC


def disk_file(path: Path, label: str, section: str, part: int, again: str, fields: str = "", records: str = "",
              match: str = "", outlined: bool = False) -> tuple[str, bool]:
    """A text file read as `repo` reads one: JSON by `fields`, `match` or `records`, else `doc_read`;
    `outlined`: a bare read of a long one gives its outline; `section` `search` (`data`; `repo` has
    its own): its lines holding `match`."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        return f"{label} doesn't read ({exc})", True
    if b"\0" in data[:8000]:
        return f"{label} is binary: only text files read", True
    try:
        text = data.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError:
        return f"{label} is not UTF-8 text", True
    if section.strip().lower() == "search":
        from .planner_search import line_search
        got, err = line_search(text, label, match, fields)
        return (got, True) if err else (paged(got, part, again), False)
    if match and label.lower().endswith(".json"):
        got, err = json_match(text, label, match, fields, records)
        return (got, True) if err else (paged(got, part, again), False)
    if fields.strip():
        got, err = json_fields(text, label, fields, records)
        return (got, True) if err else (paged(got, part, again), False)
    if records.strip() and not match:
        got, err = json_value(text, label, records)
        return (got, True) if err else (paged(got, part, again), False)
    if outlined and _bare(text, section, part, match):
        return page_outline(text, label, label.lower().endswith(MARKDOWN)), False
    return doc_read(text, label, section, part, again, match)


def _top(text: str, label: str) -> str:
    """A long page in one part: its sections with sizes, then its text from the top as far as
    the part holds, saying where it stops."""
    lines = text.splitlines()
    found = sections(text)
    heads = "\n".join(f"- {h} ({len(chr(10).join(lines[a:b]).encode('utf-8'))} bytes)" for h, a, b in found)
    head = f"{label}: {len(text.encode('utf-8'))} bytes. Sections:\n{heads}\n\n===== from the top\n\n"
    room = CAP - len(head.encode("utf-8")) - 200        # the footer
    if room < 1000:                                     # a list that fills the part alone
        return outline(text)
    body = parts(text, room)[0].rstrip("\n")
    n = len(body.splitlines())
    at = next((h for h, a, b in found if a < n < b), None)
    return (f"{head}{body}\n\n[lines 1-{n} of {len(lines)}{f', stopping inside *{at}*' if at else ''}; "
            "the rest by `section`, or `section: \"all\"` for the page in parts]")


def doc_read(text: str, label: str, section: str, part: int, again: str, match: str = "") -> tuple[str, bool]:
    """A page's read, by `repo`, `file`, `item` or `data`: a Markdown page over
    `CAP` as its section list and its top (`_top`), a missed section answered with the page or
    its outline, else `_text_read`."""
    doc = label.lower().endswith(MARKDOWN) and bool(sections(text))
    size = len(text.encode("utf-8"))
    small = size <= SMALL_DOC
    if section and section != "all" and section_text(text, section) is None and doc:
        # a guessed section that misses costs nothing more: the page whole when small, else its list
        miss = f"(no section {section!r} in {label}: "
        return (f"{miss}the page whole, {size} bytes)\n\n{text.rstrip()}" if small
                else f"{miss}its outline)\n\n{outline(text)}"), False
    if not section and not match and part < 1 and doc and size > CAP:
        return _top(text, label), False     # its section list, then as much as fits; a page that fits whole
    return _text_read(text, label, section, part, again, match)


def _text(path: Path) -> str | None:
    try:
        return read_text(path)
    except (OSError, UnicodeDecodeError):
        return None


def _file(path: Path, section: str, part: int, again: str, match: str = "", cap: int = CAP) -> tuple[str, bool]:
    text = _text(path)
    if text is None:
        return f"{path.name} doesn't exist or doesn't read", True
    return _text_read(text, path.name, section, part, again, match, cap)


def _text_read(text: str, label: str, section: str, part: int, again: str, match: str = "",
               cap: int = CAP) -> tuple[str, bool]:
    """`text` paged, narrowed to `section` (not `all`) and then to `match`'s bullet if given."""
    span = None
    if section and section != "all":
        if (span := section_span(text, section)) is None:
            heads = [h for h, _, _ in sections(text)] or [h for h, _, _ in sections(text, "### ")]
            return f"no section {section!r} in {label}; sections: {'; '.join(heads) or 'none'}", True
    if match:
        return bullet_read(text, match, label + (f" › {section}" if span else ""), span)
    if span:
        text = "\n".join(text.splitlines()[span[0]:span[1]]).rstrip()
    return paged(text, part, again, cap), False
