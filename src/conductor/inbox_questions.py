"""The inbox's questions: staging questions as open rulings while they bear on a decision,
and *Questions resolved* one line a question."""

from __future__ import annotations

from . import questions
from .events import Event, EventLog
from .state import View
from .util import clock


def _count(n, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


STALE = "a premise (a file it calls missing) may be stale, check main"


def overrides_note(detail: dict) -> str:
    """`; **default overrides prompt: <line>**` for a question flagged so."""
    return f"; **default overrides prompt: {o}**" if (o := detail.get("overrides_prompt")) else ""


def open_question_lines(open_qs: list, view: View) -> list[str]:
    """*Questions*: each open question with its default and its text; one whose item finished
    sorts below the live ones and says so."""
    out = []
    done = questions.item_done(open_qs, view.finishes)
    for q in sorted(open_qs, key=lambda q: q.id in done):
        how = (f"**design, held for Matt**; default applied: {q.default}" if q.design else
               "**blocking**" if q.block else f"default at {clock(q.deadline)}: {q.default}")
        how = f"{questions.ITEM_DONE_NOTE}; {how.replace('**', '')}" if q.id in done else how
        how += overrides_note({"overrides_prompt": q.overrides})
        out.append(f"- {clock(q.asked)} `{q.id}` from {q.item} — {how}")
        out += [f"  > {ln}" if ln else "  >" for ln in q.body.rstrip().splitlines()]
        out.append(f"  {'Matt' if q.design else 'Answer'}: write `questions/{q.id}.answer.md`.")
    return out


def launch_defaults(log: EventLog, item_id: str) -> tuple[Event, list] | None:
    """`item_id`'s last `start` and the staging questions it launched on the defaults of that
    no amendment has answered since (only those an amendment's `answers` names), as
    `(n, question)`; None when there are none."""
    if (st := log.last("start", item=item_id)) and questions.asked(st.detail, "stage_defaults"):
        if still := _open_at_launch(log, item_id, st)[0]:
            return st, still
    return None


def _open_at_launch(log: EventLog, item_id: str, st: Event) -> tuple[list, list[int]]:
    """The launched-on-defaults questions of start `st` still open, numbered as staged, and the
    ids of the amendments since the launch that answered any."""
    _, still, answered = questions.stage_status(log, item_id, before=st.id)
    if not still and not answered:                  # no staged event left to number them by
        return list(enumerate(questions.asked(st.detail, "stage_defaults"), 1)), []
    launched = set(questions.asked(st.detail, "stage_defaults"))
    return [(i, q) for i, q in still if q in launched], _amends([a for a in answered.values() if a.id > st.id])


def _amends(evs) -> list[Event]:
    """Amendments, once each, in order."""
    return sorted({e.id: e for e in evs}.values(), key=lambda e: e.id)


def _amend_ids(evs) -> str:
    """`#a, #b (time of the last)`."""
    return ", ".join(f"#{e.id}" for e in evs) + (f" ({clock(evs[-1].ts)})" if evs else "")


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
    start (then one line), and one line once it has finished
    until its report is reviewed, so none ships on defaults unseen. A finished one in
    `inlined` (a review bundle carrying its report) is left to its report's section. A
    staged one whose questions amendments since have all answered shows as answered, unquoted;
    one partly answered quotes only the open ones (an amendment closes only the
    questions its `answers` names). Each is numbered as `answers` names it."""
    out = []
    for item_id, rec in view.staged.items():
        ev = log.last("staged", item=item_id) if rec.get("phase") == "staged" else None
        if ev and (n := len(questions.asked(ev.detail))):
            _, still, answered = questions.stage_status(log, item_id)
            ids = _amends(answered.values())
            if not still:
                out.append(f"- `{item_id}`, staged {clock(ev.ts)}: its {_count(n, 'question')} "
                           f"answered by amendment {_amend_ids(ids)}")
                continue
            merges = len(log.query(since_id=ev.id, repo=item_id.split("/", 1)[0], kinds=["merge"]))
            moved = f"; {_count(merges, 'merge')} since it staged: {STALE}" if merges else ""
            part = f"; {len(answered)} of {n} answered by amendment {_amend_ids(ids)}, the rest open" if answered else ""
            out.append(f"- `{item_id}`, staged {clock(ev.ts)}, asks before it launches (answer: an amendment "
                       f"naming them in `answers`){part}{moved}:")
            out += questions.default_lines(still)
    for item_id in dict.fromkeys([*view.running, *(f.item for f in view.unreviewed())]):
        if (st := log.last("start", item=item_id)) and questions.asked(st.detail, "stage_defaults"):
            running = item_id in view.running
            state = "running" if running else "finished, report unreviewed"
            qs, ids = _open_at_launch(log, item_id, st)
            n = len(questions.asked(st.detail, "stage_defaults"))
            if not qs:
                out.append(f"- `{item_id}` launched {clock(st.ts)} on its defaults, {state}: its "
                           f"{_count(n, 'question')} answered by amendment "
                           f"{_amend_ids(ids)}")
                continue
            if ids:
                state += f"; {n - len(qs)} of {n} answered by amendment {_amend_ids(ids)}"
            if not running:                     # its report says what it took; review settles them
                if item_id not in inlined:
                    out.append(f"- `{item_id}` launched {clock(st.ts)} on its defaults, {state}: its "
                               f"{_count(len(qs), 'question')} settle when its report is reviewed "
                               f"(`review: {item_id}` quotes them; a ruling against one is a follow-up)")
                continue
            # No STALE once launched: its prompt named the
            # commits landed since staging and had it re-check each premise on that tree.
            landed = st.detail.get("landed") or 0
            moved = f"; launched {landed} commit(s) past its stage, re-checked at launch" if landed else ""
            if seen := read_since(log, view, st.id):    # quoted once, not on every read
                out.append(f"- `{item_id}` launched {clock(st.ts)} on its defaults, {state}: its "
                           f"{_count(len(qs), 'question')} quoted before read #{seen.id} (a ruling now: "
                           f"an amendment while it runs, else a follow-up){moved}")
                continue
            out.append(f"- `{item_id}` launched {clock(st.ts)} on its defaults, {state} "
                       f"(a ruling now: an amendment naming them in `answers` while it runs, else a follow-up){moved}:")
            out += questions.default_lines(qs)
    return out


GIST = 80      # an answer's first characters on a one-line resolved question or answering message
RESOLVED_HOW = {"answer": "answered", "default": "default"}


def gist(text, n: int = GIST) -> str:
    """`text` on one line, cut to its first `n` characters with `…`."""
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= n else flat[:n].rstrip() + "…"


def resolved_lines(evs: list[Event]) -> list[str]:
    """*Questions resolved*, one line per question: its time, id, item, outcome and the answer's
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
