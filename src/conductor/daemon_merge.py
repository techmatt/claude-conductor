"""Serial merges into main (each item squashed to one commit), the prose-conflict
resolver, `land:` for a kept red branch, the report's `conductor:` stamp, and concluding
an item."""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from . import audits, executor, git, items, merge_prompt, models, parked, procs, regen, state, talk, worktrees
from .daemon_api import SPEND_KEYS
from .util import file_hash, now, parse_stamp, read_text, stamp, write_text

if TYPE_CHECKING:
    from .daemon import Run

STAMP_KEY = "conductor:"


def stamp_report(report: Path, text: str) -> bool:
    """Put `conductor: <text>` just after a report's header block (`report_header.header_block`),
    replacing an earlier stamp. False when there is no report."""
    try:
        lines = read_text(report).splitlines()
    except OSError:
        return False
    lines = [ln for ln in lines if not ln.strip().lower().startswith(STAMP_KEY)]
    lines.insert(executor.header_end(lines), f"{STAMP_KEY} {text}")
    write_text(report, "\n".join(lines) + "\n")
    return True


MODEL_KEY = "model:"
EARLY_PARTIAL_MINUTES = 30      # a `partial` for time that exits this long before its cap is checked
OUT_OF_TIME = re.compile(r"out of time|ran out|time ?box|time budget|time cap|no time (left|for)", re.I)


def early_partial(rec: dict, out: dict) -> int | None:
    """Minutes still left before its cap when a `partial: … out of time` executor exited, if
    EARLY_PARTIAL_MINUTES or more."""
    if out.get("status") != "partial" or not OUT_OF_TIME.search(str(out.get("partial") or "")):
        return None
    try:
        left = (parse_stamp(rec["deadline"]) - parse_stamp(rec.get("exited") or stamp())).total_seconds() / 60
    except (KeyError, TypeError, ValueError):
        return None
    return int(left) if left >= EARLY_PARTIAL_MINUTES else None


def stamp_model(report: Path, model_id: str) -> bool:
    """Put `model: <id>` (what ran the item, models.py) after a report's header lines, so it
    never splits the header `read_header` reads; replaces an earlier one there. False when
    there is no report."""
    return stamp_header(report, MODEL_KEY, model_id)


FARM_KEY = "farm:"


def farm_split(control: Path, item_id: str) -> str | None:
    """Where the item's farm shards ran, `18 remote, 2 local shards (3 jobs)`, from the
    remote state's job records; None when it farmed nothing."""
    from .remote import record, settings as remote_settings
    s = record.split(control.joinpath(*remote_settings.STATE), item_id)
    return record.split_text(s) if s else None


def stamp_header(report: Path, key: str, value: str) -> bool:
    """Put `<key> <value>` at the end of a report's header block, replacing an earlier one there."""
    try:
        lines = read_text(report).splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    block = executor.header_block(lines)
    at = block[-1] + 1 if block else 0
    drop = [n for n in block if lines[n].strip().lower().startswith(key)]
    lines.insert(at, f"{key} {value}")
    lines = [ln for n, ln in enumerate(lines) if n not in drop]   # all before `at`: indices hold
    write_text(report, "\n".join(lines) + "\n")
    return True


class MergeMixin:
    def main_checkout_busy(self, repo: str) -> str | None:
        """Why `repo`'s main checkout is in use (an item running in it, a merge or `land:`), or
        None: a picker's `on_pick` waits for it."""
        for run in [*self.runs.values(), *self.landings.values()]:
            if run.rec.get("repo") != repo:
                continue
            if run.rec.get("phase") in ("merge", "land"):
                return f"{run.rec['item']} is landing on {repo}'s main"
            if not run.rec.get("worktree"):
                return f"{run.rec['item']} runs in {repo}'s main checkout"
        return None

    def process_on_pick(self, saved: list) -> None:
        """Queue each saved picker's `on_pick`, start what may start, log what finished."""
        for ev in saved:
            self.on_pick.saved(ev.detail, ev.item)
        for d in self.on_pick.poll(self.main_checkout_busy):
            item = d.pop("item", None)
            self.log.append("pick_command", item=item, paths=[f"picks/{d['name']}.on_pick.txt"], **d)

    def process_merges(self) -> None:
        """Land finished items on main, per repo serially in finish order, then the
        `land:` requests (kept red branches)."""
        pending: dict[str, list[Run]] = {}
        for run in [*self.runs.values(), *self.landings.values()]:
            if run.rec.get("phase") in ("merge", "land"):
                pending.setdefault(run.rec["repo"], []).append(run)
        for repo, runs in pending.items():
            if self.on_pick.busy_repo(repo):
                continue                # a picker's on_pick reads the main checkout; it ends in ≤2 min
            for run in sorted(runs, key=lambda r: (r.rec["phase"] == "land", r.rec["exited"], r.item_id)):
                if not self._merge(run):
                    break

    def _squash_subject(self, run: Run) -> str:
        """The landed commit's subject: the item id and the branch's final commit's subject,
        which says what landed (a title goes stale).
        A branch already squashed keeps its subject. With no commit of its own: the title
        (the body's first heading, less a leading item number)."""
        repo = run.rec["repo"]
        final = git.run(self.cfg.repos[repo], "log", "-1", "--no-merges", "--format=%s",
                        f"{self.cfg.opts(repo).main}..{run.rec['branch']}").strip()
        if final == run.rec["item"] or final.startswith(f"{run.rec['item']}: "):
            return final
        if final:
            return f"{run.rec['item']}: {final}"
        body = items.parse(run.md_path, run.rec["repo"]).body if run.md_path.is_file() else ""
        title = next((ln.lstrip("#").strip() for ln in body.splitlines() if ln.startswith("#")), "")
        title = re.sub(r"^\d+[a-z]?\s*[—–:.-]\s*", "", title)[:100].strip()
        return f"{run.rec['item']}: {title}" if title else run.rec["item"]

    def _merge(self, run: Run) -> bool:
        """One merge attempt; False when it holds or a merge executor is resolving a
        prose conflict (later merges in the repo wait too)."""
        rec = run.rec
        wt = Path(rec["worktree"])
        res = rec.get("resolve")
        repo_path = self.cfg.repos[rec["repo"]]
        m: worktrees.Merge | None = None
        try:
            before = git.rev(repo_path, self.cfg.opts(rec["repo"]).main)   # pre-merge main
            if rec.get("regen"):
                m = self._regen_poll(run)
                if isinstance(m, bool):
                    return m
            elif res and res["state"] == "running":
                if not self._resolver_exited(run):
                    return False
                if problem := self._judge_resolver(run):
                    self._conflict(run, res["files"], problem, f"prose conflict in {', '.join(res['files'])}: "
                                   f"the merge executor failed ({problem})", resolver=res["log"],
                                   note="rebase aborted: the branch keeps the item's version, main keeps its own; "
                                        "worktree kept")
                    return True
                res["state"] = "resolved"
                rec["resolved"] = sorted(set(rec.get("resolved", [])) | set(res["files"]))
                self._save(run)
            if m is not None:
                pass                                # continued by `_regen_poll`
            elif res:
                m = worktrees.continue_rebase(self.cfg, rec["repo"], wt, rec["branch"], res["files"])
                if not (m.outcome == "hold" and git.rebase_in_progress(wt)):
                    rec.pop("resolve")              # the stopped rebase is over, one way or another
                    self._save(run)
            else:
                m = worktrees.merge(self.cfg, rec["repo"], wt, rec["branch"], self._squash_subject(run))
        except git.GitError as exc:
            m = worktrees.Merge("hold", reason=f"git failed: {str(exc)[:300]}")
        if m.outcome == "regenerate":
            return self._start_regen(run, m)
        if m.restored:
            self.log.append("warning", item=run.item_id, branch=rec["branch"], files=m.restored,
                            note=f"main checkout restored to its HEAD: a fast-forward of {rec['branch']} stopped "
                                 f"part-way ({len(m.restored)} of its paths put back)")
        if m.dirty:
            self.log.append("checkout_dirty", item=run.item_id, branch=rec["branch"], files=m.dirty, error=m.reason,
                            note="the merge waits until the main checkout is clean; these paths are not the branch's")
        if m.outcome == "resolve":
            return self._start_resolver(run, m)
        if m.outcome == "hold":
            return self._merge_hold(run, m.reason)
        out = rec["outcome"]
        if m.outcome == "conflict":
            # No files means the worktree itself refused (not on its branch, uncommitted
            # changes): say that, not a rebase conflict that never happened.
            self._conflict(run, m.files, m.reason,
                           f"rebase onto {self.cfg.opts(rec['repo']).main} conflicted" if m.files else m.reason,
                           note="branch kept; main untouched")
            return True
        # The item's own commits: from pre-merge main, so an alongside neighbour merged since
        # the cut isn't counted; from the cut point when main already held them (a restart).
        since = before if before and before != m.sha else rec["base"]
        commits = git.commits_between(repo_path, since, m.sha) if m.sha else []
        extra = {"resolved": rec["resolved"]} if rec.get("resolved") else {}
        if rec.get("regenerated"):
            extra["regenerated"] = rec["regenerated"]       # generated files rewritten over a conflict
        if m.squashed:
            extra["squashed"] = m.squashed
        if rec["phase"] == "land":
            self._landed(run, m.sha, len(commits), m.reason, extra)
            return True
        out["merged"] = m.sha
        self.log.append("merge", item=rec["item"], branch=rec["branch"], sha=m.sha, commits=len(commits),
                        note=m.reason, **extra)
        rec["phase"] = "concluding"
        self._save(run)
        self.want_push(rec["repo"], "merge")       # off the loop, in process_pushes (daemon_push)
        self._worktree_op(rec, "removed", "merged")
        self._conclude(run)
        return True

    def _merge_hold(self, run: Run, why: str) -> bool:
        """The landing waits on something that is not the item's content (a dirty main
        checkout, a git failure, conductor's own machinery): tried again next tick."""
        reason = f"merge waits: {why}"
        if self._hold(run.item_id, reason):
            self.log.append("hold", item=run.item_id, reason=reason, merge=True)
        return False

    def _conflict(self, run: Run, files: list[str], error: str, reason: str, note: str, **extra) -> None:
        """The merge failed on content: red, rebase aborted, branch and worktree kept."""
        rec, out = run.rec, run.rec["outcome"]
        worktrees.abort_rebase(Path(rec["worktree"]))
        rec.pop("resolve", None)
        rec.pop("regen", None)
        if rec["phase"] == "land":
            self._land_failed(run, files, error, reason, note, **extra)
            return
        out["status"] = "red"
        out["reasons"] = out["reasons"] + [reason]
        self.log.append("conflict", item=rec["item"], branch=rec["branch"], files=files, error=error, note=note,
                        **extra)
        rec["phase"] = "concluding"
        self._save(run)
        self._worktree_op(rec, "kept", "conflict: branch and worktree kept for inspection")
        self._conclude(run)

    # ---------------------------------------------------------------- generated files (regen.py)
    REGEN_STEPS = 3         # stops regenerated in one landing before it is a conflict

    def _start_regen(self, run: Run, m: worktrees.Merge) -> bool:
        """The rebase stopped on declared generated files only: main's side, then the repo's
        `regenerate` command and tests on a thread. False while they run (later merges wait)."""
        cfg, rec = self.cfg, run.rec
        wt, repo, spec = Path(rec["worktree"]), rec["repo"], cfg.opts(rec["repo"]).regenerate
        main = cfg.opts(repo).main
        step = rec["regen_steps"] = rec.get("regen_steps", 0) + 1
        why = f"it stopped {step} times" if step > self.REGEN_STEPS else regen.take_main(wt, m.files)
        if why:
            self._conflict(run, m.files, why, f"rebase onto {main} conflicted in generated files "
                           f"{', '.join(m.files)}; not regenerated: {why}", note="branch kept; main untouched")
            return True
        log = cfg.path("reports", f"{repo}__{rec['name']}.regen.log")
        self.regen_jobs[run.item_id] = regen.Job(spec, wt, log).start()
        rec["regen"] = {"state": "running", "files": m.files, "head": git.head(wt), "log": str(log), "started": stamp()}
        self._save(run)
        self.log.append("regenerate", item=rec["item"], branch=rec["branch"], files=m.files, paths=[cfg.rel(log)],
                        command=spec.command, test=spec.test, step=step,
                        note=f"rebase onto {main} stopped on generated files only: main's side, then the command "
                             f"and tests, before it lands")
        return False

    def _regen_poll(self, run: Run) -> worktrees.Merge | bool:
        """A regenerate job: False while it runs, True once it failed (red, rebase aborted), else
        the continued rebase. One the daemon lost (a restart) starts the landing over."""
        rec, g = run.rec, run.rec["regen"]
        wt, spec = Path(rec["worktree"]), self.cfg.opts(rec["repo"]).regenerate
        if g["state"] == "running":
            job = self.regen_jobs.get(run.item_id)
            if job is None or spec is None:
                worktrees.abort_rebase(wt)
                rec.pop("regen")
                self._save(run)
                return self._merge_hold(run, "regenerating was cut off (a restart or a config change); "
                                             "landing again from the branch")
            if not job.done:
                return False
            del self.regen_jobs[run.item_id]
            why = None
            moved = not job.result["ok"] or not wt.is_dir() or not git.rebase_in_progress(wt) \
                or git.head(wt) != g["head"]
            touched = [] if moved else regen.changed(wt)
            if not job.result["ok"]:
                why = regen.failure(spec, job.result)
            elif moved:
                why = "the stopped rebase moved while it ran"
            elif other := [f for f in touched if not spec.covers(f)]:
                why = f"it changed {other[:5]}, which are not declared generated files"
            elif marked := [f for f in g["files"] if (wt / f).is_file() and any(
                    ln.startswith(("<<<<<<<", ">>>>>>>")) for ln in (wt / f).read_text("utf-8", "replace").splitlines())]:
                why = f"conflict markers remain in {marked}"
            if why:
                self._conflict(run, g["files"], why, f"rebase onto {self.cfg.opts(rec['repo']).main} conflicted in "
                               f"generated files {', '.join(g['files'])}; regenerating failed: {why}",
                               regen_log=g["log"], note="rebase aborted: branch kept, main untouched; worktree kept")
                return True
            g.update(state="regenerated", stage=sorted(set(g["files"]) | set(touched)),
                     seconds=job.result.get("seconds"))
            rec["regenerated"] = sorted(set(rec.get("regenerated", [])) | set(g["stage"]))
            self._save(run)
        m = worktrees.continue_rebase(self.cfg, rec["repo"], wt, rec["branch"], g["stage"])
        if not (m.outcome == "hold" and git.rebase_in_progress(wt)):
            rec.pop("regen")
            self._save(run)
        return m

    # ---------------------------------------------------------------- merge executors
    def _start_resolver(self, run: Run, m: worktrees.Merge) -> bool:
        """The rebase stopped on prose files only: a short merge executor resolves them in
        the item's worktree. False while it runs or when it could not start (a hold)."""
        cfg, rec = self.cfg, run.rec
        wt, repo = Path(rec["worktree"]), rec["repo"]
        paths = executor.RunPaths.for_name(cfg, repo, rec["name"])
        step = rec["resolve_steps"] = rec.get("resolve_steps", 0) + 1     # one per stop of the rebase
        self._guard_check(f"before the merge executor of {rec['item']}")
        # What the executor may change: the conflicted files, nothing else.
        touched = [f for f in git.run(wt, "diff", "HEAD", "--name-only", "-z").split("\0") if f]
        hashes = {f: file_hash(wt / f) for f in touched if f not in m.files}
        stopped = git.run(wt, "log", "-1", "--format=%h %s", "REBASE_HEAD", check=False).strip()
        main_sha = git.rev(cfg.repos[repo], cfg.opts(repo).main)
        upstream = git.commits_between(cfg.repos[repo], rec["base"], main_sha)
        body = executor.body(cfg, items.parse(run.md_path, repo)) if run.md_path.is_file() else ""
        write_text(paths.merge_prompt, merge_prompt.build_merge_prompt(cfg, rec["item"], rec, m.files, upstream,
                                                                   stopped, body))
        for stale in (paths.merge_log, paths.merge_stderr):
            stale.unlink(missing_ok=True)
        session = str(uuid.uuid4())
        model = models.current_id()                 # a new session: the toggle's model now
        res = {"state": "running", "step": step, "files": m.files, "head": git.head(wt), "hashes": hashes,
               "touched": touched, "untracked": worktrees.untracked(wt), "session_id": session,
               "log": str(paths.merge_log), "started": stamp(),
               "deadline": stamp(now() + timedelta(minutes=cfg.merge_minutes)), "tamper_before": len(run.tamper),
               "pid": None, "create_time": None, "model": model}
        rec["resolve"] = res
        self._save(run)
        try:
            run.resolver = procs.spawn(executor.command(cfg, session, None, model=model), wt, paths.merge_prompt,
                                       paths.merge_log, paths.merge_stderr, env=executor.launch_env())
        except OSError as exc:
            # Conductor's machinery, not the item's content: abort and land again next tick.
            worktrees.abort_rebase(wt)
            rec.pop("resolve", None)
            self._save(run)
            return self._merge_hold(run, f"the merge executor did not start ({exc})")
        res["pid"], res["create_time"] = run.resolver.pid, procs.create_time(run.resolver.pid)
        self._save(run)
        self.log.append("resolve", item=rec["item"], paths=[cfg.rel(paths.merge_log)], files=m.files, step=step,
                        session_id=session, pid=res["pid"], deadline=res["deadline"], commit=stopped, model=model,
                        note=f"prose conflict while rebasing onto {cfg.opts(repo).main}; a merge executor resolves it")
        return False

    def _resolver_exited(self, run: Run) -> bool:
        res = run.rec["resolve"]
        if run.resolver is not None:
            exited = run.resolver.poll() is not None
        else:                                       # adopted after a restart
            exited = not procs.alive(res.get("pid"), res.get("create_time"))
        if not exited and now() > parse_stamp(res["deadline"]):
            procs.kill_tree(res["pid"])
            res["killed"] = True
            self._save(run)
            exited = True
        if exited:
            run.resolver = None
            procs.release_job(res.get("pid"), res.get("create_time"))
        return exited

    def _judge_resolver(self, run: Run) -> str | None:
        """What is wrong with the merge executor's work, or None: it resolved exactly the
        conflicted files and left the stopped rebase as it found it."""
        rec, res = run.rec, run.rec["resolve"]
        wt = Path(rec["worktree"])
        self._guard_check(f"after the merge executor of {rec['item']}")
        if len(run.tamper) > res.get("tamper_before", 0):
            return "it changed the control folder (reverted)"
        if res.get("killed"):
            return f"it ran past merge_minutes ({self.cfg.merge_minutes:g})"
        result = executor.read_result(Path(res["log"]))
        if result is None or result.get("is_error"):
            return "it left no result" if result is None else f"it errored: {result.get('subtype')}"
        if not wt.is_dir() or not git.rebase_in_progress(wt) or git.head(wt) != res["head"]:
            return "it moved the stopped rebase (ran git)"
        touched = [f for f in git.run(wt, "diff", "HEAD", "--name-only", "-z").split("\0") if f]
        if other := sorted(set(touched) - set(res["touched"])) + sorted(
                f for f, h in res["hashes"].items() if file_hash(wt / f) != h):
            return f"it changed {other[:5]}, which were not in conflict"
        if worktrees.untracked(wt) != res["untracked"]:
            return "it added untracked files"
        for f in res["files"]:
            try:
                lines = (wt / f).read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                return f"{f} is gone"
            if any(ln.startswith(("<<<<<<<", ">>>>>>>")) for ln in lines):
                return f"conflict markers remain in {f}"
        return None

    def _settle_parked(self, run: Run) -> dict:
        """The parked edits it carried: what its report answered `done` (its work landed)
        stays in the done file; the rest goes back to `parked/<repo>.md`. Once per item,
        saved first, so a restart before the finish never puts them back twice."""
        rec = run.rec
        if "parked_settled" not in rec:
            try:
                text = read_text(Path(rec["report"]))
            except (OSError, UnicodeDecodeError):
                text = ""
            done, back = parked.settle(rec["parked"], text, landed=rec["outcome"]["status"] != "red")
            rec["parked_settled"] = {"done": [e["text"] for e in done], "back": [e["text"] for e in back]}
            self._save(run)
            parked.put_back(self.cfg.control, rec["repo"], rec["parked_settled"]["back"])
        s = rec["parked_settled"]
        return {"parked_done": s["done"], "parked_back": s["back"]}

    def _conclude(self, run: Run) -> None:
        cfg, rec = self.cfg, run.rec
        item_id, repo, out = rec["item"], rec["repo"], rec["outcome"]
        done_md = f"done/{repo}/{rec['name']}.md"
        extra = {k: rec[k] for k in ("branch", "api_tries", "retried") if rec.get(k)}
        if out.get("merged"):
            extra["merged"] = out["merged"]
        if rec.get("template"):
            extra["template"] = rec["template"]
        if rec.get("resume_of"):
            extra["resume_of"] = rec["resume_of"]
        report_paths = [cfg.rel(Path(rec["report"])), cfg.rel(Path(rec["log"])), done_md]
        notes = executor.RunPaths.for_name(cfg, repo, rec["name"]).audit
        if audits.writes_notes(rec):
            extra["audit"] = True
            if notes.is_file():
                report_paths.append(cfg.rel(notes))
        if rec.get("template") in audits.USES_NOTES and out["status"] != "red":
            # What this cleanup (or general cleanup, its own notes too) acted on: the next
            # cleanup sees only newer notes. A red one uses none.
            used = list(rec.get("notes") or [])
            if audits.canonical(rec["template"]) == "general_cleanup" and notes.is_file():
                used.append(item_id)
            if used:
                self.log.append("audit_used", item=item_id, notes=used,
                                paths=[cfg.rel(audits.note_path(cfg, *n.split("/", 1))) for n in used])
        # `red` before `finish`: a restart that finds the finish logged only moves the
        # item, so the red hold must already be on record.
        self.process_talk()
        for msg in talk.set_aside(cfg.control, item_id):
            if talk.is_amend(msg):
                kept = self._keep_amendment(msg)
                self.log.append("warning", item=item_id, amend=msg.get("id"), paths=[cfg.rel(kept)] if kept else [],
                                note=f"amendment #{msg.get('id')} was never delivered: the executor exited first")
                continue
            self.log.append("warning", item=item_id, tell=msg.get("id"),
                            note=f"message #{msg.get('id')} was never delivered: the executor exited first")
        if rec.get("model"):
            stamp_model(Path(rec["report"]), rec["model"])
            extra["model"] = rec["model"]
            if len(rec.get("models") or []) > 1:
                extra["models"] = rec["models"]         # a `retry: … model:` moved it, oldest first
        if farmed := farm_split(cfg.control, item_id):   # the planner sees the remote/local split unasked
            stamp_header(Path(rec["report"]), FARM_KEY, farmed)
            extra["farm"] = farmed
        if text := self._outcome_stamp(rec):
            stamp_report(Path(rec["report"]), text)
        # A readonly resume item (an ask) has nothing to protect, so its red never holds; a self-audit writes.
        after_red = "continue" if rec.get("resume_of") and rec.get("readonly") else rec.get("after_red", "stop")
        if out["status"] == "red":
            # Its data outside git now matches the kept branch, not main: the inbox offers `land:`.
            outside = {"external_data": rec["branch"]} if rec.get("external_data") and rec.get("branch") else {}
            # Before it holds, an emergency response (daemon_emergency); saved, so a restart
            # here never queues a second.
            if "emergency" not in rec:
                rec["emergency"] = self._launch_emergency(rec, after_red)
                self._save(run)
            if rec["emergency"]:
                outside["emergency"] = extra["emergency"] = rec["emergency"]
            self.log.append("red", item=item_id, paths=[cfg.rel(Path(rec["report"]))],
                            reasons=out["reasons"], after_red=after_red, **outside)
        if out.get("conductor"):
            extra["conductor"] = out["conductor"]       # a red of conductor's making, landed anyway
        if rec.get("parked"):
            extra |= self._settle_parked(run)
        if out.get("merged") or not rec.get("worktree") and out["status"] != "red":
            self._apply_item_config(run)                # daemon_config: before its repo's next item starts
        if len(out.get("picks") or []) > 1:
            extra["picks"] = out["picks"]               # one per `pick:` line; `pick` is the first
        if left := early_partial(rec, out):
            extra["early_partial"] = left               # the inbox asks whether the rest would have fit
        extra |= {k: out[k] for k in SPEND_KEYS if out.get(k)}     # tokens and yield, for `stats`
        if out.get("status_note"):
            extra["status_note"] = out["status_note"]   # what followed the status word on its line
        self.log.append(
            "finish", item=item_id, paths=report_paths,
            status=out["status"], report_status=out["report_status"], reasons=out["reasons"],
            blocks=out["blocks"], carry=out["carry"], slow=out.get("slow"), pick=out.get("pick"),
            friction=out.get("friction"), warnings=out.get("warnings"), partial=out.get("partial"), matt_on=out.get("matt_on"),
            bars=out.get("bars"),
            session_id=rec["session_id"], exit_code=out["exit_code"],
            cost_usd=out["cost_usd"], turns=out["turns"], exited=rec.get("exited"),
            needs_planner=rec.get("needs_planner", False), after_red=after_red, **extra,
        )
        self._retry_cleared(run)                # daemon_api: a `retry:` that landed lifts its red's hold
        self.note_retro_skip(item_id)           # daemon_retros: a `partial` only waiting on Matt
        if rec.get("template") == "watch" and out["status"] != "red":
            self._watch_actions(rec)            # its tell, notify and stuck lines (daemon_watch)
        if rec.get("template") == "emergency":
            self._emergency_verdict(rec)        # land, release or hold its red's queue (daemon_emergency)
        rec["phase"] = "done"
        if run.rec_path.exists():
            self._save(run)
        self._move_to_done(run)
        self.runs.pop(item_id, None)
        self._compact_logs([item_id], index=True)
        self._close_questions(item_id)
        qdir = cfg.path("queue", repo)
        still_running = any(r.rec["repo"] == repo for r in self.runs.values())
        if not still_running and not items.item_files(qdir):
            self.log.append("queue_empty", item=item_id, repo=repo, last=item_id)
            # Not this item's own leftover: whatever held it a moment ago still does.
            self._retry_leftovers("queue empty", repo=repo, skip=item_id)

    @staticmethod
    def _outcome_stamp(rec: dict) -> str | None:
        """The report's `conductor:` line when conductor's outcome differs from the
        executor's `status:` line, else None."""
        out = rec["outcome"]
        if out.get("merged") and out.get("conductor"):
            return (f"landed on main as {out['merged'][:10]} despite a red of conductor's own making "
                    f"({'; '.join(out['conductor'])}); the work is on main")
        if out.get("merged") and rec.get("regenerated"):
            return (f"landed on main as {out['merged'][:10]} after regenerating {', '.join(rec['regenerated'])}: "
                    f"the rebase onto main conflicted only there, so conductor took main's side, ran the repo's "
                    f"`regenerate` command and tests (passed) and landed")
        if out["status"] == "red" and out.get("report_status") in ("done", "partial"):
            kept = rec.get("branch") and not rec.get("readonly") and not out.get("launch_failed")
            where = f"branch `{rec['branch']}` kept; `land: {rec['item']}` lands it" if kept else "nothing landed"
            return f"red ({'; '.join(out['reasons'])}); NOT on main: {where}"
        return None

    # ---------------------------------------------------------------- land: a kept red branch
    def _landing_path(self, item_id: str) -> Path:
        return state.landing_path(self.cfg, item_id)

    def _land(self, ref: str, rel: str) -> None:
        """`land: <item>`: land a finished item's kept branch on main through the same
        squash path as any merge (a merge executor for prose conflicts). Its record lives in
        `.conductor/landing/` until it lands or conflicts, so a restart resumes it."""
        from .daemon import Run
        item_id, view = self._finished_item("land", ref)
        repo, name = item_id.split("/", 1)
        fin = view.finishes[item_id]
        if item_id in self.landings:
            raise ValueError(f"land: {item_id} is already landing")
        if fin.detail.get("merged") or (prior := self.log.last("land", item=item_id)) \
                and prior.detail.get("state") == "landed":
            raise ValueError(f"land: {item_id} is already on main")
        rec_path = self.cfg.path("done", repo, f"{name}.run.json")
        rec = state.read_run(rec_path) if rec_path.is_file() else {}
        branch = rec.get("branch")
        if not branch or rec.get("readonly") or not git.rev(self.cfg.repos[repo], f"refs/heads/{branch}"):
            raise ValueError(f"land: {item_id} has no kept branch to land")
        wt = Path(rec["worktree"])
        if wt.is_dir() and worktrees.changed(wt):
            raise ValueError(f"land: {item_id}'s worktree {wt} has uncommitted changes; commit or discard them first")
        rec.pop("resolve", None)
        rec.update(phase="land", resolved=[], resolve_steps=0, land_signal=rel)
        run = Run(rec, self._landing_path(item_id), self.cfg.path("done", repo, f"{name}.md"))
        run.rec_path.parent.mkdir(parents=True, exist_ok=True)
        self._save(run)
        self.landings[item_id] = run
        self.log.append("land", item=item_id, paths=[rel], branch=branch, state="started")

    def _recover_landings(self) -> None:
        from .daemon import Run
        for p in sorted((self.cfg.state_dir / "landing").glob("*.json")):
            rec = state.read_run(p)
            self.landings[rec["item"]] = Run(rec, p, self.cfg.path("done", rec["repo"], f"{rec['name']}.md"))
            self.log.append("recover", item=rec["item"], note="land: interrupted by a restart; resumed")

    def _end_landing(self, run: Run) -> None:
        run.rec_path.unlink(missing_ok=True)
        self.landings.pop(run.item_id, None)
        self.holds.pop(run.item_id, None)       # a `land:` that ends without a `land` event

    def _landed(self, run: Run, sha: str | None, commits: int, note: str, extra: dict) -> None:
        from .daemon_signals import report_hashes
        rec, item_id, repo = run.rec, run.item_id, run.rec["repo"]
        self.want_push(repo, "merge")
        self._worktree_op(rec, "removed", "landed by land:")
        stamp_report(Path(rec["report"]), f"red at finish ({'; '.join(rec['outcome']['reasons'])}); landed "
                                          f"later by `land:` on main as {(sha or '')[:10]}")
        if rec.get("parked"):
            extra = extra | self._reclaim_parked(rec)
        # The stamp is conductor's: a reviewed report stays reviewed (`check_reviewed_reports`).
        self.log.append("land", item=item_id, paths=[self.cfg.rel(Path(rec["report"]))], branch=rec["branch"],
                        sha=sha, commits=commits, state="landed", note=note,
                        hashes=report_hashes(self.cfg, item_id), **extra)
        self._apply_item_config(run)
        self._end_landing(run)
        self._emergency_landed(rec, sha)        # its emergency response's verdict, carried out
        if (ev := state.scan(self.cfg, self.log).red_hold.get(repo)) and ev.item == item_id:
            self.log.append("clear", repo=repo, paths=[rec["land_signal"]], by="conductor",
                            note=f"{item_id}, whose red held the queue, landed")

    def _reclaim_parked(self, rec: dict) -> dict:
        """Its work is on main now: the parked edits its report answered `done`, which its red
        put back, come out of `parked/<repo>.md` again, so `land X` alone recovers it."""
        try:
            text = read_text(Path(rec["report"]))
        except (OSError, UnicodeDecodeError):
            text = ""
        done, _ = parked.settle(rec["parked"], text, landed=True)
        back = (rec.get("parked_settled") or {}).get("back") or []
        found = parked.reclaim(self.cfg.control, rec["repo"], [e["text"] for e in done if e["text"] in back])
        return {"parked_done": found} if found else {}

    def _land_failed(self, run: Run, files: list[str], error: str, reason: str, note: str, **extra) -> None:
        rec = run.rec
        self.log.append("conflict", item=run.item_id, branch=rec["branch"], files=files, error=error, note=note,
                        land=True, **extra)
        self._worktree_op(rec, "kept", "land: conflicted; branch and worktree kept")
        stamp_report(Path(rec["report"]), f"red ({'; '.join(rec['outcome']['reasons'])}); `land:` failed too "
                                          f"({reason}); NOT on main: branch `{rec['branch']}` kept")
        self._end_landing(run)
        self._emergency_land_failed(rec, reason)
