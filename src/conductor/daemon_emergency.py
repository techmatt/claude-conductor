"""Emergency response (169, docs/emergency.md): before an item-level red holds its repo's
queue, conductor queues an `E<n>_emergency` item (`template: emergency`) that starts at once,
ahead of the queue, like a watch. Its repo waits on it (a wait, not a hold: no `hold` event,
no toast). Its report's `resolve:` line is the verdict conductor carries out:

- `land`: the red item's kept branch lands as `land:` lands it; the hold clears when it does.
- `release`: the hold clears and the item stays red for review; only with items queued behind
  it (active mode), none of them `depends_on` it.
- `hold`, no verdict, a red or killed response: the repo holds as before, the diagnosis in
  the hold's reason and the inbox.

One attempt per red, capped at `emergency_minutes`; `[defaults] emergency_response = false`
turns it off. A toast says either way (`emergency` events: `notify.py`)."""

from __future__ import annotations

import re
from pathlib import Path

from . import items, runlog, state
from .daemon_api import api_only
from .util import write_text

EMERGENCY = "emergency"
EMERGENCY_FRONT = ("---\nrepo: {repo}\nreadonly: true\ntemplate: emergency\nmax_hours: {hours:g}\n"
                   "after_red: continue\nstage: false\n---\n")
EMERGENCY_BODY = "{facts}\n"        # tests add FAKE lines here
VERDICTS = ("land", "release", "hold")
VERDICT_RE = re.compile(r"^[*`\s]*(land|release|hold)\b[*`]*[\s;,:.\-–—]*(.*)$", re.IGNORECASE | re.DOTALL)
MACHINE = ("interrupted", "launch failed")      # reds of the box, not the item: no emergency response


def machine_level(reasons: list[str]) -> bool:
    """A red of the machine or the API (a restart cut it off, the launch failed, memory, the
    API): nothing an emergency response could resolve."""
    rs = [str(r) for r in reasons or []]
    return api_only(rs) or any(r.startswith(MACHINE) or "memory" in r.lower() for r in rs)


def verdict(value: str | None) -> tuple[str | None, str]:
    """(`land` | `release` | `hold` | None, the rest of the line)."""
    m = VERDICT_RE.match(value or "")
    return (m.group(1).lower(), m.group(2).strip()) if m else (None, (value or "").strip())


def emergency_name(view: state.View, repo: str) -> str:
    """The repo's next `E<n>_emergency`: a series of its own, never a queue number."""
    nums = [int(m.group(1)) for i in view.known() if i.startswith(repo + "/")
            and (m := items.EMERGENCY_RE.match(i.split("/", 1)[1]))]
    return f"E{max([0, *nums]) + 1}_emergency"


class EmergencyMixin:
    def _launch_emergency(self, rec: dict, after_red: str) -> str | None:
        """Queue an emergency response for the red `rec` is concluding, or None: switched off,
        a red that holds nothing, a looker's own, or one of the machine's."""
        cfg, out = self.cfg, rec["outcome"]
        if (not cfg.emergency_response or after_red != "stop" or rec.get("template") in items.LOOKERS
                or out.get("launch_failed") or machine_level(out["reasons"]) or self.mem_level == "critical"):
            return None
        repo, item_id = rec["repo"], rec["item"]
        view = state.scan(cfg, self.log)
        behind = [i.id for i in view.queued.get(repo, []) if i.template not in items.LOOKERS]
        mode = "active" if behind else "cautious"
        name = emergency_name(view, repo)
        path = cfg.path("queue", repo, f"{name}.md")
        write_text(path, EMERGENCY_FRONT.format(repo=repo, hours=cfg.emergency_minutes / 60)
                   + EMERGENCY_BODY.format(facts=self._emergency_facts(rec, mode, behind)))
        er = f"{repo}/{name}"
        self.log.append("emergency", item=item_id, er=er, state="queued", mode=mode, behind=behind,
                        paths=[cfg.rel(path)], by="conductor")
        return er

    def _emergency_facts(self, rec: dict, mode: str, behind: list[str]) -> str:
        cfg, out, repo = self.cfg, rec["outcome"], rec["repo"]
        short = [b.split("/", 1)[1] for b in behind]
        lines = [f"Mode: **{mode}**: " + (f"queued behind it in `{repo}`: {', '.join(short)}." if behind
                                         else f"nothing is queued behind it in `{repo}`."),
                 f"Red item: {rec['item']}, red because: {'; '.join(out['reasons']) or 'its report says red'}."]
        if note := out.get("status_note"):
            lines.append(f"Its status line went on: {note}")
        log = Path(rec["log"])
        lines += [f"- Its prompt: {cfg.path('done', repo, rec['name'] + '.md')}",
                  f"- Its report: {rec['report']}",
                  f"- Its run log: {runlog.steps_path(log)} (the steps), {log} (or `{log.name}.gz`)"]
        if rec.get("branch") and rec.get("worktree") and not rec.get("readonly"):
            lines.append(f"- Its kept branch: `{rec['branch']}`, worktree {rec['worktree']}")
        else:
            lines.append("- No kept branch: nothing to land (a readonly item, or none was kept)")
        if rec.get("depends_on"):
            lines.append(f"- It depended on: {', '.join(rec['depends_on'])}")
        return "\n".join(lines)

    def _emergency_verdict(self, rec: dict) -> None:
        """A finished emergency response: carry out its `resolve:` line (docstring above)."""
        er, repo, out = rec["item"], rec["repo"], rec["outcome"]
        queued = next((e for e in reversed(self.log.query(kinds=[EMERGENCY], repo=repo))
                       if e.detail.get("er") == er and e.detail.get("state") == "queued"), None)
        if queued is None:
            return
        red_item, rel = queued.item, self.cfg.rel(Path(rec["report"]))
        view = state.scan(self.cfg, self.log)
        if (red := view.red_hold.get(repo)) is None or red.item != red_item:
            self.log.append(EMERGENCY, item=red_item, er=er, state="moot", paths=[rel],
                            note="its red no longer held the queue (cleared or landed meanwhile)")
            return
        verb, why = verdict(out.get("resolve"))

        def held(diagnosis: str) -> None:
            self.log.append(EMERGENCY, item=red_item, er=er, state="held", paths=[rel], diagnosis=diagnosis)

        if out["status"] == "red":
            return held(f"{er} went red ({'; '.join(out['reasons'])})")
        if verb is None:
            return held(f"{er} gave no `resolve:` verdict" + (f" ({why})" if why else ""))
        if verb == "hold":
            return held(why or f"{er} held it, giving no reason")
        if verb == "release":
            behind = [i for i in view.queued.get(repo, []) if i.template not in items.LOOKERS]
            known = view.known()
            deps = [i.id for i in behind if any(items.resolve_ref(r, repo, known) == red_item for r in i.depends_on)]
            if not behind:
                return held(f"release refused: nothing is queued behind {red_item}; its finding: {why}")
            if deps:
                return held(f"release refused: {', '.join(deps)} depend{'s' if len(deps) == 1 else ''} on "
                            f"{red_item}; its finding: {why}")
            self.log.append("clear", repo=repo, paths=[rel], by="conductor",
                            note=f"{er} released the queue; {red_item} stays red for review: {why}")
            self.log.append(EMERGENCY, item=red_item, er=er, state="released", paths=[rel], diagnosis=why)
            return
        try:
            self._land(red_item, rel)
        except ValueError as exc:
            return held(f"{exc}; its finding: {why}")
        run = self.landings[red_item]
        run.rec["emergency"] = er
        self._save(run)
        self.log.append(EMERGENCY, item=red_item, er=er, state="landing", paths=[rel], diagnosis=why)

    def _emergency_landed(self, rec: dict, sha: str | None) -> None:
        if er := rec.get("emergency"):
            self.log.append(EMERGENCY, item=rec["item"], er=er, state="landed", sha=sha,
                            diagnosis=f"landed on main as {(sha or '')[:10]}")

    def _emergency_land_failed(self, rec: dict, reason: str) -> None:
        if er := rec.get("emergency"):
            self.log.append(EMERGENCY, item=rec["item"], er=er, state="held",
                            diagnosis=f"its land failed: {reason}")
