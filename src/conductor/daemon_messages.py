"""The daemon's view of questions, progress lines, deliveries and amendments; tells, and
`pause:` / `resume:` of a repo."""

from __future__ import annotations

import time
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from . import daemon_signals, executor, images, items, nightshift, picks, questions, state, talk
from .util import (FrontMatterError, clock, duration, file_hash, now, parse_stamp, read_text, retry_io,
                   split_front_matter, stamp)

if TYPE_CHECKING:
    from .daemon import Run
    from .events import Event

OUTCOME_KINDS = {"answered": "answer", "default": "default"}     # anything else: question_closed
AMEND_DELIVERY = {
    "held": "kept with it, appended to the prompt at launch once it is approved",
    "queued": "appended to the prompt at launch",
    "staging": "added to the resume message; the stage is kept",
    "staged": "added to the resume message; the stage is kept",
    "running": "delivered after its next tool call",
}
REPLY_VIAS = ("hook", "progress", "stop")       # deliveries into a running session, which replies with `progress`
PAUSE_TEXT = ("From conductor: PAUSE. Matt has paused work in `{repo}`. Commit what you have now, stop every "
              "browser, test worker and server you started, then call `wait` (mcp__conductor__wait) again and "
              "again, doing nothing else, until a message from conductor says RESUME. Don't ask a question to "
              "wait and don't end the session: your time limit stops while you are paused.")
DESIGN_ANSWER = ("Answer to your design question {id}, which you carried on past with the default ({default}):\n{text}\n"
                 "Matt's call: an answer, not an amendment. Fit it in as your work allows; say in your report what it changed.")
RESUME_TEXT = ("From conductor: RESUME. Matt has resumed work in `{repo}` after {paused}. Your time limit "
               "moved later by as much: conductor now stops this session at {deadline}. Move any end time of "
               "your own (a bug hunt's) by {paused} too, restart what you stopped, and carry on where you left off.")
EXTEND_TEXT = ("From conductor: your time limit is now {hours:g}h (was {was_hours:g}h): conductor stops this "
               "session at {deadline}. Re-plan to it: repost your outline with the new times.")
EXTEND_FLOOR_MINUTES = 5


class MessagesMixin:
    def process_questions(self) -> None:
        """Log what the ask servers and the planner wrote in questions/. The server
        resolves questions; the daemon only observes, and moves deadlines for blocked time."""
        blocked = set()
        for q in questions.scan(self.cfg.control):
            rel = self.cfg.rel(q.path)
            if ("ask", q.id) not in self.q_seen:
                self._q_log("ask", q, [rel], text=q.summary(), block=q.block, default=q.default,
                            deadline=q.deadline, deadline_clock=clock(q.deadline) if q.deadline else None,
                            **({"design": True} if q.design else {}))
            if q.design and q.is_open and (text := questions.read_answer(q)) is not None:
                self._answer_design(q, text)
            if q.is_open:
                if q.block and not q.away_path.exists():     # away: working on a message, not waiting
                    blocked.add(q.item)
                continue
            outcome = q.result.get("outcome")
            kind = OUTCOME_KINDS.get(outcome, "question_closed")
            if (kind, q.id) not in self.q_seen:
                waited = (parse_stamp(q.result["at"]) - parse_stamp(q.asked)).total_seconds()
                waited = max(0.0, waited - float(q.result.get("away_seconds") or 0))
                extra = {}
                if q.block and (run := self.runs.get(q.item)):
                    extra["deadline"] = self._extend_deadline(run, waited)
                paths = [self.cfg.rel(q.answer_path)] if outcome == "answered" else [rel]
                if outcome == "answered" and (by := questions.answer_by(q)):
                    extra["by"] = by
                self._q_log(kind, q, paths, outcome=outcome, text=q.result.get("text"),
                            reason=q.result.get("reason"), waited_seconds=round(waited), **extra)
            if outcome != "answered" and ("late", q.id) not in self.q_seen and q.answer_path.exists():
                text = questions.read_answer(q)
                if text is not None:
                    by = questions.answer_by(q)
                    self._q_log("late", q, [self.cfg.rel(q.answer_path)], text=text, outcome=outcome,
                                **({"by": by} if by else {}),
                                note="answered after the question resolved; the executor never saw it")
        self.blocked = blocked

    def _answer_design(self, q: questions.Question, text: str) -> None:
        """No `ask` call waits on a design question, so the daemon resolves it. A running
        item gets the answer as a message; a finished one's stands in the log and inbox."""
        if not questions.resolve(q, "answered", text, "daemon"):
            return
        run = self.runs.get(q.item)
        if run and run.rec.get("phase", "exec") == "exec" and not run.exited():
            with self._attributed(questions.answer_by(q) or "planner"):
                self._message(run, DESIGN_ANSWER.format(id=q.id, default=q.default, text=text),
                              self.cfg.rel(q.answer_path), answers=q.id)

    def process_talk(self) -> None:
        """Log what the executors' progress tool and message hook wrote: one `progress`
        per new progress line, one `delivered` per delivered message. Deliveries go
        first: the first progress line after a message reached a running executor is
        tagged as its reply (`reply_to`)."""
        control = self.cfg.control
        for msg in talk.delivered(control):
            if msg.get("id") in self.delivered_seen:
                continue
            self.delivered_seen.add(msg.get("id"))
            extra = {"tell": msg.get("id")}
            if talk.is_amend(msg):
                extra = {"amend": msg.get("id")}
                kept = self._keep_amendment(msg)
                extra["kept"] = self.cfg.rel(kept) if kept else None
            self.log.append("delivered", item=msg.get("item"), via=msg.get("via"),
                            text=msg.get("text"), waited_seconds=talk.waited(msg),
                            after_seq=msg.get("after_seq"), **extra)
            if msg.get("via") in REPLY_VIAS and isinstance(msg.get("after_seq"), int):
                self.awaiting_reply.setdefault(msg["item"], []).append((msg["id"], msg["after_seq"]))
        for item_id in talk.progress_items(control):
            path = talk.progress_file(control, item_id)
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if self._progress_sizes.get(item_id) == size:
                continue
            self._progress_sizes[item_id] = size
            for line in talk.read_progress(control, item_id):
                if (item_id, line["seq"]) in self.progress_seen:
                    continue
                self.progress_seen.add((item_id, line["seq"]))
                extra = {}
                waiting = self.awaiting_reply.get(item_id, [])
                if replied := [mid for mid, after in waiting if line["seq"] > after]:
                    extra["reply_to"] = replied[0] if len(replied) == 1 else replied
                    self.awaiting_reply[item_id] = [w for w in waiting if w[0] not in replied]
                self.log.append("progress", item=item_id, paths=[self.cfg.rel(path)],
                                **{k: v for k, v in line.items() if k in ("seq", "at", "note", "eta", "done", "remaining", "outline", "grace")},
                                **extra)

    def _awaiting_reply(self) -> dict[str, list[tuple[int, int]]]:
        """Messages delivered to a running executor with no reply tagged yet, per item:
        (message id, progress lines by its delivery). Rebuilt from the log at start."""
        replied = {i for e in self.log.query(kinds=["progress"]) for i in talk.reply_ids(e.detail)}
        out: dict[str, list[tuple[int, int]]] = {}
        for e in self.log.query(kinds=["delivered"]):
            mid = e.detail.get("tell") or e.detail.get("amend")
            after = e.detail.get("after_seq")
            if e.detail.get("via") in REPLY_VIAS and isinstance(after, int) and mid not in replied and e.item:
                out.setdefault(e.item, []).append((mid, after))
        return out

    def _message(self, run: Run, text: str, rel: str, **extra) -> Event:
        """A tell into `run`'s mailbox, delivered after its next tool call. Never a
        question's answer: while the item waits on one, its `ask` call hands back early for
        the message and the question stays open (`waiting_on`); only an answer file answers."""
        by = self._by or "unknown"
        q = next((q for q in questions.scan(self.cfg.control)
                  if q.item == run.item_id and q.is_open and not q.design and not q.answer_path.exists()), None)
        ev = self.log.append("tell", item=run.item_id, paths=[rel], text=text, by=by,
                             **({"waiting_on": q.id} if q else {}), **extra)
        talk.post(self.cfg.control, run.item_id, ev.id, text, self._by)
        return ev

    # ---------------------------------------------------------------- pause
    def _pausable(self, repo: str) -> list[Run]:
        """The repo's items still executing or setting up; a watch only reads, for minutes."""
        return [r for r in self.runs.values() if r.rec["repo"] == repo and not r.exited()
                and r.rec.get("phase", "exec") in ("exec", "setup") and not nightshift.is_watch(r.rec)]

    def _pause(self, repo: str, rel: str) -> None:
        """`pause: <repo>`: nothing new launches or stages there (`state.decide`), and each item
        running there is told to commit, stop what it started and `wait`; its clock (max_hours,
        the stall checks) stops until `resume:`."""
        if ev := state.scan(self.cfg, self.log).paused.get(repo):
            self._noop(f"{repo} is already paused (since {clock(ev.ts)}); nothing changed")
            return
        runs = self._pausable(repo)
        self.log.append("pause", repo=repo, paths=[rel], items=[r.item_id for r in runs], by=self._by or "unknown")
        for run in runs:
            run.rec["paused_at"] = stamp()
            self._save(run)
            self._message(run, PAUSE_TEXT.format(repo=repo), rel, pause=True)

    def _resume(self, repo: str, rel: str) -> None:
        """`resume: <repo>`: the queue is released, and each paused item's deadline moves
        later by its pause before it is told to carry on."""
        if repo not in state.scan(self.cfg, self.log).paused:
            self._noop(f"{repo} is not paused; nothing changed")
            return
        runs = [r for r in self._pausable(repo) if r.rec.get("paused_at")]
        held = {r.item_id: (now() - parse_stamp(r.rec["paused_at"])).total_seconds() for r in runs}
        self.log.append("resume", repo=repo, paths=[rel], items=sorted(held),
                        paused_seconds={i: round(s) for i, s in held.items()}, by=self._by or "unknown")
        for run in runs:
            deadline = self._extend_deadline(run, held[run.item_id], key="paused_seconds")
            run.rec.pop("paused_at", None)
            self._save(run)
            self._message(run, RESUME_TEXT.format(repo=repo, paused=duration(held[run.item_id]),
                                                  deadline=clock(deadline)), rel, resume=True)

    def _extend(self, ref: str, hours: float, rel: str) -> None:
        """`extend: <item> <hours>`: `hours` replace the running item's `max_hours`, its kill time moving by the
        difference (time blocked or paused stays credited), and the executor is told."""
        run = self._running_target(ref, "extend")
        rec = run.rec
        if rec.get("backstop") or not rec.get("max_hours"):
            raise ValueError(f"extend: {run.item_id} has no time limit (no `max_hours`): only the backstop "
                             "ends a hung run, and extend doesn't move it")
        was_hours, was = float(rec["max_hours"]), rec["deadline"]
        if hours == was_hours:
            self._noop(f"{run.item_id}'s limit is already {hours:g}h (killed at {clock(was)}); nothing changed")
            return
        deadline = parse_stamp(was) + timedelta(hours=hours - was_hours)
        if deadline <= now() + timedelta(minutes=EXTEND_FLOOR_MINUTES):
            raise ValueError(f"extend: {hours:g}h would kill {run.item_id} at {clock(deadline)}, under "
                             f"{EXTEND_FLOOR_MINUTES} minutes from now; give more hours")
        rec["max_hours"], rec["deadline"] = hours, stamp(deadline)
        self._save(run)
        self.log.append("extend", item=run.item_id, paths=[rel], max_hours=hours, was_hours=was_hours,
                        deadline=rec["deadline"], was=was, by=self._by or "unknown")
        self._message(run, EXTEND_TEXT.format(hours=hours, was_hours=was_hours, deadline=clock(deadline)),
                      rel, extend=True)

    def _keep_amendment(self, msg: dict) -> Path | None:
        repo, _, name = str(msg.get("item", "")).partition("/")
        if repo not in self.cfg.repos:
            return None
        path = executor.RunPaths.for_name(self.cfg, repo, name).amend
        talk.keep_amendment(path, msg)
        return path

    # ---------------------------------------------------------------- amendments
    def process_amends(self, view: state.View) -> set[str]:
        """Take every settled `queue/<repo>/NNN_name.amend[.<any>].md`, in name order, and deliver
        it by the item's state: a held, queued or staged item gets it at launch (in its prompt,
        or in the resume message, the stage kept); a running one after its next tool call.
        A refused one (a finished or merging item's, bad front-matter) is deleted too, its text
        kept in the `amend_refused` event, so nothing in `queue/` looks waiting. Returns the items with
        an amend file still being written: they wait a tick before they launch."""
        fresh: set[str] = set()
        queued = {it.id for q in view.queued.values() for it in q}
        for repo in self.cfg.repos:
            qdir = self.cfg.path("queue", repo)
            found = sorted(((a, p) for p in qdir.glob("*.md") if (a := items.amend_of(p))) if qdir.is_dir() else [],
                           key=lambda t: (t[0][0], items.amend_key(t[0][1]), t[1].name))
            for (name, _), p in found:
                item_id, rel = f"{repo}/{name}", self.cfg.rel(p)
                try:
                    if time.time() - p.stat().st_mtime < daemon_signals.SIGNAL_SETTLE_SECONDS:
                        fresh.add(item_id)
                        continue
                except OSError:
                    continue
                digest = file_hash(p)
                where = self._amend_state(item_id, view, queued)
                if where is None:
                    if self.amend_waiting.get(rel) != digest:
                        self.amend_waiting[rel] = digest
                        self.log.append("warning", item=item_id, paths=[rel],
                                        note=f"{rel}: no item {item_id} is held, queued, staged or running; "
                                             "left in place until it appears")
                    continue
                self.amend_waiting.pop(rel, None)
                reason = None
                try:
                    meta, text = split_front_matter(read_text(p))
                except (FrontMatterError, UnicodeDecodeError) as exc:
                    meta, reason = {}, f"unreadable: {exc}"
                    text = p.read_bytes().decode("utf-8", "replace")
                by = str((meta or {}).get("by") or "unknown")
                text = text.strip()
                if where in ("finished", "merging"):
                    reason = (f"{item_id} has finished; a correction to finished work is a new item"
                              if where == "finished" else
                              f"{item_id} has finished executing and is merging; a correction to finished work "
                              "is a new item")
                elif reason is None and not text:
                    reason = "the amendment is empty"
                # It closes only the staging questions its `answers` names, none without
                _, still, done = questions.stage_status(self.log, item_id)
                n_staged = len(still) + len(done)
                answers: list[int] | str = []
                if reason is None and (meta or {}).get("answers") not in (None, "", []):
                    try:
                        answers = questions.parse_answers(meta["answers"], n_staged)
                    except ValueError as exc:
                        reason = f"{exc}; nothing was delivered"
                names: list[str] = []
                if reason is None and (meta or {}).get("images") is not None:
                    errs: list[str] = []
                    names = items.image_names(meta["images"], errs)
                    if errs or (gone := images.missing(self.cfg.control, names)):
                        reason = (errs[0] if errs else f"images not in the control folder's images/: "
                                  f"{', '.join(gone)}; save them there first") + "; nothing was delivered"
                pickers: list[str] = []
                if reason is None and (meta or {}).get("needs_pick") is not None:
                    errs = []
                    pickers = items.pick_names(meta["needs_pick"], errs)
                    if why := errs[0] if errs else picks.unsaved(self.cfg, view, pickers):
                        reason = why + "; nothing was delivered"
                if reason:
                    retry_io(p.unlink)
                    self.log.append("amend_refused", item=item_id, paths=[rel], path=rel, hash=digest,
                                    state=where, reason=reason, by=by, text=text)
                    continue
                if names:           # a running item's copies now; a later launch places them (`_start_exec`)
                    run = self.runs.get(item_id) if where == "running" else None
                    rels = (self._place_images(item_id, run.rec, Path(run.rec.get("worktree") or self.cfg.repos[repo]),
                                               names) if run else
                            [f"{self.cfg.opts(repo).images}/{n}" for n in names])
                    readonly = run is not None and items.parse(run.md_path, repo).readonly
                    text += "\n\n" + executor.amend_images_text(rels, readonly)
                if pickers:         # as a launch appends them (`picks.section`)
                    text += "\n" + picks.section(self.cfg, pickers, self.log).rstrip()
                left = [(i, q) for i, q in still if answers != "all" and i not in answers]
                staging = ({"stage_questions": n_staged, "open_questions": questions.open_summary(left),
                            "open_numbers": [i for i, _ in left]} if n_staged else {})
                ev = self.log.append("amended", item=item_id, paths=[rel], text=text, by=by, state=where,
                                     delivery=AMEND_DELIVERY[where], answers=answers, **staging,
                                     **({"needs_pick": pickers} if pickers else {}))
                talk.post(self.cfg.control, item_id, ev.id, text, by, kind="amend", state=where,
                          **({"images": names} if names else {}))
                retry_io(p.unlink)
        return fresh

    def _kept_amends(self, item_id: str) -> dict:
        """`{"amendments": [ids]}` for amendments still waiting for `item_id`, else {}."""
        ids = [m.get("id") for m in talk.waiting_amends(self.cfg.control, item_id)]
        return {"amendments": ids} if ids else {}

    def _amend_state(self, item_id: str, view: state.View, queued: set[str]) -> str | None:
        """held | queued | staging | staged | running | merging | finished, or None (not seen)."""
        rec = run.rec if (run := self.runs.get(item_id)) else view.running.get(item_id)
        if rec is not None and rec.get("phase") == "setup":
            # Not started yet: taken into its prompt (or resume message) when setup is done.
            return "staged" if rec.get("staged") else "queued"
        if run:
            return "running" if run.rec.get("phase", "exec") == "exec" and not run.exited() else "merging"
        if item_id in view.running:
            return "running" if view.running[item_id].get("phase", "exec") == "exec" else "merging"
        if item_id in view.finishes or item_id in view.done:
            return "finished"
        if item_id in view.staged and item_id in queued:
            return view.staged[item_id].get("phase", "staged")
        if item_id in queued:
            return "queued"
        return "held" if item_id in items.proposed(self.cfg) else None

    def _q_log(self, kind: str, q: questions.Question, paths: list[str], **detail) -> None:
        self.q_seen.add((kind, q.id))
        if q.overrides:
            detail["overrides_prompt"] = q.overrides
        self.log.append(kind, item=q.item, paths=paths, question=q.id, **detail)

    def _extend_deadline(self, run: Run, seconds: float, key: str = "blocked_seconds") -> str:
        """Time blocked on a question, or paused, does not count toward max_hours."""
        rec = run.rec
        rec["deadline"] = stamp(parse_stamp(rec["deadline"]) + timedelta(seconds=seconds))
        rec[key] = rec.get(key, 0) + round(seconds)
        self._save(run)
        return rec["deadline"]

    def _close_questions(self, item_id: str) -> None:
        for q in questions.scan(self.cfg.control):
            if q.item == item_id and q.is_open and not q.design:     # a design question stays Matt's
                questions.resolve(q, "closed", None, "daemon", reason="the item finished before an answer")
        self.process_questions()
