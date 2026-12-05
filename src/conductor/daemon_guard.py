"""The daemon's control-folder guard: compare with the snapshot, revert, pin a tamper on the
items that did it (`guard.py` holds the snapshot itself; `docs/guard.md`)."""

from __future__ import annotations

import psutil

from . import git, guard, talk
from .util import stamp


class GuardMixin:
    def _guard_check(self, context: str) -> None:
        """Compare the control folder to the snapshot while executors run; revert and
        pin the change on the running items."""
        if not self.snapshot:
            return
        if getattr(self, "restore_due", False):     # 167: a failed request's rollback, finished first
            if self._restore() is not None:
                return                      # still failing: its red is out; nothing is blamed meanwhile
        changes = guard.diff(self.cfg.control, self.snapshot)
        if not changes:
            return
        active = self._active()
        own = self.own_control_git(changes)     # conductor's own push or commit (daemon_push)
        if not active or own:
            self.log.append("drift", paths=guard.changed_paths(changes), changes=changes, **own,
                            note=f"changed while no executor ran ({context}); accepted" if not active else
                            f"conductor's own git work ({own['own']}) while {', '.join(sorted(active))} ran; accepted")
            self.snapshot = guard.take(self.cfg.control, self.cfg.state_dir, stamp())
            for run in active.values():         # a red of conductor's making: the item still lands
                run.rec.setdefault("own_changes", []).extend(changes)
                self._save(run)
            return
        taken = self.snapshot.taken
        failed = self._restore()
        running = sorted(active)
        # Pinned on the items whose own writing tool calls named a changed path since the
        # snapshot (`talk.note_touch`, `guard.named`): writing its report, or naming any other
        # file, is no evidence. None did (a change from outside, a script or a relative path
        # that never names the folder, a stage or merge executor, which runs no hook, a call
        # still running): every active item takes it, as before.
        made = [i for i in running if guard.named(talk.touched_since(self.cfg.control, i, taken), changes)]
        blamed = made or running
        # What did it (160): the blamed items' recorded calls naming a changed path, else the
        # processes under them that name the folder now.
        by = [c for i in made for c in talk.commands_since(self.cfg.control, i, taken, changes)]
        by = by or guard.suspects(self.cfg.control, {i: self._root_proc(active[i]) for i in blamed})
        self.log.append("tamper", item=blamed[0] if len(blamed) == 1 else None,
                        paths=guard.changed_paths(changes), changes=changes,
                        concurrent=running if len(running) > 1 else [], found=context,
                        attributed=made if made and len(running) > 1 else [], by=by[:4],
                        **({"restore_failed": failed} if failed else {}))
        for item_id in blamed:
            active[item_id].tamper += changes
            active[item_id].rec.setdefault("tamper_by", []).extend(b for b in by[:4]
                                                                    if b not in active[item_id].rec["tamper_by"])
            self._save(active[item_id])

    def _restore(self) -> str | None:
        """Put the control folder back to the snapshot; the error when that fails (167: an
        uncaught one killed helium-hustle's daemon). The snapshot stays, and the next guard
        check tries again before it compares, so the leftover is never drift or a tamper."""
        try:
            guard.restore(self.cfg.control, self.cfg.state_dir, self.snapshot)
        except (git.GitError, OSError) as exc:
            self.restore_due = True
            return str(exc)
        self.restore_due = False
        return None

    @staticmethod
    def _root_proc(run):
        if run.proc is not None:
            return run.proc
        try:
            p = run.popen or run.resolver
            return psutil.Process(p.pid) if p else None
        except psutil.Error:
            return None
