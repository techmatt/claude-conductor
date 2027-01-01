"""What an executor's session has launched, for `wait_for` (`ask_server.py`): subagents, from
which a wait knows whether the one it names is running or has finished, and background shell
commands, from which it knows whether anything may yet write a missing log.

Records go to `.conductor/touch/<item>.launches.jsonl`, finishes to `<item>.subagents.jsonl`
(`talk.note_subagent`). Two hooks record each subagent's run, and the larger count is the
truth: `PostToolUse` on `Agent` and `SendMessage` is in before the lead's next call but misses
a queued message's resume and a Workflow's agents; `SubagentStart` has them all, a moment
late. Claude Code 2.1.358, probed: a resume keeps the agent's id and fires `SubagentStart`
again, every run ends in one `SubagentStop`, and `TaskStop` fires none (so `note` writes it)."""

from __future__ import annotations

import json
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import talk

SHELLS = ("Bash", "PowerShell")
# A shell call that returned with its work still running, without `run_in_background`.
DETACHES = re.compile(r"\bStart-(?:Process|Job)\b|\bnohup\b|(?<!&)&\s*(?:$|[\n)])")
CMD_CHARS = 8000


def record_file(control: Path, item: str) -> Path:
    done = talk.subagent_file(control, item)
    return done.with_name(done.name.replace(".subagents.", ".launches."))


def _add(control: Path, item: str, rec: dict) -> None:
    path = record_file(control, item)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"at": time.time(), **rec}) + "\n")


def note_start(control: Path, item: str, event: dict) -> None:
    """The SubagentStart hook."""
    _add(control, item, {"kind": "start", "agent_id": event.get("agent_id")})


def note(control: Path, item: str, event: dict) -> None:
    """A tool call that returned (the PostToolUse hook, the lead's or a helper's)."""
    tool, given, got = event.get("tool_name"), event.get("tool_input"), event.get("tool_response")
    if isinstance(got, str):
        try:
            got = json.loads(got)
        except ValueError:
            got = None
    given, got = given if isinstance(given, dict) else {}, got if isinstance(got, dict) else {}
    if tool in ("Agent", "Task") and got.get("status") == "async_launched" and got.get("agentId"):
        _add(control, item, {"kind": "launch", "agent_id": got["agentId"]})
    elif tool == "SendMessage" and got.get("resumedAgentId"):
        _add(control, item, {"kind": "launch", "agent_id": got["resumedAgentId"]})
    elif tool == "Workflow":
        _add(control, item, {"kind": "workflow"})
    elif tool == "TaskStop" and got.get("task_type") == "local_agent" and got.get("task_id"):
        if got["task_id"] in agents(control, item).running:
            talk.note_subagent(control, item, {"agent_id": got["task_id"], "agent_type": "stopped"})
    elif tool in SHELLS and isinstance(cmd := given.get("command"), str) and (
            given.get("run_in_background") or got.get("backgroundTaskId") or DETACHES.search(cmd)):
        _add(control, item, {"kind": "shell", "command": cmd[:CMD_CHARS]})


def _records(control: Path, item: str) -> list[dict]:
    try:
        lines = record_file(control, item).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for ln in lines:
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


@dataclass
class Agents:
    running: set[str] = field(default_factory=set)
    last: dict[str, dict] = field(default_factory=dict)     # id → its last finish, for those not running
    finishes: Counter = field(default_factory=Counter)      # id → how many times it finished
    workflow: bool = False      # one was launched: its agents come and go, and its end is not recorded


def agents(control: Path, item: str) -> Agents:
    """Where each subagent of the item stands. One cut off with its session never finishes
    here, so it counts as running: a wait on it lasts its minutes."""
    recs, out = _records(control, item), Agents()
    runs = {k: Counter(r.get("agent_id") for r in recs if r.get("kind") == k) for k in ("launch", "start")}
    for rec in talk.subagents_done(control, item):
        if aid := rec.get("agent_id"):
            out.finishes[aid] += 1
            out.last[aid] = rec
    for aid in {*runs["launch"], *runs["start"]} - {None}:
        if max(runs["launch"][aid], runs["start"][aid]) > out.finishes[aid]:
            out.running.add(aid)
            out.last.pop(aid, None)
    out.workflow = any(r.get("kind") == "workflow" for r in recs)
    return out


def shells(control: Path, item: str, since: float = 0.0) -> list[str]:
    """The background shell commands launched after `since`."""
    return [r.get("command") or "" for r in _records(control, item)
            if r.get("kind") == "shell" and (r.get("at") or 0) > since]


def names(command: str, log: Path) -> bool:
    """May `command` write `log`: it names the file, or its folder with the name in a variable."""
    return log.name in command or ("$" in command and log.parent.name in command)


def writes(command: str, log: Path) -> bool:
    """Does `command` send output to `log` by name: a redirect or `tee`, not a read of it?"""
    return bool(re.search(r"(?:>|\btee\b(?:\s+-a)?)\s*[\"']?[^\s\"'|;&]*" + re.escape(log.name), command))
