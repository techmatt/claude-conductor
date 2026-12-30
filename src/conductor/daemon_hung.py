"""The hung-wait escalation: an executor stuck in a `wait` or `wait_for` call.

`wait_for` hands back by its minutes plus a grace period (`ask_server._supervised`), at most
~21 minutes, so a lead's wait call still open after `HUNG_WAIT_MINUTES` (`runlog.open_wait`,
from Claude Code's heartbeats in the run log) is hung, whatever it waits on. The daemon first
**nudges** it: a message, which ends a wait within seconds (`_supervised`) and leaves the server
and its tools alone. Still open `HUNG_NUDGE_MINUTES` later, it **interrupts** it: it stops the
item's conductor MCP server, which ends the open call at once
with `Error: Connection closed` in Claude Code (probed), so the executor gets its turn back
without conductor's tools for the rest of the run, and posts it a message saying so (the hooks
still deliver mail). If the same call is still open `HUNG_KILL_MINUTES`
later, it **kills** the executor, which finishes red at once instead of at max_hours. Each
step is a `hung_wait` event whose `action` is `nudge`, `interrupt` or `kill`.
"""

from __future__ import annotations

import time
from pathlib import Path

import psutil

from . import procs, runlog, talk

NUDGE_TEXT = ("Your `{tool}` call has been open {minutes} minutes, past any wait's cap, so conductor sent this to end it. "
              "Your tools still work. Check what you were waiting on with a short, bounded command, then wait again if "
              "it is still running.")
INTERRUPT_TEXT = ("Conductor ended your `{tool}` call: it had been open {minutes} minutes, past any wait's cap, so it "
                  "was hung (the \"Connection closed\" error). Conductor's MCP tools (progress, ask, wait_for, start) "
                  "are gone for the rest of this run. Check what you were waiting on with short, bounded commands, "
                  "finish the work if it is done, then commit and write your report as usual.")
HUNG_WAIT_MINUTES = 30
HUNG_NUDGE_MINUTES = 2          # a message ends a wait in ~10 s; the daemon looks once a minute
HUNG_KILL_MINUTES = 5
HUNG_EVERY = 60                 # seconds between looks at the running items' logs
SERVER_MODULE = "conductor.ask_server"


def mcp_servers(pid: int | None) -> list[int]:
    """The conductor MCP servers among an executor's processes (`-m conductor.ask_server`)."""
    out = []
    for p in sorted(procs.family(pid)):
        try:
            if SERVER_MODULE in psutil.Process(p).cmdline():
                out.append(p)
        except psutil.Error:
            continue
    return out


class HungMixin:
    def _init_hung(self) -> None:
        self._hung_at: float | None = None
        self._open_waits: dict[str, dict] = {}     # item → {id, since, nudged, interrupted}: monotonic times

    def check_hung_waits(self) -> None:
        if self._hung_at is not None and time.monotonic() - self._hung_at < HUNG_EVERY:
            return
        self._hung_at = time.monotonic()
        for item_id in set(self._open_waits) - set(self.runs):
            self._open_waits.pop(item_id)
        for item_id, run in list(self.runs.items()):
            rec = run.rec
            if rec.get("phase", "exec") != "exec" or run.exited() or not rec.get("log"):
                self._open_waits.pop(item_id, None)
                continue
            if not (call := runlog.open_wait(Path(rec["log"]))):
                self._open_waits.pop(item_id, None)
                continue
            seen = self._open_waits.get(item_id)
            if not seen or seen["id"] != call["id"]:
                seen = self._open_waits[item_id] = {"id": call["id"], "since": time.monotonic(),
                                                           "nudged": None, "interrupted": None}
            self._escalate(run, call, seen)

    def _escalate(self, run, call: dict, seen: dict) -> None:
        at = time.monotonic()
        minutes = round(max(call["seconds"], at - seen["since"]) / 60)
        tool = call["tool"].rsplit("__", 1)[-1]
        if seen["nudged"] is None:
            if minutes < HUNG_WAIT_MINUTES:
                return
            seen["nudged"] = at
            ev = self.log.append("hung_wait", item=run.item_id, action="nudge", tool=tool, minutes=minutes,
                                 note=f"`{tool}` open {minutes} min: sent a message to end the call")
            talk.post(self.cfg.control, run.item_id, ev.id, NUDGE_TEXT.format(tool=tool, minutes=minutes), "conductor")
        elif seen["interrupted"] is None:
            if at - seen["nudged"] < HUNG_NUDGE_MINUTES * 60:
                return
            seen["interrupted"] = at
            stopped = mcp_servers(run.pid())
            for pid in stopped:
                procs.kill_tree(pid)
            ev = self.log.append("hung_wait", item=run.item_id, action="interrupt", tool=tool, minutes=minutes,
                                 servers=stopped, note=(f"`{tool}` open {minutes} min: stopped its conductor MCP "
                                                        f"server ({len(stopped)} process(es)) to end the call"))
            talk.post(self.cfg.control, run.item_id, ev.id, INTERRUPT_TEXT.format(tool=tool, minutes=minutes),
                      "conductor")
        elif at - seen["interrupted"] >= HUNG_KILL_MINUTES * 60:
            pid = run.pid()
            procs.kill_tree(pid)
            why = f"hung in `{tool}` for {minutes} min; stopping its MCP server did not end the call"
            self.log.append("hung_wait", item=run.item_id, action="kill", tool=tool, minutes=minutes, note=why)
            self.log.append("kill", item=run.item_id, pid=pid, reason=why)
            self._open_waits.pop(run.item_id, None)
            run.rec["killed_why"] = f"killed: {why}"
            self.finish(run, killed=True)
