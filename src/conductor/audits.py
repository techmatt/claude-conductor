"""Audit notes and the standard prompt templates conductor owns.

An item with `audit: true` (or `template: general_cleanup` or `self_audit`) keeps notes beside its
report, `reports/<repo>__NNN_name.audit.md`. A `template: cleanup` or `general_cleanup` item
is handed every note of its repo not yet used; an `audit_used` event records the notes one
used (a general cleanup, its own too) or an `audit_used:` signal marked, so the next one
sees only newer ones. The template texts live in `templates/` beside this module, versioned with the repo.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .config import Config
from .events import Event
from .util import clock, read_text

TEMPLATE_DIR = Path(__file__).with_name("templates")
TEMPLATES = ("cleanup", "general_cleanup", "test_cleanup", "disk_cleanup", "claude_md_cleanup",
             "content_cleanup", "bug_hunt", "self_audit", "watch", "emergency")  # what `template:` may name
# Old names, still read: "audit" is kept for passes that only read and take notes, so the
# ones that edit were renamed (prompts 36 and 54). Items and events written before keep theirs.
ALIASES = {"general_audit": "general_cleanup", "test_perf": "test_cleanup", "disk_audit": "disk_cleanup",
           "content_audit": "content_cleanup"}


def canonical(name: str | None) -> str | None:
    """A template's current name: an alias (`general_audit`) → `general_cleanup`."""
    return ALIASES.get(name, name) if isinstance(name, str) else name


def _named(*names: str) -> tuple[str, ...]:
    """`names` plus their aliases, so a run record or event written before a rename matches."""
    return names + tuple(old for old, new in ALIASES.items() if new in names)


NOTE_TEMPLATES = _named("general_cleanup", "self_audit")   # keep audit notes without `audit: true`
USES_NOTES = _named("cleanup", "general_cleanup")          # take unused notes; a finish not red logs `audit_used`
# What they are handed is fixed at launch, so they never stage.
NO_STAGE = _named("cleanup", "general_cleanup", "disk_cleanup", "watch", "emergency")
# Repo-wide templates that run alone in their repo: nothing starts beside one save a readonly
# item once it runs (it touches no checkout and never merges), and nothing behind one in
# its queue starts early (`state.early_starts`), so they are never starved.
EXCLUSIVE = _named("cleanup", "general_cleanup", "test_cleanup", "disk_cleanup", "claude_md_cleanup",
                   "content_cleanup")
# Exclusive templates that measure (test times, disk use): anything beside them skews the
# numbers, so not even a readonly item starts beside one.
MEASURES = _named("test_cleanup", "disk_cleanup")


def template_text(name: str) -> str:
    return read_text(TEMPLATE_DIR / f"{canonical(name)}.md")


def template_version(name: str) -> str:
    """The first 12 hex digits of the template's sha256: which text an item was sent."""
    return hashlib.sha256(template_text(name).encode("utf-8")).hexdigest()[:12]


def fill(text: str, **values: str) -> str:
    """`{{name}}` placeholders, so the texts need no brace escaping."""
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def note_path(cfg: Config, repo: str, name: str) -> Path:
    report = cfg.report_path(repo, name)
    return report.with_name(report.stem + ".audit.md")


def writes_notes(meta: dict) -> bool:
    """An item (its front-matter or run record) that keeps audit notes: `audit: true`, a
    note-keeping template, or a readonly item that isn't a watch or an emergency response."""
    return (bool(meta.get("audit")) or meta.get("template") in NOTE_TEMPLATES
            or bool(meta.get("readonly")) and meta.get("template") not in ("watch", "emergency"))


@dataclass
class Note:
    item: str           # the item that wrote it
    path: Path
    finish: Event       # its finish event
    used_by: Event | None = None      # the `audit_used` event that consumed it


def pending(count: int, items: list[str] | None = None) -> str:
    """The *audit pending* marker the app, the inbox and `conductor status` share:
    `audit pending: 3 audit notes`, with the items' short names when given."""
    text = f"audit pending: {count} audit note{'' if count == 1 else 's'}"
    return text + (f" ({', '.join(i.split('/', 1)[-1] for i in items)})" if items else "")


def notes(cfg: Config, repo: str, finishes: dict[str, Event], used: dict[str, Event],
          claimed: set[str] = frozenset(), include_used: bool = False) -> list[Note]:
    """A repo's audit notes, oldest first: finished items that kept notes and left a
    non-empty file. Unless `include_used`, only those no cleanup has used and no live
    cleanup (running or staged) has claimed."""
    out = []
    for item_id, ev in finishes.items():
        if ev.repo != repo or not writes_notes(ev.detail):
            continue
        if not include_used and (item_id in used or item_id in claimed):
            continue
        path = note_path(cfg, repo, item_id.split("/", 1)[1])
        try:
            if not path.is_file() or not read_text(path).strip():
                continue
        except (OSError, UnicodeDecodeError):
            continue
        out.append(Note(item_id, path, ev, used.get(item_id)))
    return sorted(out, key=lambda n: n.finish.id)


# `templates/audit.md`'s headings, however an executor marks them up (`## X`, `- X:`, `**X**`).
_HEAD = r"^[#*\-\s]*({})\b[^\n]*$"
DECISION_HEADING = re.compile(_HEAD.format("needs a decision"), re.IGNORECASE)
OTHER_HEADING = re.compile(_HEAD.format("poorly structured|slower than expected|re-?derived or re-?read|"
                                        "refactor or clean ?up|"
                                        "docs that would have saved time"), re.IGNORECASE)
NOTHING = re.compile(r"\W*(nothing to note|none)\W*", re.IGNORECASE)


def decisions(path: Path) -> list[str]:
    """The bullets under a notes file's *Needs a decision* heading, up to the next heading:
    the planner rules on them at review, rather than a cleanup deferring them back as
    "planner's call" two hops later. "Nothing to note" isn't one."""
    try:
        lines = read_text(path).splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    out, inside = [], False
    for line in lines:
        if DECISION_HEADING.match(line):
            inside = True
            if ":" in line and (rest := line.split(":", 1)[1].strip(" *")):
                out.append(rest)            # `- Needs a decision: X`, the note on its line
        elif OTHER_HEADING.match(line) or line.startswith("#"):
            inside = False
        elif inside and (m := re.match(r"^\s*[-*]\s+(.*\S)", line)):
            out.append(m.group(1))
        elif inside and out and line.strip():
            out[-1] += " " + line.strip()   # a bullet wrapped onto the next line
    return [n for n in out if not NOTHING.fullmatch(n)]


SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z`(\"'*])")
PICK_RE = re.compile(r"\bpick\b\s*[:(]?", re.IGNORECASE)


def decision_gist(note: str) -> str:
    """A *Needs a decision* note as the brief inbox shows it: its first sentence whole, then
    the sentence giving its default (`Pick: …`) when that is a later one; never a cut-off
    fragment, which can lose the default."""
    sentences = SENTENCE_END.split(note.strip())
    first = sentences[0]
    if PICK_RE.search(first):
        return first
    pick = next((s for s in sentences[1:] if PICK_RE.search(s)), None)
    return f"{first} {pick}" if pick else first


CARRIED = 0.4           # share of a note's words one bullet of the report holds when it carries that note


def uncarried(notes: list[str], report: str, asked: list[str] = ()) -> list[str]:
    """The *Needs a decision* notes that no bullet of the `report`'s sections asking Matt or
    blocking (`planner_read.DECIDES`: what every read of it gives whole), nor open question
    (`asked`, printed under *Questions*), carries. A report rewords its notes, so by share of
    words; a note it leaves out is always returned."""
    from .planner_read import DECIDES, bullets, sections        # imports this module's callers
    lines, held = report.splitlines(), [_words(q) for q in asked]
    for head, a, b in sections(report):
        if DECIDES.search(head):
            held += [_words(" ".join(lines[a + x:a + y])) for x, y in bullets("\n".join(lines[a:b]))]
    return [n for n in notes if not (w := _words(n)) or not any(len(w & h) >= CARRIED * len(w) for h in held)]


def decisions_said(notes: list[str], report: Path, asked: list[str] = ()) -> str:
    """What follows an item's count of notes needing a decision: the gists of those neither
    its report nor its open questions carry."""
    try:
        text = read_text(report)
    except (OSError, UnicodeDecodeError):
        text = ""
    left = uncarried(notes, text, asked)
    held = len(notes) - len(left)
    where = "" if not held else " (in its report)" if not left and not asked else (
        f" ({held} in its report{' or question' if asked else ''})")
    return where + (": " + "; ".join(decision_gist(n) for n in left) if left else "")


BULLET_RE = re.compile(r"^\s{0,3}[-*]\s+(.*\S)")
WORD_RE = re.compile(r"[a-z0-9_]{3,}")
STOP = frozenset("the and for not that this with was are but its it's has have from into than then when which "
                 "would could should only also each one any all".split())
SAME = 0.6              # word overlap (Jaccard) at which two bullets raise the same problem
HANDLED_NOTES = 30      # how many of the newest handled notes a cleanup's are checked against


def _words(text: str) -> frozenset[str]:
    return frozenset(w for w in WORD_RE.findall(text.lower().replace("`", "")) if w not in STOP)


def same_problem(a: frozenset[str], b: frozenset[str]) -> bool:
    """Do two notes' bullets (as `_words`) raise the same problem? Whole-word overlap: a
    rewording shares most of its words; a short bullet must match outright."""
    if not a or not b:
        return False
    if min(len(a), len(b)) < 4:
        return a == b
    return len(a & b) / len(a | b) >= SAME


def _bullet_words(text: str) -> list[frozenset[str]]:
    return [_words(m.group(1)) for ln in text.splitlines() if (m := BULLET_RE.match(ln))]


def render_notes(cfg: Config, ids: list[str], finishes: dict[str, Event], handled: list[Path] = ()) -> str:
    """The notes a cleanup was handed, inlined for its prompt: executors never see the
    control folder. Deduped: a bullet raising what one of the `handled` notes (those
    an earlier cleanup used) raised is left out, so a cleanup never re-raises it; a bullet
    repeating an earlier one in this batch is merged into it, which then names every
    item that raised it, so the cleanup fixes the class at once."""
    old = []
    for path in handled:
        try:
            old += _bullet_words(read_text(path))
        except (OSError, UnicodeDecodeError):
            continue
    seen: list[tuple[frozenset[str], list[str], list[str], int]] = []   # words, lines, also-by, line index
    dropped, notes = 0, []
    for item_id in ids:
        repo, _, name = item_id.partition("/")
        try:
            text = read_text(note_path(cfg, repo, name)).strip()
        except (OSError, UnicodeDecodeError) as exc:
            notes.append((item_id, [f"(could not read the notes: {exc})"]))
            continue
        lines, skipping = [], False
        for ln in text.splitlines():
            if m := BULLET_RE.match(ln):
                w = _words(m.group(1))
                if any(same_problem(w, o) for o in old):
                    dropped, skipping = dropped + 1, True
                    continue
                if hit := next((s for s in seen if same_problem(w, s[0])), None):
                    hit[2].append(name)
                    skipping = True
                    continue
                skipping = False
                seen.append((w, lines, [], len(lines)))
            elif skipping and ln.strip() and ln[:1].isspace():
                continue                    # a dropped bullet's continuation line
            else:
                skipping = False
            lines.append(ln)
        notes.append((item_id, lines))
    for _, lines, also, at in seen:
        if also:
            lines[at] += f" (raised again by {', '.join(dict.fromkeys(also))}: one problem; fix it everywhere)"
    parts = []
    for item_id, lines in notes:
        repo, _, name = item_id.partition("/")
        repo, _, name = item_id.partition("/")
        ev = finishes.get(item_id)
        when = f", finished {ev.detail.get('status')} {clock(ev.ts)}" if ev else ""
        if ev and ev.detail.get("template") == "self_audit" and ev.detail.get("resume_of"):
            when += f": a self-audit of {ev.detail['resume_of']}, written by its own session"
        elif ev and ev.detail.get("resume_of"):
            when += f": notes from a resume of {ev.detail['resume_of']}"
        text = "\n".join(lines).strip() or "(every bullet repeats an earlier note)"
        parts.append(f"### Notes from {item_id}{when}\n\n{text}\n")
    if dropped:
        parts.append(f"({dropped} bullet{'s' if dropped > 1 else ''} left out: an earlier cleanup already "
                     "handled the same problem. Don't raise it again.)\n")
    return "\n".join(parts)


# ---------------------------------------------------------------- disk cleanup
def tree_size(path: Path) -> int:
    """Bytes under `path`, never following a symlink or junction (a Drive-homed folder
    or a worktree's shared link would count its target twice, or walk off the folder)."""
    total, stack = 0, [path]
    while stack:
        try:
            with os.scandir(stack.pop()) as it:
                for entry in it:
                    try:
                        if entry.is_symlink() or entry.is_junction():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


def control_usage(cfg: Config, repo: str) -> str:
    """What the control folder occupies, by location, as a markdown table: a disk
    cleanup's executor never sees the control folder, so conductor measures it."""
    control = cfg.control
    rows: list[tuple[str, int]] = []
    logs = [p for pat in ("*.log", "*.log.gz") for p in (control / "reports").glob(pat) if p.is_file()]
    log_bytes = sum(p.stat().st_size for p in logs)
    mine = sum(p.stat().st_size for p in logs if p.name.startswith(f"{repo}__"))
    rows.append((f"`reports/*.log`, `*.log.gz` (run logs, a finished one gzipped; {human(mine)} of it "
                 f"`{repo}`'s)", log_bytes))
    rows.append(("`reports/`, everything else (reports, prompts, audit notes)",
                 tree_size(control / "reports") - log_bytes))
    rows.append(("`events.db` (with `-wal`, `-shm`)",
                 sum(p.stat().st_size for p in control.glob("events.db*") if p.is_file())))
    named = {"reports", ".git", ".conductor", "done"}
    for rel in (".git", ".conductor", "done"):
        rows.append((f"`{rel}/`", tree_size(control / rel)))
    rest = sum(tree_size(p) if p.is_dir() else p.stat().st_size for p in control.iterdir()
               if p.name not in named and not p.name.startswith("events.db") and not p.is_symlink())
    rows.append(("everything else (queues, docs, picks, signals)", rest))
    total = sum(n for _, n in rows)
    out = ["| Control folder | Size |", "|---|---|"]
    out += [f"| {what} | {human(n)} |" for what, n in rows]
    out.append(f"| **total** `{control}` | **{human(total)}** |")
    big = sorted(logs, key=lambda p: -p.stat().st_size)[:5]
    if big:
        out += ["", "Largest run logs: " + ", ".join(f"`{p.name}` {human(p.stat().st_size)}" for p in big) + "."]
    return "\n".join(out)


def worktree_listing(cfg: Config, repo: str, live: dict[str, str], leftovers: list[dict],
                     kept: set[str]) -> str:
    """Each folder under this repo's worktree root, with what conductor knows of it:
    `live` maps a worktree path to its running or staged item, `leftovers` are the
    removals conductor still retries, `kept` red items' worktrees kept for inspection."""
    root = cfg.worktree(repo, "x").parent
    lines = [f"Worktrees of `{repo}`: `{root}`."]
    if not root.is_dir():
        return lines[0] + " The folder does not exist."
    stale = {str(Path(r["worktree"])) for r in leftovers if r.get("repo") == repo}
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        key = str(d)
        if key in live:
            what = f"live ({live[key]}): never touch it"
        elif key in stale:
            what = "a removal conductor could not finish (a file was held); it retries it"
        elif d.name in kept:
            what = "a red item's worktree, kept for inspection"
        else:
            what = "no conductor record (stray)"
        lines.append(f"- `{d.name}`: {what}")
    if len(lines) == 1:
        lines.append("- (empty)")
    return "\n".join(lines)
