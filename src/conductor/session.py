"""`session.md`: the start digest a `session:` signal writes, so a planner session opens
with one signal and one read. It is the inbox since the previous read mark (conductor's own
reports past the planner's marker among its unreviewed reports), plus `state.md`'s lines a
start raises and each repo's maintenance facts."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from . import docbudget, git, inbox, nightshift, parked, resume, state
from .docbudget import is_doc, is_generated  # noqa: F401 - callers' names
from .audits import canonical
from .daemon_api import api_only
from .daemon_watch import STALL_FLAGS
from .config import Config
from .events import Event, EventLog
from .state import View
from .util import clock, parse_stamp, read_text, write_text

# Conductor's own checkout: `src/conductor/session.py` → the repo root. Its `planner-notes.md`
# (git-ignored, the planner's own file) holds the marker for conductor's hand-pasted prompts' reports.
CONDUCTOR_ROOT = Path(__file__).resolve().parents[2]
NOTES = "planner-notes.md"
MARKER = "Last report reviewed by the planner:"
LEDGER = Path("prompts") / "ledger.md"     # the run ledger: the order conductor's reports were written in

# What `state.md`'s *Maintenance* section tracks, in the planner's words.
MAINTENANCE = (("bug_hunt", "bug hunt"), ("general_cleanup", "general cleanup"), ("cleanup", "cleanup"),
               ("test_cleanup", "test cleanup"), ("claude_md_cleanup", "claude.md cleanup"),
               ("disk_cleanup", "disk space cleanup"))
SLOW_WINDOW = 5     # a `slow:` (or `friction:`) part named in two or more of a repo's last five reports
RETRO_FLOOR = 12    # non-template items finished since the last workflow retro before one is due regardless
RETRO_OVERRUN = 1.5     # a run this many times its first ETA (and `RETRO_OVERRUN_MINUTES` over) makes one due
RETRO_OVERRUN_MINUTES = 10
SIZES = "doc_sizes.json"    # in `.conductor/`: each digest's doc sizes, for the next one's growth


def _report_key(name: str) -> tuple[int, str] | None:
    """Natural order of a prompt name: 12 < 12a < 13."""
    m = re.match(r"(\d+)([a-z]*)(?:_|$)", name)
    return (int(m.group(1)), m.group(2)) if m else None


def ledger_order(root: Path) -> list[str]:
    """The run names of `prompts/ledger.md`'s `<time> done <name> → …` lines, oldest first
    (a rerun counts at its latest); [] without a ledger."""
    try:
        text = read_text(root / LEDGER)
    except (OSError, UnicodeDecodeError):
        return []
    names: dict[str, None] = {}
    for m in re.finditer(r"^\S+ done (\S+)", text, re.M):
        names.pop(m[1], None)
        names[m[1]] = None
    return list(names)


def reports_past_marker(root: Path) -> tuple[str | None, list[tuple[str, Path]]] | None:
    """The planner's marker (in `planner-notes.md`) and every `reports/<name>_report.md` of
    conductor's own repo past it, as (name, path); None without the notes file. A marker
    the ledger names (a prompt or a cleanup pass) orders by the ledger's `done` lines;
    otherwise numbered prompts in natural order. The marker line may start with `- ` or
    `**`; without one the marker is None and nothing is past it, as for an unnumbered
    marker the ledger lacks, since listing every report ever written would bury the planner."""
    notes = root / NOTES
    if not notes.is_file():
        return None
    marker = next((ln.lstrip("-* ").split(":", 1)[1].strip("* ") for ln in read_text(notes).splitlines()
                   if ln.lstrip("-* ").startswith(MARKER)), None)
    if marker is None:
        return None, []
    reports = {p.name.removesuffix("_report.md"): p for p in (root / "reports").glob("*_report.md")}
    if marker in (order := ledger_order(root)):
        return marker, [(name, reports[name]) for name in order[order.index(marker) + 1:] if name in reports]
    if (floor := _report_key(marker)) is None:
        return marker, []
    found = sorted((key, name) for name in reports if (key := _report_key(name)) and key > floor)
    return marker, [(name, reports[name]) for _, name in found]


def reports_head(root: Path, marker: str | None, found: list) -> str:
    """`Past `<MARKER> 12_x` in `<root>/planner-notes.md`:` (or `: none.`)."""
    if marker is None:
        return f"No `{MARKER}` line found in `{root / NOTES}`; nothing listed."
    return f"Past `{MARKER} {marker or '(none)'}` in `{root / NOTES}`" + (":" if found else ": none.")


def missing_handoff(root: Path) -> str:
    return f"- conductor's {NOTES} not found under `{root}`; nothing to list."


def report_status(text: str) -> str:
    """A report's `status:` line, from its first five non-blank lines."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return next((ln for ln in lines[:5] if ln.lower().startswith("status:")), "no status line")


def conductor_reports(root: Path | None = None) -> list[str]:
    """Conductor's own reports past the planner's marker, one line each with its status, for
    the inbox's *Unreviewed reports*: [] when none, or with no notes file or marker line
    (`review: all` says which)."""
    past = reports_past_marker(root or CONDUCTOR_ROOT)
    out = []
    for name, p in past[1] if past else []:
        try:
            status = report_status(read_text(p))
        except (OSError, UnicodeDecodeError):
            status = "no status line"
        status = status.split(":", 1)[1].strip() if status.lower().startswith("status:") else status
        out.append(f"- conductor's {name} **{status}** — `{p}`")
    return out


def slow_components(text: str | None) -> list[str]:
    """`tests ~25m, why, fix; build ~20m, …` → `["tests", "build"]`."""
    out = []
    for part in (text or "").split(";"):
        name = re.split(r"\s~|,", part.strip(), maxsplit=1)[0].strip().lower()
        if name:
            out.append(name)
    return out


def maintenance(cfg: Config, log: EventLog, view: View, repo: str,
                docs: tuple[dict, dict | None] | None = None) -> list[str]:
    """One repo's maintenance facts, with no judgement: when each template last ran and
    how many other items finished since, `CLAUDE.md`'s size, each tracked doc over
    `doc_budget_kb` (from `docs`, `doc_growth`'s pair), unused audit notes, and `slow:`
    causes repeated in recent reports."""
    fins = sorted((ev for ev in view.finishes.values() if ev.repo == repo), key=lambda e: e.id)
    fins = [ev for ev in fins if not ev.detail.get("resume_of")]     # questions about work, not work
    plain = [ev for ev in fins if not ev.detail.get("template")]
    live = {it.template: it.name for it in view.queued.get(repo, []) if it.template}
    live |= {canonical(rec.get("template")): rec["name"] for rec in view.running.values()
             if rec.get("repo") == repo and rec.get("template")}
    out = [f"### `{repo}`"]
    for tmpl, words in MAINTENANCE:
        # An item run under a template's old name (`general_audit`) counts as its new one.
        last = next((ev for ev in reversed(fins) if canonical(ev.detail.get("template")) == tmpl), None)
        since = sum(1 for ev in plain if last is None or ev.id > last.id)
        text = (f"{last.item.split('/', 1)[1]}, {clock(last.ts)} ({last.detail.get('status')})"
                if last else "never")
        text += f" · {since} non-template item(s) finished since" if last else f" · {since} non-template item(s) finished"
        if tmpl in live:
            text += f" · in flight: {live[tmpl]}"
        out.append(f"- {words}: {text}")
    claude_md = cfg.repos[repo] / "CLAUDE.md"
    try:
        data = claude_md.read_bytes()
        out.append(f"- `CLAUDE.md`: {len(data) / 1024:.1f} KB, {data.count(b'\n')} lines")
    except OSError:
        out.append("- `CLAUDE.md`: none")
    # While state.md still holds rulings, whether this repo has the doc they move to (else the
    # planner could learn it only from a `read` of the repo's folder).
    try:
        state_md = read_text(cfg.control / "state.md")
    except (OSError, UnicodeDecodeError):
        state_md = ""
    held = [k for k in state_sections(state_md) if "rulings" in k]
    if held:
        there = (cfg.repos[repo] / "docs" / "rulings.md").is_file()
        out.append(f"- `docs/rulings.md`: {'exists' if there else 'missing'} (state.md still has "
                   f"*{held[0].capitalize()}*)")
    if docs is not None:
        out += [ln for key in sorted(k for k in docs[0] if k.startswith(f"{repo}:"))
                if (ln := size_line(key, *docs, cfg.doc_budget_kb, "doc trim"))]
    notes = view.unused_notes(cfg, repo)
    out.append(f"- unused audit notes: {len(notes)}" + (f" ({', '.join(n.item.split('/', 1)[1] for n in notes)})"
                                                         if notes else ""))
    recent = fins[-SLOW_WINDOW:]
    named: dict[str, list[str]] = {}
    for ev in recent:
        for comp in dict.fromkeys(slow_components(inbox.slow_text(ev.detail))):
            named.setdefault(comp, []).append(ev.item.split("/", 1)[1].split("_", 1)[0])
    repeats = [f"{c} ({', '.join(ids)})" for c, ids in named.items() if len(ids) >= 2]
    out.append(f"- `slow:` repeated in the last {len(recent)} report(s): {'; '.join(repeats) or 'none'}")
    named = {}
    for ev in recent:
        for comp in dict.fromkeys(slow_components(friction_text(ev.detail))):
            named.setdefault(comp, []).append(ev.item.split("/", 1)[1].split("_", 1)[0])
    repeats = [f"{c} ({', '.join(ids)})" for c, ids in named.items() if len(ids) >= 2]
    out.append(f"- `friction:` repeated in the last {len(recent)} report(s): {'; '.join(repeats) or 'none'}")
    warned = inbox.warning_repeats(view, repo, SLOW_WINDOW)
    out.append(f"- `warnings:` kinds repeated in the last {len(recent)} report(s): "
               + ("; ".join(f"{k} ({', '.join(ids)})" for k, ids in warned.items()) or "none"))
    out.append(workflow_retro(log, view, repo, cfg.auto_retros))
    waiting, rules = parked.counts(cfg.control, repo)
    out.append(f"- parked edits waiting: {waiting}" + (f" ({rules} `[rules]`)" if rules else ""))
    return out


def doc_sizes(cfg: Config) -> dict[str, int]:
    """Bytes of the control `state.md`, `paged.md` and `habits.md` (keyed by name) and of each repo's tracked docs
    (`docbudget.repo_sizes`) in its main checkout (key `<repo>:<path>`)."""
    out = {}
    for name in ("state.md", *TRIMS):
        if (path := cfg.control / name).is_file():
            out[name] = path.stat().st_size
    for repo in cfg.repos:
        out |= {f"{repo}:{rel}": n for rel, n in docbudget.repo_sizes(cfg, repo).items()}
    return out


def doc_growth(cfg: Config) -> tuple[dict[str, int], dict[str, int] | None]:
    """This digest's doc sizes and the last digest's (None before the first), saving these
    for the next."""
    path = cfg.state_dir / SIZES
    try:
        prev = json.loads(read_text(path))
    except (OSError, ValueError):
        prev = None
    sizes = doc_sizes(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_text(path, json.dumps(sizes, indent=0, sort_keys=True) + "\n")
    return sizes, prev


def size_line(key: str, sizes: dict[str, int], prev: dict[str, int] | None, budget_kb: float,
              trim: str) -> str | None:
    """`- **due** <trim>: `<file>` 61.0 KB, budget 40 KB, +2.0 KB since the last digest`,
    or None when the file is absent or within its budget."""
    if (size := sizes.get(key)) is None or size <= budget_kb * 1024:
        return None
    name = key.split(":", 1)[-1]
    if prev is None:
        growth = "no earlier digest to compare"
    elif key not in prev:
        growth = "new since the last digest"
    else:
        growth = f"{(size - prev[key]) / 1024:+.1f} KB since the last digest"
    return f"- **due** {trim}: `{name}` {size / 1024:.1f} KB, budget {budget_kb:g} KB, {growth}"


def friction_text(detail: dict) -> str | None:
    """A finish's `friction:` worth counting, or None when absent or `none`."""
    text = (detail.get("friction") or "").strip()
    return text if text and text.lower().rstrip(".") != "none" else None


def friction_score(log: EventLog, fin: Event) -> tuple[int, list[str]]:
    """How much an item's run cost beyond its work, and why: its `friction:` parts, watch
    tells to it, questions that timed out to their default, watch `eta` flags (it overran
    its own estimate) and a red outcome."""
    item = fin.item
    parts = []
    if n := len(slow_components(friction_text(fin.detail))):
        parts.append(f"{n} friction")
    counts = {
        "watch tell": sum(1 for e in log.query(kinds=["tell"], item=item) if e.detail.get("by") == "watch"),
        "timed-out question": len(log.query(kinds=["default"], item=item)),
        "overrun": sum(1 for e in log.query(kinds=["watch_flag"], item=item) if e.detail.get("flag") == "eta"),
    }
    parts += [f"{v} {k}{'s' if v > 1 else ''}" for k, v in counts.items() if v]
    if fin.detail.get("status") == "red":
        parts.append("red")
    score = n + sum(counts.values()) + (2 if fin.detail.get("status") == "red" else 0)
    return score, parts


def overrun(log: EventLog, fin: Event) -> float | None:
    """How many times its first ETA an item ran (from its start), once that is
    RETRO_OVERRUN or more and over by RETRO_OVERRUN_MINUTES; else None."""
    start = log.last("start", item=fin.item)
    first = next((e for e in log.query(kinds=["progress"], item=fin.item, since_id=start.id if start else None)
                  if e.detail.get("eta") or e.detail.get("outline")), None)
    if first is None or start is None:
        return None
    rows = first.detail.get("outline") or []
    text = first.detail.get("eta") or (rows[-1].get("eta") if isinstance(rows[-1], dict) else None)
    due = nightshift.parse_eta(text, parse_stamp(first.ts))
    if due is None:
        return None
    began = parse_stamp(start.ts)
    planned, ran = (due - began).total_seconds(), (parse_stamp(fin.ts) - began).total_seconds()
    if planned <= 0 or ran < planned * RETRO_OVERRUN or ran - planned < RETRO_OVERRUN_MINUTES * 60:
        return None
    return ran / planned


STOP_RE = re.compile(r"\bstop(ped|ping)?\b", re.IGNORECASE)


def told_to_stop(log: EventLog, fin: Event) -> bool:
    """Matt or the planner told the item to stop (a `tell:` saying so, not conductor's own):
    a deliberate stop, so its `partial` is no workflow shortfall."""
    return any(e.item == fin.item and e.id < fin.id and e.detail.get("by") != "conductor"
               and STOP_RE.search(str(e.detail.get("text") or "")) for e in log.query(kinds=["tell"], item=fin.item))


MATT_RE = re.compile(r"^\W*matt\b\W*:", re.IGNORECASE)


def partial_parts(fin: Event) -> list[str]:
    """A finish's `partial:` line split on `;`: why each unmet bar is unmet."""
    return [p.strip() for p in str(fin.detail.get("partial") or "").split(";") if p.strip()]


HEADING_RE = re.compile(r"^\s*(?:#{1,6}\s+(.+?)|\*\*([^*]+)\*\*[.:]?)\s*$")
BULLET_RE = re.compile(r"^ ?(?:[-*•]|\d+[.)])\s+(.+)$")     # top level: a nested bullet is an option of its choice
QUESTION_N_RE = re.compile(r"\bquestion\s*#?\s*(\d+)\b", re.IGNORECASE)


def matt_choices(report: str) -> list[str]:
    """The choices a report lists for Matt: each top-level bullet's name (its bold lead, or what comes
    before its first `:`, a trailing number like `5.4` dropped) under a heading naming Matt
    (`## For Matt`, `**Pending Matt (4).**`), up to the next heading."""
    out, under = [], False
    for ln in report.splitlines():
        if h := HEADING_RE.match(ln):
            under = bool(re.search(r"\bmatt\b", h.group(1) or h.group(2) or "", re.IGNORECASE))
        elif under and (b := BULLET_RE.match(ln)):
            text = b.group(1)
            name = m.group(1) if (m := re.match(r"\*\*([^*]+)\*\*", text)) else text.split(":")[0]
            name = re.sub(r"[\s:]+\d+(?:\.\d+)?\s*(?:pt)?[\s:.]*$", "", name.strip(" *_`:.")).strip(" *_`:.")
            if len(name) >= 3:
                out.append(name)
    return out


def matt_on(parts: list[str], report: str, asked: list[str]) -> list[str | None]:
    """What each `matt:` part waits on: the questions the item raised that it names
    (`questions/<id>`, the id, or `question <n>`) and the choices it names that the report
    lists for Matt (`matt_choices`), `, `-joined; None for a bare label or a plain part."""
    choices = matt_choices(report)
    out = []
    for p in parts:
        nums = {m.group(1) for m in QUESTION_N_RE.finditer(p)}
        on = [f"questions/{q}" for q in asked if q in p or q.rsplit("__", 1)[-1] in nums]
        on += [f"choice: {c}" for c in choices if c.lower() in p.lower()]
        out.append(", ".join(dict.fromkeys(on)) if MATT_RE.match(p) and on else None)
    return out


def waits_on_matt(log: EventLog, fin: Event) -> bool:
    """A `partial` whose every unmet bar waits only on Matt's call (each `partial:` part led
    by `matt:`) and that never stalled (a quiet, eta or blocked watch flag on it): a design
    hand-off, not a workflow miss, so no retro on its `partial`. An overrun still counts.
    Conductor checks the label: each part must name a question the item raised or a
    choice its report lists for Matt (the finish's `matt_on`, `matt_on`); a bare label is plain."""
    parts, on = partial_parts(fin), fin.detail.get("matt_on") or []
    if fin.detail.get("status") != "partial" or not parts or len(on) != len(parts) or not all(on):
        return False
    return not any(e.detail.get("flag") in STALL_FLAGS for e in log.query(kinds=["watch_flag"], item=fin.item))


def finish_matt_on(log: EventLog, item_id: str, partial: str | None, report: Path) -> list[str | None] | None:
    """At a finish: `matt_on` for its `partial:` line, from its report and its `ask` events."""
    parts = [p.strip() for p in str(partial or "").split(";") if p.strip()]
    if not any(MATT_RE.match(p) for p in parts):
        return None
    asked = [str(e.detail.get("question")) for e in log.query(kinds=["ask"], item=item_id) if e.detail.get("question")]
    return matt_on(parts, read_text(report) if report.is_file() else "", asked)


def retro_trigger(log: EventLog, fin: Event) -> str | None:
    """Why this item alone makes a workflow retro due, or None. A red that is only the API's
    or a failed launch is none: there is no workflow to look back on. A
    `partial` that only waits on Matt (`waits_on_matt`) triggers only by overrunning."""
    if fin.detail.get("status") == "red" and api_only(fin.detail.get("reasons")):
        return None
    if fin.detail.get("status") == "partial" and told_to_stop(log, fin):
        return None
    if fin.detail.get("status") in ("partial", "red") and not waits_on_matt(log, fin):
        return str(fin.detail["status"])
    return f"ran {times:.1f}× its first ETA" if (times := overrun(log, fin)) else None


@dataclass
class Retro:
    """A repo's workflow retros (docs/retros.md): the latest self-audit that ran, the one
    queued or running, the non-template items finished since the newer of them was queued,
    and the item a retro is due on now with why (None when none is)."""
    last: Event | None
    pending: tuple[str, str] | None         # (item, "queued" | "running")
    since: list[Event]
    due: Event | None
    why: list[str]


def _resumable(fin: Event) -> bool:
    """A finish a self-audit can fork: it launched and its session's transcript is still in
    Claude Code's projects folder (`resume.prepare` fails the launch red otherwise: an item
    older than Claude Code's pruning, or a sandbox's fake session)."""
    sid = fin.detail.get("session_id")
    return bool(sid) and not any(str(r).startswith("launch failed") for r in fin.detail.get("reasons") or []) \
        and resume.session_file(str(sid)) is not None


def retros(log: EventLog, view: View, repo: str) -> Retro:
    """Where the repo's workflow retros stand. Items count from the newest self-audit's
    queueing (its `retro` or `enqueue` event; its finish when it has neither), so what
    finishes while one runs counts toward the next. One is due when any counted item went
    `partial` or `red` or overran (`retro_trigger`), or at RETRO_FLOOR of them, on the item
    with the most friction among those that triggered it (all of them, at the floor). Never
    on an item a self-audit already covers, or one with no session to fork."""
    audits: list[tuple[int, str, str, Event | None]] = []     # (marker, item, state, finish)
    for ev in view.finishes.values():
        if ev.repo == repo and canonical(ev.detail.get("template")) == "self_audit":
            audits.append((0, ev.item, "ran", ev))
    audits += [(0, i, "running", None) for i, rec in view.running.items()
               if rec.get("repo") == repo and rec.get("template") == "self_audit"]
    audits += [(0, it.id, "queued", None) for it in view.queued.get(repo, []) if it.template == "self_audit"]
    # A retro conductor queued and Matt cancelled stays cancelled: its item is covered and
    # the cancel counts as a marker, so what finished before it never brings one back.
    gone = [e for e in log.query(kinds=["retro"]) if e.repo == repo and e.item in view.cancelled]
    audits += [(0, e.item, "cancelled", None) for e in gone]
    covered = {ev.detail.get("resume_of") for ev in view.finishes.values() if ev.detail.get("template") == "self_audit"}
    covered |= {e.detail.get("of") for e in gone}
    covered |= {rec.get("resume_of") for rec in view.running.values() if rec.get("template") == "self_audit"}
    covered |= {it.resume_of for q in view.queued.values() for it in q if it.template == "self_audit"}
    marked = []
    for _, item, how, fin in audits:
        first = next((e for e in log.query(kinds=["retro", "enqueue"], item=item) if e.item == item), None)
        marked.append((first.id if first else fin.id if fin else 1 << 62, item, how, fin))
    ran = [m for m in marked if m[2] == "ran"]
    last = max(ran, key=lambda m: m[3].id)[3] if ran else None
    pend = max((m for m in marked if m[2] in ("running", "queued")), default=None, key=lambda m: m[0])
    floor = max((m[0] for m in marked), default=0)
    since = sorted((ev for ev in view.finishes.values() if ev.repo == repo and ev.id > floor
                    and not ev.detail.get("template") and not ev.detail.get("resume_of")), key=lambda e: e.id)
    triggers = {ev.id: why for ev in since if (why := retro_trigger(log, ev))}
    due, parts = None, []
    if triggers or len(since) >= RETRO_FLOOR:
        pool = [ev for ev in since if (ev.id in triggers or not triggers) and ev.item not in covered and _resumable(ev)
                and not (ev.detail.get("status") == "red" and api_only(ev.detail.get("reasons")))
                and not (ev.detail.get("status") == "partial" and told_to_stop(log, ev))]
        if pool:
            (_, why), due = max(((friction_score(log, ev), ev) for ev in pool), key=lambda s: (s[0][0], s[1].id))
            trigger = triggers.get(due.id)
            why = [w for w in why if w != trigger]
            parts = ([trigger] if trigger else []) + why or ["no friction recorded; the latest"]
    return Retro(last, (pend[1], pend[2]) if pend else None, since, due, parts)


def farmed(log: EventLog, item: str) -> bool:
    """Whether `item` ran with the farm: its retro then gets `remote: true`, since a template
    has no farm by default and its look back may need a short read."""
    ev = log.last("start", item=item)
    return bool(ev and ev.detail.get("remote"))


def workflow_retro(log: EventLog, view: View, repo: str, auto: bool = False) -> str:
    """The digest's line: the last retro, the one queued or running, the items counted
    since, and the one due. With `auto` (`[defaults] auto_retros`) conductor queues a due
    one itself, so it reads as queued or ran; **due** (the planner queues it at start) only without."""
    r = retros(log, view, repo)
    text = (f"{r.last.item.split('/', 1)[1]}, {clock(r.last.ts)}" if r.last else "never")
    if r.pending:
        text += f" · {r.pending[1]}: {r.pending[0].split('/', 1)[1]}"
    text += f" · {len(r.since)} non-template item(s) finished since"
    if r.due:
        what = f"post-audit {r.due.item.split('/', 1)[1]} ({', '.join(r.why)})"
        if not auto:
            farm = ", `remote: true`" if farmed(log, r.due.item) else ""
            text += (f" · **due**: {what}: queue it now (`queue_item`, `meta` `resume: {r.due.item}`, `template: "
                     f"self_audit`{farm}, body empty); if it would hold up something running, raise it first instead")
        elif r.pending:
            text += f" · next: {what}, queued once {r.pending[0].split('/', 1)[1]} ends"
        elif repo in view.paused:
            text += f" · next: {what}, queued when `{repo}` resumes"
        else:
            text += f" · next: {what}, conductor queues it"
    return f"- workflow retro: {text}"


def state_sections(text: str) -> dict[str, list[str]]:
    """`state.md`'s `## ` sections by lowercased heading (any `(…)` after the name dropped),
    each body's lines as written."""
    out: dict[str, list[str]] = {}
    body: list[str] | None = None
    for ln in text.splitlines():
        if ln.startswith("## "):
            body = out.setdefault(ln[3:].split("(", 1)[0].strip().lower(), [])
        elif ln.startswith("# "):
            body = None
        elif body is not None:
            body.append(ln)
    return out


DATED = re.compile(r"\b20\d\d-\d\d-\d\d\b|\b\d{1,2}/\d{1,2}\b|\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w* \d{1,2}\b"
                   r"|\(\d{1,2}(:\d\d)?\s?[ap]m\)|#\d{3,}")
FOLD_SHOW = 3       # lines a fold hint names


def fold_candidates(text: str) -> list[str]:
    """`state.md`'s top-level bullets that carry two or more indented sub-bullets, biggest
    sub-bullet text first, at most `FOLD_SHOW`: `*Section*: "line start…" (N sub-bullets,
    M dated, 2.1 KB)`. What a planner day appends (dated sub-bullets) and what folding each
    into its line, as it now stands, removes."""
    found = []
    for name, body in state_sections(text).items():
        parent, subs = None, []
        for ln in [*body, "- "]:            # a sentinel bullet closes the last one
            if ln.startswith(("- ", "* ")):
                if parent and len(subs) >= 2:
                    size = sum(len(s.encode("utf-8")) + 1 for s in subs)
                    head = parent[2:].strip()
                    head = head if len(head) <= 50 else head[:50].rstrip() + "…"
                    dated = sum(1 for s in subs if DATED.search(s))
                    found.append((size, f'*{name.capitalize()}*: "{head}" ({len(subs)} sub-bullets, '
                                        f'{dated} dated, {size / 1024:.1f} KB)'))
                parent, subs = ln, []
            elif parent and ln[:1].isspace() and ln.lstrip().startswith(("- ", "* ")):
                subs.append(ln)
            elif parent and ln[:1].isspace() and ln.strip() and subs:
                subs[-1] += "\n" + ln        # a sub-bullet's continuation counts with it
    return [line for _, line in sorted(found, key=lambda f: -f[0])[:FOLD_SHOW]]


TRIMS = {"paged.md": "trim paged", "habits.md": "trim habits"}     # control files with a KB budget, and the op


def budgets(cfg: Config) -> dict[str, float]:
    """`TRIMS`' files and their `[defaults]` budgets in KB."""
    return {"paged.md": cfg.paged_budget_kb, "habits.md": cfg.habits_budget_kb}


def state_size(control: Path, targets: list[str], budget_kb: float, others: dict[str, float] | None = None) -> dict:
    """For a request that wrote `state.md` and left it past `budget_kb` (`[defaults] state_budget_kb`):
    its size, the budget and the lines to fold (`fold_candidates`), for the request event and its receipt;
    and under `over`, each of `others` (`budgets`) it wrote past its budget, as [KB, budget]; else {}."""
    over = {name: [round(n / 1024, 1), kb] for name, kb in (others or {}).items()
            if name in targets and (path := control / name).is_file() and (n := path.stat().st_size) > kb * 1024}
    out = {"over": over} if over else {}
    if "state.md" not in targets:
        return out
    try:
        text = read_text(control / "state.md")
    except (OSError, UnicodeDecodeError):
        return out
    size = len(text.encode("utf-8"))
    if size <= budget_kb * 1024:
        return out
    if split := unsplit(text):
        return out | {"state_kb": round(size / 1024, 1), "state_budget_kb": budget_kb, "split": split}
    return out | {"state_kb": round(size / 1024, 1), "state_budget_kb": budget_kb, "fold": fold_candidates(text)}


def split_text(sections: list[str]) -> str:
    """`split state is due: *Planner habits* → habits.md, …`"""
    return "split state is due: " + ", ".join(f"*{s.capitalize()}* → `{SPLIT[s]}`" for s in sections)


def state_warning(detail: dict) -> str | None:
    """A request receipt's warning for `state_size`'s fields: split an unsplit state.md,
    else fold before it grows."""
    if not detail.get("state_kb"):
        return None
    head = f"state.md is {detail['state_kb']:g} KB, past its {detail.get('state_budget_kb', 15):g} KB budget: "
    if split := detail.get("split"):
        return head + split_text(split)
    fold = detail.get("fold") or []
    return head + (f"fold these lines' sub-bullets into the line as it now stands (fold state): {'; '.join(fold)}"
                   if fold else "trim state is due")


STATE_WARN_STEP_KB = 1.0    # a receipt warns again once state.md is this much past the last warning


def _kb(detail: dict, name: str) -> float | None:
    """The size a request event logged for `name` past its budget, else None."""
    return detail.get("state_kb") if name == "state.md" else ((detail.get("over") or {}).get(name) or [None])[0]


def state_warn_due(log: EventLog, request: Event, name: str = "state.md") -> bool:
    """Whether `request`'s receipt carries `name`'s size warning (not on every receipt,
    which would repeat the same fold list): the first over-budget request
    since the newest session start does, then one that is `STATE_WARN_STEP_KB` past the size
    last warned at, or that asks a split where the last asked a fold."""
    if not _kb(request.detail, name):
        return False
    cp = log.last("checkpoint", has="session")
    warned = None                       # (kb, split?) at the last warning
    for ev in log.query(since_id=cp.id if cp else None, kinds=["request"]):
        if ev.id > request.id or not (kb := _kb(ev.detail, name)):
            continue
        split = bool(ev.detail.get("split"))
        due = warned is None or kb >= warned[0] + STATE_WARN_STEP_KB or (split and not warned[1])
        if ev.id == request.id:
            return due
        if due:
            warned = (kb, split)
    return True


def size_warnings(log: EventLog, request: Event) -> str | None:
    """A request receipt's size warnings, each once a session then a step worse: state.md's
    (`state_warning`), then each `TRIMS` file's (`paged.md is 21 KB, past its 15 KB budget: trim paged is due`)."""
    out = [w for w in [state_warning(request.detail)] if w and state_warn_due(log, request)]
    out += [f"{name} is {kb:g} KB, past its {budget:g} KB budget: {TRIMS[name]} is due"
            for name, (kb, budget) in (request.detail.get("over") or {}).items()
            if name in TRIMS and state_warn_due(log, request, name)]
    return "; ".join(out) or None


def due_items(lines: list[str]) -> list[str]:
    """The top-level bullet items (with their indented continuation lines) saying `due`."""
    items: list[list[str]] = []
    for ln in lines:
        if ln.startswith(("- ", "* ")):
            items.append([ln])
        elif items and ln.startswith((" ", "\t")) and ln.strip():
            items[-1].append(ln)
        else:
            items.append([])            # a blank or paragraph line ends the item
    return [ln for it in items if it and re.search(r"\bdue\b", " ".join(it), re.I) for ln in it]


def from_state(control: Path) -> list[str]:
    """`state.md`'s lines a session start raises, copied as written: *Waiting on Matt* and
    *Open questions* whole, and the *Pending fixes* items marked due (*Maintenance*'s: `maintenance_due`)."""
    try:
        sections = state_sections(read_text(control / "state.md"))
    except (OSError, UnicodeDecodeError):
        return ["## From state.md", "", "No `state.md` readable."]
    out = ["## From state.md"]
    for name, due in (("Waiting on Matt", False), ("Open questions", False), ("Pending fixes", True)):
        out += ["", f"### {name}" + (", due" if due else "")]
        if (body := sections.get(name.lower())) is None:
            out.append(f"No *{name}* section.")
            continue
        lines = due_items(body) if due else body
        while lines and not lines[0].strip():
            lines = lines[1:]
        while lines and not lines[-1].strip():
            lines = lines[:-1]
        out += lines or ["none marked due" if due else "empty"]
    return out


# A last-run record with its template names, numbers and dates taken out leaves only these.
RUN_WORDS = re.compile(r"\b(?:workflow retros?|post-audits?|" + "|".join(w for _, w in reversed(MAINTENANCE)) + r"|last|runs?|ran|of|and"
                       r"|never|done|partial|none|on|(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*)\b", re.I)


def _clauses(text: str) -> list[str]:
    """`text` cut after each `;` and sentence end outside parentheses."""
    out, start, depth = [], 0, 0
    for i, ch in enumerate(text):
        depth = max(0, depth + (ch == "(") - (ch == ")"))
        if depth == 0 and text[i + 1:i + 2] == " " and (ch == ";" or ch == "." and re.match(r" [A-Z*`]", text[i + 1:])):
            out.append(text[start:i + 1].strip())
            start = i + 1
    return [c for c in [*out, text[start:].strip()] if c]


# A project's own trigger for a template: `General cleanup: after ~20 feature items`, `Triggers: …`.
THRESHOLD = re.compile(r"\btriggers\b|\b(?:after|every) (?:about |around )?~?\d+", re.I)


def maintenance_due(control: Path) -> list[str]:
    """`state.md`'s *Maintenance* items marked due and those giving the project's own thresholds
    (they win over planner.md's defaults), for the head of the digest's facts, without the
    clauses that only record when a template last ran: the facts say that."""
    try:
        body = state_sections(read_text(control / "state.md")).get("maintenance")
    except (OSError, UnicodeDecodeError):
        return []                       # `from_state` says so
    if body is None:
        return ["No *Maintenance* section in `state.md`."]
    items: list[list[str]] = []
    due = due_items(body)
    for ln in body:
        if ln.startswith(("- ", "* ")):
            items.append([ln])
        elif items and items[-1] and ln.startswith((" ", "\t")) and ln.strip():
            items[-1].append(ln)
        else:
            items.append([])            # a blank or paragraph line ends the item
    items = [it for it in items if it and (it[0] in due or THRESHOLD.search(" ".join(it)))]
    out = [ln[m.start():] if (m := re.search(r"\btriggers\b", ln, re.I)) else ln
           for ln in body if ln.strip() and not ln.startswith(("- ", "* ", " ", "\t")) and THRESHOLD.search(ln)]
    for it in items:
        lead, text = re.match(r"([-*] (?:`[^`]+`: )?)(.*)", " ".join(ln.strip() for ln in it)).groups()
        said = _clauses(text)
        kept = [c for c in said if re.search(r"[^\W\d_]", RUN_WORDS.sub("", c))]
        if len(kept) == len(said):
            out += it                   # as written
        elif kept:
            out.append(lead + " ".join(kept))
    return ["From `state.md`:", *out] if out else []


HABITS_NOTE = "The planner's own rules, from `{source}`: follow them; never list them to Matt."
# What a split moves out of `state.md`: its control file, or (rulings) the code repo's doc.
SPLIT = {"planner habits": "habits.md", "paged": "paged.md", "standing rulings": "docs/rulings.md"}


def control_section(control: Path, name: str) -> tuple[list[str], str] | None:
    """A section a split moved to its own control file (`SPLIT`: `habits.md`, `paged.md`):
    that file's lines (its `# ` title dropped) when it exists, else `state.md`'s section,
    so an unsplit project reads as before; with the file it came from. None if neither reads."""
    own = control / SPLIT[name]
    try:
        if own.is_file():
            return [ln for ln in read_text(own).splitlines() if not ln.startswith("# ")], own.name
        return state_sections(read_text(control / "state.md")).get(name) or [], "state.md"
    except (OSError, UnicodeDecodeError):
        return None


def unsplit(text: str) -> list[str]:
    """The `state.md` sections a split moves out still in it with content: `Planner
    habits`, `Paged`, `Standing rulings`, as written in `SPLIT`."""
    return [name for name, body in state_sections(text).items()
            if name in SPLIT and any(ln.strip() for ln in body)]


def planner_habits(control: Path) -> list[str]:
    """The planner's habits whole (`habits.md`, else `state.md`'s *Planner habits*), under
    their own heading so the planner follows them without relaying them as fixes; nothing
    when absent or empty."""
    if (found := control_section(control, "planner habits")) is None:
        return []
    body, source = found
    lines = [ln for ln in "\n".join(body).strip("\n").splitlines() if ln.strip().lower() != "## planner habits"]
    lines = "\n".join(lines).strip("\n").splitlines()
    return (["## Planner habits", "", HABITS_NOTE.format(source=source), "", *lines]
            if any(ln.strip() for ln in lines) else [])


def habits_count(control: Path) -> int:
    """How many top-level habits the planner keeps (`habits.md`, else `state.md`'s section)."""
    found = control_section(control, "planner habits")
    return sum(1 for ln in found[0] if ln.startswith(("- ", "* "))) if found else 0


def habits_source(control: Path) -> str | None:
    return found[1] if (found := control_section(control, "planner habits")) else None


HABITS_CAP = 15     # planner.md: `habits.md` stays at this many or fewer; the planner prunes it, processing a retro


def habits_line(control: Path) -> str | None:
    """`- **due** trim habits: `habits.md` 17 habits, cap 15 (…)` when the planner habits
    (`habits.md`, else `state.md`'s section) hold more top-level bullets than `HABITS_CAP`."""
    if (found := control_section(control, "planner habits")) is None:
        return None
    source, count = found[1], habits_count(control)
    if count <= HABITS_CAP:
        return None
    return (f"- **due** trim habits: `{source}` {count} habits, cap {HABITS_CAP}: "
            "you prune it to the cap, by edit_state, while processing the next retro's report")


def next_number(log: EventLog) -> int:
    """The number the next planner session takes: one more than the `session:` checkpoints
    logged so far (`session` in their detail), so it continues from history."""
    return 1 + sum(1 for ev in log.query(kinds=["checkpoint"]) if ev.detail.get("session"))


def title(cfg: Config, cp: Event) -> str:
    """`AIcomplete session 12`: the planner's first line and claude.ai's chat title."""
    return f"{cfg.name} session {cp.detail.get('number', '?')}"


def render(cfg: Config, log: EventLog, view: View, cp: Event, rel: str, top: int,
           root: Path | None = None) -> str:
    """The digest: the inbox since the previous read mark, headed by the session's
    checkpoint, then `state.md`'s due lines and the maintenance facts. The project's
    `[links]` come first, above everything else. Saves this digest's doc sizes for the next."""
    docs = doc_growth(cfg)
    links = "".join(f"- {name}: {url}\n" for name, url in cfg.links.items())
    # The planner's first line after Start's calls copies the heading, so claude.ai titles the chat by it.
    head = (f"# {title(cfg, cp)}\n\n"
            + (f"## Links\n\n{links}\n" if links else "")
            + f"Written for `{rel}` at {clock(cp.ts)}: {inbox.checkpoint_name(cp)}. "
            f"The read mark moves to #{top} as this is written; no `read:` is needed.\n\n"
            # Start step 6's access request copies these: guessed, one missing path fails it.
            f"Repos: {', '.join(f'`{p}`' for p in cfg.repos.values()) or 'none'}"
            # Until a repo has a remote, every digest says so; nothing about push or sync.
            + "".join(f"\n\n**{git.NO_REMOTE.format(repo=r)}**" for r in git.remote_missing(cfg.repos, ttl=0))
            # Pushing is on by default; a repo with it off says so every session until it is on.
            + "".join(f"\n\n**{git.PUSH_OFF.format(repo=r)}**" for r in cfg.repos if not cfg.opts(r).push)
            + (f"\n\n**{git.CONTROL_NO_REMOTE.format(name=cfg.control.name)}**"
               if git.has_remote(cfg.control) is False else "")
            # A daemon's abnormal end, so a crash does not go unseen.
            + (f"\n\n**Daemon: {ended}.**" if (ended := state.abnormal_end(state.daemon_info(cfg))) else ""))
    body = inbox.render(cfg, log, view, heading=head, root=root)     # conductor's reports sit in its *Unreviewed reports*
    # The habits come with planner.md (`start_session`), not here, where they would swell the
    # digest re-read with it; a line says where they are.
    habits = [f"*Planner habits*: {n} in `{src}`, returned with planner.md: follow them, never list them."
              ] if (n := habits_count(cfg.control)) and (src := habits_source(cfg.control)) else []
    out = [body.rstrip(), "", *from_state(cfg.control), *([""] + habits if habits else []), "", "## Maintenance facts",
           *maintenance_due(cfg.control)]
    try:
        state_text = read_text(cfg.control / "state.md")
    except (OSError, UnicodeDecodeError):
        state_text = ""
    split = unsplit(state_text)
    if state_line := size_line("state.md", *docs, cfg.state_budget_kb, "split state" if split else "trim state"):
        out.append(state_line)
        if split:
            out.append(f"  - {split_text(split).removeprefix('split state is due: ')}")
        else:
            out += [f"  - fold: {f}" for f in fold_candidates(state_text)]
    if habits_cap := habits_line(cfg.control):
        out.append(habits_cap)
    out += [ln for name, kb in budgets(cfg).items() if (ln := size_line(name, *docs, kb, TRIMS[name]))]
    for repo in cfg.repos:
        out += maintenance(cfg, log, view, repo, docs)
    return "\n".join(out) + "\n"
