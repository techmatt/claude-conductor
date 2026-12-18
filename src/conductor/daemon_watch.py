"""The night shift in the daemon (docs/night-shift.md): the stall check every
`watch_check_minutes`, the watch item it launches, and the stuck escalation.

The **check** costs no tokens: it flags (one `watch_flag` event per flag, de-duplicated by
its key) a running item silent or past its ETA, a question left open (and a blocking one
left unanswered `watch_blocked_minutes`), memory pressure and a failed run target. A stall
flag launches a **watch item**: a short readonly run of the `watch` template, unless a planner
session is active (`watch_every_minutes`, 0 by default since 185, adds a routine one while
items run). When it finishes, its report's `## Actions` lines (tell, stuck, answer, notify:
nothing else) are carried out, attributed `by: watch`. A paused repo's items (`pause:`) are
neither checked nor watched.

**Stuck** (185): an item a watch called stuck (its `stuck:` tell) that posts no progress line
in the `watch_stuck_minutes` after it is killed red, branch kept, and the emergency response
takes it (`finish`). Never on a flag alone.
"""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import nightshift, procs, questions, state
from .util import clock, duration, now, parse_stamp, read_text, write_text

WATCH_BODY = "{reason}\n"           # the watch item's body: why conductor launched it
STALL_FLAGS = ("quiet", "eta", "blocked")      # the flags that launch a watch; the rest are logged only
ACTIONS = ("tell", "stuck", "answer", "notify")
ANSWER_RE = re.compile(r"^(\S+)\s+(.+?)\s*\(source:\s*([^)]+)\)\s*$")    # `<question> <answer> (source: <where>)`
FOOTER_RE = re.compile(r"^`?report written to\b", re.IGNORECASE)     # every report's last line, often under `## Actions`
MAX_ACTIONS = 6
WATCH_TELLS = 2         # watch tells one item may get; a further one becomes a notify (122)
QUESTION_FLAG_MINUTES = 10              # an open question is flagged this long after it was asked (a check's period before 165)
QUIET_GRACE = timedelta(minutes=5)      # past a promised time, how long a silent item still has
STUCK_EVERY = 30                        # seconds between looks for a stuck item past its time
WATCH_FRONT = ("---\nrepo: {repo}\nreadonly: true\ntemplate: watch\nmax_hours: {hours:g}\n"
               "after_red: continue\nstage: false\n---\n")


class WatchMixin:
    def _init_watch(self) -> None:
        self._watch_at: float | None = None         # monotonic time of the last check
        self._watch_seen = self.log.max_id()        # a `run_failed` newer than this is a flag
        self.watch_keys = {e.detail.get("key") for e in self.log.query(kinds=["watch_flag"])}
        self._night_error: str | None = None        # the last failure logged, so a stuck one logs once
        self._unwatched: set[str] = set()           # stall flags no watch was launched for: retried
        self._stuck_at: float | None = None         # monotonic time of the last stuck look

    def night_shift(self) -> None:
        try:
            self._night_shift()
        except OSError:
            raise                           # the tick's own recovery (`run_forever`)
        except Exception as exc:            # noqa: BLE001 - the night shift never stops the daemon
            if repr(exc) != self._night_error:
                self._night_error = repr(exc)
                self.log.append("warning", note=f"the night shift failed: {exc!r}; the rest of the tick goes on")

    def _night_shift(self) -> None:
        every = self.cfg.watch_check_minutes
        if every and (self._watch_at is None or time.monotonic() - self._watch_at >= every * 60):
            self._watch_at = time.monotonic()
            self.watch_check(state.scan(self.cfg, self.log))
        if self._stuck_at is None or time.monotonic() - self._stuck_at >= STUCK_EVERY:
            self._stuck_at = time.monotonic()
            self.check_stuck()

    # ---------------------------------------------------------------- the check
    def watch_check(self, view: state.View) -> None:
        at = now()
        flags: list[tuple[str, str, str | None, str]] = []      # (key, flag, item, text)
        quiet = self.cfg.watch_quiet_minutes * 60
        for item_id, run in sorted(self.runs.items()):
            rec = run.rec
            if (rec.get("phase", "exec") != "exec" or run.exited() or nightshift.is_watch(rec) or item_id in self.blocked
                    or rec.get("paused_at") or rec["repo"] in view.paused):
                continue
            p = self.log.last("progress", item=item_id)
            since = max(parse_stamp(p.ts if p else rec["started"]), parse_stamp(rec.get("api_resumed") or rec["started"]))
            # Silent but a process of its own is still writing: a healthy long run (aicomplete 009).
            if (quiet and (at - since).total_seconds() >= quiet and not self.still_writing(item_id)
                    and not self._promised(item_id, at)):
                flags.append((f"quiet:{item_id}:{p.id if p else 0}", "quiet", item_id,
                              f"{item_id}: no progress line for {duration((at - since).total_seconds())} "
                              f"(last {clock(since)}{'' if p else ', its start'})"))
            eta, posted = self._eta(item_id)
            if eta is not None and (due := nightshift.parse_eta(eta, parse_stamp(posted.ts))) and at > due:
                flags.append((f"eta:{item_id}:{posted.id}", "eta", item_id,
                              f"{item_id}: past its ETA {eta} (posted {clock(posted.ts)})"))
        for q in questions.scan(self.cfg.control):
            if not q.is_open or q.design or q.item.split("/", 1)[0] in view.paused:
                continue
            waited = (at - parse_stamp(q.asked)).total_seconds()
            if waited >= max(self.cfg.watch_check_minutes, min(QUESTION_FLAG_MINUTES, self.cfg.watch_quiet_minutes)) * 60:
                flags.append((f"question:{q.id}", "question", q.item,
                              f"question `{q.id}` from {q.item} open since {clock(q.asked)}"
                              + (" (blocking)" if q.block else "")))
            # A blocked item does nothing until answered: a watch looks for an answer already given.
            if q.block and self.cfg.watch_blocked_minutes and waited >= self.cfg.watch_blocked_minutes * 60:
                flags.append((f"blocked:{q.id}", "blocked", q.item,
                              f"{q.item} blocked on question `{q.id}` since {clock(q.asked)}, unanswered"))
        if self.mem_level != "ok" and (mev := self.log.last("memory_critical") or self.log.last("memory")):
            flags.append((f"memory:{mev.id}", "memory", None, f"memory {self.mem_level} since {clock(mev.ts)}"))
        for ev in self.log.query(since_id=self._watch_seen, kinds=["run_failed"]):
            if ev.detail.get("tool"):
                continue                # a click's failure, seen where it was clicked: no watch
            flags.append((f"run_failed:{ev.id}", "run_failed", None,
                          f"run target `{ev.detail.get('target')}` failed: {ev.detail.get('error')}"))
        self._watch_seen = self.log.max_id()
        new = [f for f in flags if f[0] not in self.watch_keys]
        # A stall a refused launch skipped (planner active, memory, a watch live) is tried again.
        stalls = [f for f in flags if f[1] in STALL_FLAGS and (f[0] not in self.watch_keys or f[0] in self._unwatched)]
        why_not = None
        if stalls:
            keys = {f[0] for f in stalls}
            why_not = self._launch_watch("; ".join(f[3] for f in stalls), sorted(keys), item=stalls[0][2])
            self._unwatched = (self._unwatched | keys) if why_not else (self._unwatched - keys)
        elif self._watch_due(at):
            self._launch_watch(f"the routine look while items run ({clock(at)})", [])
        for key, flag, item_id, text in new:
            self.watch_keys.add(key)
            extra = {"watch": f"skipped: {why_not}"} if why_not and flag in STALL_FLAGS else {}
            self.log.append("watch_flag", item=item_id, key=key, flag=flag, text=text, **extra)

    def _promised(self, item_id: str, at: datetime) -> bool:
        """The item said when it would next be heard from, and that is still ahead: its outline's
        next row or its latest `eta`, with `QUIET_GRACE`. The routine watch still looks in."""
        e, o = self.log.last("progress", item=item_id, has="eta"), self.log.last("progress", item=item_id, has="outline")
        rows = [r for r in (o.detail.get("outline") or []) if isinstance(r, dict)] if o else []
        row = next((r for r in rows if not r.get("done")), None)
        times = [(row.get("eta"), o)] if row else []
        times += [(e.detail.get("eta"), e)] if e else []
        return any((due := nightshift.parse_eta(text, parse_stamp(ev.ts))) and at <= due + QUIET_GRACE
                   for text, ev in times)

    def _eta(self, item_id: str):
        """The item's newest ETA and the progress event that posted it: an `eta`, or its
        outline's last row; (None, None) if it never gave one."""
        e, o = self.log.last("progress", item=item_id, has="eta"), self.log.last("progress", item=item_id, has="outline")
        rows = (o.detail.get("outline") or []) if o else []
        last_row = rows[-1].get("eta") if rows and isinstance(rows[-1], dict) else None
        if o and last_row and (e is None or o.id > e.id):
            return last_row, o
        return (e.detail.get("eta"), e) if e else (None, None)

    def _watch_due(self, at) -> bool:
        """`watch_every_minutes` (0, off, by default: 185) of running work since the later of the last
        watch and the earliest start among the items executing now, paused ones aside."""
        every = self.cfg.watch_every_minutes
        starts = [parse_stamp(r.rec["started"]) for r in self.runs.values()
                  if not nightshift.is_watch(r.rec) and r.rec.get("phase", "exec") == "exec" and not r.exited()
                  and not r.rec.get("paused_at")]
        if not every or not starts:
            return False
        ref = min(starts)
        if (last := self.log.last("watch", has="file")) and parse_stamp(last.ts) > ref:
            ref = parse_stamp(last.ts)
        return (at - ref).total_seconds() >= every * 60

    def _launch_watch(self, reason: str, flags: list[str], item: str | None = None,
                      by: str | None = None, force: bool = False) -> str | None:
        """Queue a watch item (readonly, `template: watch`), which starts at once beside
        anything; None, or why not. `force` (the `watch: now` signal) skips the planner and
        memory rules; never the one-at-a-time rule."""
        view = state.scan(self.cfg, self.log)
        live = [i for i, r in view.running.items() if nightshift.is_watch(r)]
        live += [it.id for q in view.queued.values() for it in q if it.template == nightshift.WATCH]
        if live:
            return f"a watch is already queued or running ({live[0]})"
        if not force:
            mins = self.cfg.watch_planner_minutes
            if (p := nightshift.planner_at(self.log)) and (now() - p).total_seconds() < mins * 60:
                return f"a planner session is active (its last signal or request {clock(p)})"
            if self.mem_level != "ok":
                return f"memory is at {self.mem_level}"
        running = [r["repo"] for r in view.running.values() if not nightshift.is_watch(r) and r["repo"] not in view.paused]
        repo = item.split("/", 1)[0] if item else (running[0] if running else next(iter(self.cfg.repos)))
        if self._reorder_pending() == repo:
            return f"a reorder of {repo} is being finished"
        name = nightshift.watch_name(view, repo)
        path = self.cfg.path("queue", repo, f"{name}.md")
        write_text(path, WATCH_FRONT.format(repo=repo, hours=self.cfg.watch_max_hours) + WATCH_BODY.format(reason=reason))
        rel = self.cfg.rel(path)
        self.log.append("watch", item=f"{repo}/{name}", paths=[rel], file=rel, reason=reason, flags=flags,
                        by=by or self._by or "conductor")
        return None

    # ---------------------------------------------------------------- its actions
    def _watch_actions(self, rec: dict) -> None:
        """A finished watch's `## Actions` lines, carried out `by: watch`; anything else
        it wrote there is refused with a warning (it recommends those in its report). A
        `stuck:` is a tell that arms the stuck escalation (`check_stuck`); the round cap never
        holds it, though it counts toward the cap for later tells."""
        item_id, report = rec["item"], Path(rec["report"])
        rel = self.cfg.rel(report)
        try:
            text = read_text(report)
        except (OSError, UnicodeDecodeError):
            return
        lines, inside = [], False
        for ln in text.splitlines():
            if re.match(r"^#+\s", ln):
                inside = bool(re.match(r"^#+\s*actions\s*$", ln.strip(), re.IGNORECASE))
            elif (inside and (s := ln.strip().lstrip("-*").strip()) and s.lower().rstrip(".") != "none"
                  and not FOOTER_RE.match(s)):
                lines.append(s.strip("`"))
        for n, s in enumerate(lines):
            verb, _, value = s.partition(":")
            verb, value = verb.strip().lower(), value.strip()
            try:
                if n >= MAX_ACTIONS:
                    raise ValueError(f"more than {MAX_ACTIONS} actions")
                urgent = verb == "notify!"                    # 179: only this one toasts
                if urgent:
                    verb = "notify"
                if verb not in ACTIONS or not value:
                    raise ValueError("a watch may only tell, stuck, answer or notify (notify!); "
                                     "it recommends the rest in its report")
                with self._attributed("watch"):
                    if verb == "tell" and (held := self._tell_held(value)):
                        # A check past its cap: Matt has to look, so it toasts.
                        self.log.append("notify", item=item_id, paths=[rel], text=held, held_tell=True, urgent=True)
                    elif verb == "tell":
                        self._tell(value, rel)
                    elif verb == "stuck":
                        self._tell(value, rel, stuck=True)
                    elif verb == "answer":
                        self._watch_answer(value, item_id, rel)
                    else:
                        self.log.append("notify", item=item_id, paths=[rel], text=value,
                                        **({"urgent": True} if urgent else {}))
            except Exception as exc:        # noqa: BLE001 - a bad action never stops its item concluding
                self.log.append("warning", item=item_id, paths=[rel], action=s,
                                note=f"watch action `{s}` not carried out: {exc}")

    def _tell_held(self, value: str) -> str | None:
        """The round cap (122): an item the watch has told `WATCH_TELLS` times gets no more
        tells from it; the line goes to Matt as a toast instead. The template asks for a
        notify after two tells on one issue; conductor can't judge "the same issue", so its
        backstop counts every watch tell to the item: by a third, Matt should look anyway."""
        ref, _, text = value.partition(" ")
        run = self._running_target(ref, "tell")
        told = [e for e in self.log.query(item=run.item_id, kinds=["tell"]) if e.detail.get("by") == "watch"]
        if len(told) < WATCH_TELLS:
            return None
        ids = ", ".join(f"#{e.id}" for e in told)
        return f"{run.item_id} already had {len(told)} watch tells ({ids}); the watch's next, held for you: {text.strip()}"

    # ---------------------------------------------------------------- a stuck item
    def check_stuck(self) -> None:
        """185: an item a watch called stuck (`stuck:`, a tell marked `stuck`) that has posted no
        progress line in the `watch_stuck_minutes` since is killed red, its branch kept; its
        finish queues the emergency response (land, retry, hold). Never on a flag alone, never
        while a process of its own still writes, while it waits on a blocking question, is
        paused or waits on the API; the clock starts again after a pause's `resume` or an API
        resume."""
        limit = self.cfg.watch_stuck_minutes * 60
        if not limit:
            return
        at = now()
        for item_id, run in list(self.runs.items()):
            rec = run.rec
            if (rec.get("phase", "exec") != "exec" or run.exited() or rec.get("api_wait") or rec.get("paused_at")
                    or item_id in self.blocked or nightshift.is_watch(rec)):
                continue
            if (tell := self._stuck_tell(item_id, rec)) is None:
                continue
            since = [parse_stamp(tell.ts), parse_stamp(rec.get("api_resumed") or rec["started"])]
            if (res := self.log.last("resume", repo=rec["repo"])) and item_id in (res.detail.get("items") or []):
                since.append(parse_stamp(res.ts))
            waited = (at - max(since)).total_seconds()
            if waited < limit or self.still_writing(item_id):
                continue
            minutes = round((at - parse_stamp(tell.ts)).total_seconds() / 60)
            why = (f"stuck: a watch called it stuck and told it so (#{tell.id}); no progress line in the "
                   f"{minutes} min since")
            pid = run.pid()
            procs.kill_tree(pid)
            self.log.append("stuck_kill", item=item_id, tell=tell.id, minutes=minutes, note=why)
            self.log.append("kill", item=item_id, pid=pid, reason=why)
            run.rec["killed_why"] = f"killed: {why}"
            self.finish(run, killed=True)

    def _stuck_tell(self, item_id: str, rec: dict):
        """The first `stuck:` tell to this run since its last progress line, or None."""
        p = self.log.last("progress", item=item_id)
        floor = p.id if p else 0
        started = parse_stamp(rec["started"]).replace(microsecond=0)     # events are stamped to the second
        return next((e for e in self.log.query(item=item_id, kinds=["tell"])
                     if e.detail.get("stuck") and e.id > floor and parse_stamp(e.ts) >= started), None)

    def _watch_answer(self, value: str, watch_id: str, rel: str) -> None:
        """`answer: <question> <answer> (source: <where>)`: an open question answered only with
        what Matt or the planner already said (a message, the item's prompt or an amendment),
        its source named in the answer. Conductor can't judge the source; the watch template
        forbids anything new, and the `watch_answer` event keeps the source for review."""
        m = ANSWER_RE.match(value)
        if not m:
            raise ValueError("an answer is `answer: <question id> <answer> (source: <where Matt or the planner "
                             "gave it>)`")
        ref, text, source = m.groups()
        q = questions.find(self.cfg.control, ref)
        if q is None or not q.is_open:
            raise ValueError(f"no open question {ref!r}")
        if q.answer_path.exists():
            raise ValueError(f"{q.id} already has an answer waiting")
        self.log.append("watch_answer", item=q.item, paths=[rel], question=q.id, text=text, source=source,
                        watch=watch_id)
        questions.write_answer(q, f"{text}\n\n(Answered by conductor's watch from what was already said: {source}.)",
                               by="watch")
