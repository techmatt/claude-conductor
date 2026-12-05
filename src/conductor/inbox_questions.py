"""The inbox's questions: staging questions as open rulings while they bear on a decision,
and *Questions resolved* one line a question (159)."""

from __future__ import annotations

from . import questions
from .events import Event, EventLog
from .state import View
from .util import clock


def _count(n, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


STALE = "a premise (a file it calls missing) may be stale, check main"     # 142


def launch_defaults(log: EventLog, item_id: str) -> tuple[Event, list[str]] | None:
    """`item_id`'s last `start` and the staging questions it launched on the defaults of, when
    no amendment has answered them since (142); None otherwise."""
    if (st := log.last("start", item=item_id)) and (qs := st.detail.get("stage_defaults")):
        if not ((amend := log.last("amended", item=item_id)) and amend.id > st.id):
            return st, list(qs)
    return None


def read_since(log: EventLog, view: View, since_id: int) -> Event | None:
    """The first `read` mark since the current checkpoint (the session digest's counts) that
    reached event `since_id`: the planner has read what that event put in the inbox."""
    after = view.checkpoint.id if view.checkpoint else 0
    return next((e for e in log.query(since_id=max(after, since_id), kinds=["read"])
                 if int(e.detail.get("through") or 0) >= since_id), None)


def staged_questions(log: EventLog, view: View, inlined: set[str] = frozenset()) -> list[str]:
    """Staging questions as open rulings, each with its default (`questions.plan_questions`):
    an item staged and not launched yet, then one that launched on its defaults (its `start`
    carries `stage_defaults`), quoted while it runs until a read mark this session passes its
    start (then one line, 154), and one line once it has finished
    until its report is reviewed (120: helium 011's and aicomplete 234's shipped on defaults
    unseen; 145: aicomplete 305's six re-quoted beside its report). A finished one in
    `inlined` (a review bundle carrying its report) is left to its report's section. A
    staged one with an amendment on file since it staged shows as answered, unquoted (118)."""
    out = []
    for item_id, rec in view.staged.items():
        ev = log.last("staged", item=item_id) if rec.get("phase") == "staged" else None
        if ev and ev.detail.get("questions"):
            if (amend := log.last("amended", item=item_id)) and amend.id > ev.id:
                n = len(ev.detail["questions"])
                out.append(f"- `{item_id}`, staged {clock(ev.ts)}: its {n} question{'s' * (n != 1)} "
                           f"answered by amendment #{amend.id} ({clock(amend.ts)})")
                continue
            merges = len(log.query(since_id=ev.id, repo=item_id.split("/", 1)[0], kinds=["merge"]))
            moved = f"; {_count(merges, 'merge')} since it staged: {STALE}" if merges else ""
            out.append(f"- `{item_id}`, staged {clock(ev.ts)}, asks before it launches (answer: an amendment){moved}:")
            out += questions.default_lines(ev.detail["questions"])
    for item_id in dict.fromkeys([*view.running, *(f.item for f in view.unreviewed())]):
        if (st := log.last("start", item=item_id)) and (qs := st.detail.get("stage_defaults")):
            running = item_id in view.running
            state = "running" if running else "finished, report unreviewed"
            if (amend := log.last("amended", item=item_id)) and amend.id > st.id:    # 142: 292's six
                ids = [e.id for e in log.query(since_id=st.id, item=item_id, kinds=["amended"])]
                out.append(f"- `{item_id}` launched {clock(st.ts)} on its defaults, {state}: its "
                           f"{_count(len(qs), 'question')} answered by amendment "
                           f"{', '.join(f'#{i}' for i in ids)} ({clock(amend.ts)})")
                continue
            if not running:                     # 145: its report says what it took; review settles them
                if item_id not in inlined:
                    out.append(f"- `{item_id}` launched {clock(st.ts)} on its defaults, {state}: its "
                               f"{_count(len(qs), 'question')} settle when its report is reviewed "
                               f"(`review: {item_id}` quotes them; a ruling against one is a follow-up)")
                continue
            # 167: no STALE once launched (shown on 242, 243, 245 all day): its prompt named the
            # commits landed since staging and had it re-check each premise on that tree.
            landed = st.detail.get("landed") or 0
            moved = f"; launched {landed} commit(s) past its stage, re-checked at launch" if landed else ""
            if seen := read_since(log, view, st.id):    # 154: helium 154/155/158's re-quoted in 3-4 reads
                out.append(f"- `{item_id}` launched {clock(st.ts)} on its defaults, {state}: its "
                           f"{_count(len(qs), 'question')} quoted before read #{seen.id} (a ruling now: "
                           f"an amendment while it runs, else a follow-up){moved}")
                continue
            out.append(f"- `{item_id}` launched {clock(st.ts)} on its defaults, {state} "
                       f"(a ruling now: an amendment while it runs, else a follow-up){moved}:")
            out += questions.default_lines(qs)
    return out


GIST = 80      # 159: an answer's first characters on a one-line resolved question or answering message
RESOLVED_HOW = {"answer": "answered", "default": "default"}


def gist(text, n: int = GIST) -> str:
    """`text` on one line, cut to its first `n` characters with `…`."""
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= n else flat[:n].rstrip() + "…"


def resolved_lines(evs: list[Event]) -> list[str]:
    """*Questions resolved*, one line per question (159: helium session 18 re-read every
    body and answer on each of six reads): its time, id, item, outcome and the answer's
    first characters; a late answer it ignored is a tail. The full text is the question's
    file (`read(what="question", name=…)`)."""
    by_q: dict[str, list[Event]] = {}
    for e in evs:
        by_q.setdefault(e.detail.get("question") or f"#{e.id}", []).append(e)
    out = []
    for qid, es in by_q.items():
        main = next((e for e in reversed(es) if e.kind not in ("ask", "late")), None) or es[-1]
        d = main.detail
        how = {"ask": "asked, since closed", "late": "late answer ignored"}.get(
            main.kind, RESOLVED_HOW.get(main.kind) or str(d.get("outcome") or "closed"))
        if main.kind == "question_closed" and d.get("outcome") == "by_message":
            how = "answered by a message"
        text = d.get("text") or (d.get("reason") if main.kind == "question_closed" else "")
        line = f"- {clock(main.ts)} #{main.id} `{qid}` ({main.item}) {how}" + (f": {gist(text)}" if text else "")
        line += f" (by {d['by']})" if d.get("by") else ""
        if (late := [e for e in es if e.kind == "late"]) and main.kind != "late":
            line += f" · late answer #{late[-1].id} ignored: {gist(late[-1].detail.get('text'))}"
        out.append(line)
    if out:
        out.append('  Full text: `read(what="question", name=<id>)`.')
    return out
