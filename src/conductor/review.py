"""`review.md`: the bundle a `review:` signal writes, so a planner reviews in one read.
The unreviewed-reports summary, then each report (with a red item's reasons and the paths
of its amendments, audit notes and setup log), then, for `review: all`, conductor's own
reports past the planner's marker (`planner-notes.md`). `review: all` gives each report whole
when short, while the bundle has room (`ALL_WHOLE`), else its brief (`planner_read.brief`:
header, opening, the sections that ask Matt, block, missed or change the design doc, the
rest by name), a red one whole; past one part (`planner_read.REVIEW_CAP`) the newest briefs
lose their opening first. `review: next` is the oldest report due, whole up to `NEXT` (its
`WHOLE` line says so) unless that takes the bundle past one part, else its brief; the
project's only report due is whole up to `ALONE`, by either;
`review: <item>` gives it whole. Each carries what runs and is queued and the open questions.
It marks nothing reviewed: that stays `reviewed:`."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import inbox, picks, planner_read, questions, session, spend
from .config import Config
from .events import Event, EventLog
from .executor import RunPaths
from .resume import label as resume_label
from .state import View
from .util import clock, now, read_text

SHORT = 5000            # bytes of report `review: all` gives whole; a longer one comes as its brief
NEXT = 6000             # the same for `review: next`
ALONE = 8000            # the same for either when it is the project's only report due
ALL_WHOLE = 16000       # bytes of whole reports in one `review: all`, oldest first; past it, briefs
WHOLE = "- the report is whole below (bar diff-review lists): don't read it again"      # `review: next`


class Room:
    """What is left of a bundle's bytes for whole reports, and its briefs with and without
    their opening, in order."""

    def __init__(self, left: int):
        self.left = left
        self.briefs: list[tuple[str, str]] = []

    def take(self, size: int, most: int) -> bool:
        if size > min(most, self.left):
            return False
        self.left -= size
        return True

    def fit(self, text: str, cap: int) -> str:
        """`text` with its briefs' openings left out, newest first, until it is within `cap`."""
        for full, short in reversed(self.briefs):
            if len(text.encode("utf-8")) <= cap:
                break
            text = text.replace(full, short, 1)
        return text


@dataclass
class Bundle:
    text: str
    items: list[str] = field(default_factory=list)          # the project items inlined
    conductor: list[str] = field(default_factory=list)      # conductor's own reports inlined


def _demote(text: str, level: str) -> str:
    """A report's headings under the bundle's own: its `# ` title bold, `## ` as `level`."""
    extra = "#" * (level.count("#") - 2)
    return "\n".join(f"**{ln[2:].strip()}**" if ln.startswith("# ") else extra + ln if ln.startswith("##") else ln
                     for ln in text.splitlines())


def _inline(path: Path, room: Room, call: str = "", level: str = "### ", most: int = SHORT,
            mark: str = "") -> list[str]:
    """The report at `path`: whole (under the line `mark`), or with `call` (the read that names
    it) its brief unless it is short (`most` bytes) and `room` has space for it."""
    try:
        text = read_text(path).strip()
        if call and room.take(len((short := planner_read.compact(text).strip()).encode("utf-8")), most):
            text = short
        elif call and planner_read.sections(text):
            full, bare = (_demote(planner_read.brief(text, call, opening).strip(), level) for opening in (True, False))
            if len(bare) < len(full):
                room.briefs.append((full, bare))
            return ["", full]
        return [*([mark] if mark else []), "", _demote(text, level)]
    except FileNotFoundError:
        return [f"- the report file is missing: `{path}`"]
    except (OSError, UnicodeDecodeError) as exc:
        return [f"- the report file could not be read: {exc!r}"]


def _item_section(cfg: Config, view: View, ev: Event, room: Room, log: EventLog | None = None,
                  brief: bool = False, most: int = SHORT, mark: str = "") -> list[str]:
    repo, name = ev.item.split("/", 1)
    paths = RunPaths.for_name(cfg, repo, name)
    reviewed = f" · reviewed #{r.id}" if (r := view.reviews.get(ev.item)) and view.reviewed(ev.item) else ""
    if chg := view.changed_since_review(ev.item):
        reviewed = f" · **{inbox.changed_text(chg)}**"
    out = ["", f"## {ev.item} — **{ev.detail.get('status')}**, finished {clock(ev.ts)} (#{ev.id}){reviewed}",
           f"- report: `{cfg.rel(paths.report)}`"]
    if log and (cost := spend.cost_line(log, ev.item)):
        out.append(f"- {cost}")
    if ev.detail.get("status") == "red" and ev.detail.get("reasons"):      # often not in the report
        out.append(f"- red: {'; '.join(ev.detail['reasons'])}")
    if orig := ev.detail.get("resume_of"):
        o_repo, _, o_name = orig.partition("/")
        out.append(f"- {resume_label(ev.detail)}: its report `{cfg.rel(RunPaths.for_name(cfg, o_repo, o_name).report)}`")
    for label, p in (("amendments", paths.amend), ("audit notes", paths.audit), ("setup log", paths.setup)):
        if p.is_file():
            out.append(f"- {label}: `{cfg.rel(p)}`")
    if log and (launched := inbox.launch_defaults(log, ev.item)) and not view.reviewed(ev.item):
        st, qs = launched                   # here, beside the report, not as open rulings
        out.append(f"- launched {clock(st.ts)} on the defaults of {len(qs)} staging question{'s' * (len(qs) != 1)} "
                   "(reviewing this report settles them; a ruling against one is a follow-up):")
        out += questions.default_lines(qs)
    brief = brief and (ev.detail.get("status") != "red" or not most)        # a red comes whole
    return out + _inline(paths.report, room, f'`read(what="report", name="{ev.item}")`' if brief else "",
                         most=most, mark=mark)


def render(cfg: Config, view: View, rel: str, item_id: str | None = None, root: Path | None = None,
           log: EventLog | None = None, due_next: bool = False) -> Bundle:
    """The bundle for `review: all` (`item_id` None), `review: <item>` (one finished item) or
    `review: next` (`due_next`: the oldest unreviewed one, if any).
    With `log`, staging questions still open as rulings follow the warnings; a finished
    item's launch defaults go in its own section instead."""
    root = root or session.CONDUCTOR_ROOT
    due = view.unreviewed()
    finishes = [view.finishes[item_id]] if item_id else due[:1] if due_next else due
    what = item_id or ("next" if due_next else "all")
    everything = not (item_id or due_next)
    rulings = inbox.staged_questions(log, view, {ev.item for ev in finishes}) if log else []
    out = [f"# Review — {cfg.project}", "",
           f"Written for `{rel}` at {clock(now())}: `review: {what}`. Nothing is marked reviewed: "
           "`reviewed:` comes only from processing a report, as process X / process all does."
           + (" Each short report below is whole while they fit, any other its brief (header, opening, what "
              "asks Matt, blocks, missed or changes the design doc; a red whole): read the rest by name." if everything else "")
           + (f" {len(due)} due, this the oldest." if due_next and due else ""),
           f"Now: {inbox.model_line()}.",
           *(planner_read.repo_lines(cfg, log, view) if log else []),
           *(["", "## Questions", *inbox.open_question_lines(asked, view)] if (
               asked := [q for q in questions.scan(cfg.control) if q.is_open]) else []),
           *(["", "## Warnings", *warned] if (warned := inbox.warning_lines(view, finishes)) else []),
           *(["", "## Staging questions: open rulings", *rulings] if rulings else []),
           "", "## Report" if item_id else "## Next report due" if due_next else "## Unreviewed reports",
           *(inbox.unreviewed_lines(view, finishes, picks.saved_at(cfg, view), cfg) or ["- none"])]
    bundle = Bundle("", items=[ev.item for ev in finishes])
    room = Room(ALL_WHOLE)
    for ev in finishes:
        def section(most: int) -> list[str]:
            return _item_section(cfg, view, ev, room, log, not item_id, most, WHOLE if due_next else "")
        got = section(ALONE if len(due) == 1 else NEXT if due_next else SHORT)
        if due_next and len("\n".join([*out, *got, ""]).encode("utf-8")) > planner_read.REVIEW_CAP:
            got = section(0)                # `next` fits its receipt: the brief, a red's too
        out += got
    if everything:
        out += ["", "## Conductor reports"]
        if (past := session.reports_past_marker(root)) is None:
            out.append(session.missing_handoff(root))
        else:
            marker, found = past
            out.append(session.reports_head(root, marker, found))
            for name, p in found:
                bundle.conductor.append(name)
                call = f'`read(what="conductor-report", name="{name}")`'
                out += ["", f"### {name}", f"- report: `{p}`", *_inline(p, room, call, "#### ")]
    bundle.text = room.fit("\n".join(out) + "\n", planner_read.REVIEW_CAP)
    return bundle
