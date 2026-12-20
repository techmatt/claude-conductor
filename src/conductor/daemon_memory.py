"""Memory sampling: the box's level, each live item's process tree, and what running items are told."""

from __future__ import annotations

import time
from pathlib import Path

import psutil

from . import load as load_mod
from . import memory, procs, talk
from .util import parse_stamp, stamp

# What a running item is told when the box's memory level changes (`sample_memory`).
MEMORY_TELLS = {
    "pressure": ("Conductor: the machine is low on memory ({free} GiB free, {percent}% of commit used). Keep "
                 "working, but cut parallelism now: one browser and one test worker at a time, close dev servers "
                 "and browsers you are not using, and start no new parallel subagents or workflows until conductor "
                 "says memory is back to normal."),
    "critical": ("Conductor: memory is CRITICAL ({free} GiB free, {percent}% of commit used). Finish or stop "
                 "whatever runs in parallel now: one process at a time, no browsers you are not using this "
                 "minute, no subagents or workflows. Commit your work so far. Conductor will not kill you."),
    "ok": ("Conductor: memory is back to normal ({free} GiB free, {percent}% of commit used); you may go back to "
           "your usual parallelism."),
}


BUDGET_REARM = 0.8              # an item told it passed its budget is told again only after falling under this share
BUDGET_TELL = ("Conductor: your processes use {used} GB, over this item's memory budget of {budget} GB ({top}). "
               "If the job in flight is nearly done, let it finish; otherwise stop it and run it again at cheaper "
               "settings (lower resolution or samples, tiles, fewer workers) that fit the budget. Run nothing "
               "else heavy beside it. Conductor will not kill you; say in your report what you changed.")


def own_mb() -> int | None:
    """The daemon's own private MiB (its footprint in each sample)."""
    try:
        return round(procs.usage(psutil.Process())[0] / 2 ** 20)
    except (psutil.Error, OSError):
        return None


WRITING_SECONDS = 90          # a tool that wrote this recently is still at work (`still_writing`)
WRITING_SAMPLES = 3             # or this many samples, on a box sampling more slowly

LOAD_SAMPLES = 3                # samples in a row short of threads before a warning: never one spike
LOAD_CAUTION = "a rate or timing read now is inflated: don't set a budget from it"
# Information, not an order: an executor read as an order kills and relaunches running work.
LOAD_TELL = ("Conductor, for information: the box has {free:g} hardware threads free, under {keep}, and your "
             "processes are a large share of it ({load}). Let the unit in flight finish and start the next one "
             "with fewer threads; never kill and relaunch running work for load alone. Meanwhile "
             + LOAD_CAUTION + ".")


class MemoryMixin:
    def _forget_run(self, item_id: str | None = None) -> None:
        """An item's executor exited (`finish`): drop what was kept per item. With no id,
        every item no longer in `runs` (a recovery rebuilt them)."""
        for told in (self.mem_told, self.load_told, self._writes, self.budget_told):
            for i in [item_id] if item_id else [i for i in told if i not in self.runs]:
                told.pop(i, None)

    def sample_memory(self, force: bool = False) -> None:
        """Every `memory_sample_seconds`: the box's commit and free RAM, each live item's
        process tree by kind (stored in `.conductor/memory.jsonl`), the heartbeat, and a
        `memory` event (`memory_critical` at the top level) when the level changes.
        Between samples, every tick reads the box alone (microseconds): a level that
        rises samples at once: commit can go from 84% to 95% inside one 30s interval, from ok
        straight to critical."""
        every = self.cfg.memory_sample_seconds
        if not every:
            return
        try:
            status = self.memory_probe()
        except OSError as exc:
            if force or self._mem_at is None or time.monotonic() - self._mem_at >= every:
                self._mem_at = time.monotonic()
                self.log.append("warning", note=f"memory sample failed: {exc!r}")
            return
        if not force and self._mem_at is not None and time.monotonic() - self._mem_at < every:
            rising = memory.level(status, self.cfg, self.mem_level)
            if memory.LEVELS.index(rising) <= memory.LEVELS.index(self.mem_level):
                return
        self._mem_at = time.monotonic()
        trees = {}
        live = [*self.runs.items(), *self.stages.items()]
        claimed = set().union(set(), *(procs.family(r.pid()) for _, r in live))
        for item_id, run in live:
            phase = run.rec.get("phase", "exec")
            if phase == "merge" and run.resolver is not None and run.resolver.poll() is None:
                trees[item_id] = memory.tree(run.resolver.pid)      # its merge executor
            elif phase in ("exec", "staging", "setup") and not run.exited():     # setup: the runner's tree
                # Plus what it detached in its worktree (`( cmd & )`, a server): an orphan
                # is outside the tree.
                left = [p.pid for p in procs.strays(Path(run.rec["worktree"]), parse_stamp(run.rec["started"]).timestamp() - 5,
                                                    time.time(), claimed)] if run.rec.get("worktree") else []
                trees[item_id] = memory.tree(run.pid(), *left)
        was = self.mem_level
        now_level = memory.level(status, self.cfg, was)
        if memory.LEVELS.index(now_level) >= memory.LEVELS.index(was):
            self._mem_clear_since = None
            self.mem_level = now_level                  # a rise counts at once
        else:
            # A fall counts once the box has stayed clear for memory_calm_seconds: a
            # leaking service on this box swings free RAM by gigabytes every few minutes.
            self._mem_clear_since = self._mem_clear_since or time.monotonic()
            if time.monotonic() - self._mem_clear_since >= self.cfg.memory_calm_seconds:
                self.mem_level, self._mem_clear_since = now_level, None
        moved = time.monotonic()
        for item_id, t in trees.items():
            was_written, at = self._writes.get(item_id, (t.writes, None))   # its first sample is the baseline
            self._writes[item_id] = (t.writes, moved if t.writes != was_written else at)
        owned = {pid: item_id for item_id, t in trees.items() for pid in t.pids}
        try:
            load_mod.publish(self.cfg.state_dir, self.cfg.project, owned)    # for the other daemons' load lines
        except OSError:
            pass
        load = self._load.sample(owned)
        high = self._check_load(load)
        rec = memory.sample(status, self.mem_level, trees, {**load, "high": high} if high else load)
        rec["daemon"] = own_mb()                    # its own footprint, so a growing daemon shows
        self._check_budgets(trees)
        try:
            memory.store(self.cfg.state_dir, rec, self.cfg.memory_keep_hours)
        except OSError as exc:
            self.log.append("warning", note=f"memory sample not stored: {exc!r}")
        self._beat()
        if self.mem_level != was:
            self._memory_changed(was, rec, trees)

    def _check_load(self, load: dict | None) -> dict | None:
        """Awareness, not a limit. Under `load_warn_free_threads` free for `LOAD_SAMPLES`
        samples and `load_warn_seconds`: a `load_high` event (inbox only, no toast) carrying
        the inflated-timing caution, again every `load_tell_minutes` while it lasts. Only a
        running item whose own tree is a real share of the load (`load.own_share`) is
        messaged, once per stretch and never twice inside `load_tell_minutes`; load from
        outside (Defender, a browser) is logged, no item told. Returns the stretch
        (`{since, free}`) for the sample to carry, None when the box has room."""
        cfg, at = self.cfg, time.monotonic()
        short = load is not None and load_mod.free_threads(load) < cfg.load_warn_free_threads
        self._load_short = self._load_short + 1 if short else 0
        self._load_since = (self._load_since or at) if short else None
        if self._load_short < LOAD_SAMPLES or at - self._load_since < cfg.load_warn_seconds:
            self._load_high = None
            return None
        every = cfg.load_tell_minutes * 60
        if self._load_high is None:
            self._load_high = {"since": stamp(), "logged": None, "told": set()}
        high = self._load_high
        live = [i for i, run in self.runs.items() if run.rec.get("phase", "exec") == "exec" and not run.exited()]
        causes = [i for i in live if load_mod.own_share(load, i)]
        items = [i for i in causes if i not in high["told"]
                 and (i not in self.load_told or at - self.load_told[i] >= every)]
        high["told"].update(items)
        free = load_mod.free_threads(load)
        if items or high["logged"] is None or at - high["logged"] >= every:
            high["logged"] = at
            self.log.append("load_high", free=free, keep=cfg.load_warn_free_threads, items=items,
                            causes=causes, load=load, caution=LOAD_CAUTION)
        for item_id in items:
            text = LOAD_TELL.format(free=free, keep=f"{cfg.load_warn_free_threads:g}", load=load_mod.text(load))
            ev = self.log.append("tell", item=item_id, text=text, by="conductor")
            talk.post(self.cfg.control, item_id, ev.id, text, "conductor")
            self.load_told[item_id] = at
        return {"since": high["since"], "free": free}

    def _check_budgets(self, trees: dict) -> None:
        """An item with a memory budget (`memory_budget_gb` / `memory_gb`, kept on its run record)
        whose tree passes it: a `memory_budget` event and a tell, once until it falls back under
        `BUDGET_REARM` of it. Never a kill: the box's own levels keep their guard."""
        for item_id, run in self.runs.items():
            budget, t = run.rec.get("memory_budget_gb"), trees.get(item_id)
            if not budget or t is None or run.rec.get("phase", "exec") != "exec":
                continue
            used = memory.gb(t.private)
            if item_id in self.budget_told:
                if used < budget * BUDGET_REARM:
                    self.budget_told.pop(item_id)
                continue
            if used <= budget:
                continue
            self.budget_told[item_id] = used
            top = ", ".join(f"{k}×{c} {round(b / 2 ** 20)} MiB"
                            for k, (c, b) in sorted(t.kinds.items(), key=lambda kv: -kv[1][1])[:3])
            self.log.append("memory_budget", item=item_id, used=used, budget=budget, top=top)
            text = BUDGET_TELL.format(used=f"{used:g}", budget=f"{budget:g}", top=top)
            ev = self.log.append("tell", item=item_id, text=text, by="conductor")
            talk.post(self.cfg.control, item_id, ev.id, text, "conductor")

    def still_writing(self, item_id: str) -> bool:
        """Has a tool of this item written anything lately? From the samples, so a box with
        sampling off never says so."""
        _, at = self._writes.get(item_id, (0, None))
        window = max(WRITING_SAMPLES * self.cfg.memory_sample_seconds, WRITING_SECONDS)
        return at is not None and time.monotonic() - at <= window

    def _memory_changed(self, was: str, rec: dict, trees: dict) -> None:
        lv = self.mem_level
        action = {
            "ok": "launches and stages resume",
            "pressure": "no new launches or stages until it clears; running items told to cut parallelism",
            "critical": ("CRITICAL: no new launches or stages; running items told to drop to one process at a time. "
                         "Close what you can on the box (browsers, editors, other sessions); conductor kills nothing"),
        }[lv]
        skip = set().union(set(), *(procs.family(r.pid()) for r in [*self.runs.values(), *self.stages.values()]))
        pct = round(100 * rec["commit"] / rec["limit"]) if rec["limit"] else 0
        self.log.append("memory_critical" if lv == "critical" else "memory", level=lv, was=was,
                        commit=rec["commit"], limit=rec["limit"], percent=pct, free=rec["free"],
                        top=memory.top(rec), others=memory.others(skip), action=action,
                        **({"load": rec["load"]} if rec.get("load") else {}))
        for item_id, run in self.runs.items():
            if run.rec.get("phase", "exec") != "exec" or run.exited():
                continue
            if lv == self.mem_told.get(item_id, "ok"):
                continue                # told already (or, back at ok, never told)
            text = MEMORY_TELLS[lv].format(free=rec["free"], percent=pct)
            ev = self.log.append("tell", item=item_id, text=text, by="conductor")
            talk.post(self.cfg.control, item_id, ev.id, text, "conductor")
            self.mem_told[item_id] = lv
