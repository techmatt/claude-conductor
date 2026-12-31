"""The line an accepted planner write ends with while questions wait for a ruling
(docs/questions.md, *On a write's receipt*): staging questions of a staged item or of one
running on their defaults, and design questions a running item holds for Matt. Each item is
named once to a planner session, again only when it asks something new or launches on its
defaults, so the MCP server keeps what it named in `.conductor/rulings_named.json`."""

from __future__ import annotations

import json
from contextlib import closing
from pathlib import Path

from . import config as config_mod
from . import inbox_questions, items, planner_items, questions, stale, state
from .events import EventLog
from .util import clock, write_text

WRITES = ("signal", "queue_item", "amend", "edit_state", "answer", "park")
KEEP_SESSIONS = 5


def named_file(control: Path) -> Path:
    return Path(control) / ".conductor" / "rulings_named.json"


def _named(control: Path) -> dict:
    """session → `<state> <item>` → the questions named."""
    try:
        data = json.loads(named_file(control).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _quoted(said: str, qs: list[tuple[int, str]]) -> bool:
    """Whether a write's own text already lists `qs`: an amendment's receipt, or the review after a `review:`."""
    return questions.open_summary(qs) in said or all(ln.strip() in said for ln in questions.default_lines(qs))


def waiting(cfg: config_mod.Config, log: EventLog, view: state.View, said: str = "") -> list[tuple]:
    """(key, questions, line, already quoted in `said`) per item whose questions a ruling can still reach."""
    def ref(item_id: str) -> str:
        """The item's number, or its whole id when another item shares the number."""
        num, known = item_id.split("/", 1)[-1].split("_", 1)[0], list(planner_items.located(cfg, view))
        return num if len({h for r in cfg.repos for h in items.ref_matches(num, r, known)}) == 1 else item_id

    out = []

    def staging(item_id: str, qs: list[tuple[int, str]], phase: str, how: str) -> None:
        out.append((f"{phase} {item_id}", [q for _, q in qs],
                    f'open staging questions: {item_id} ({len(qs)}, {how}) · read(what="item", name="{ref(item_id)}")',
                    _quoted(said, qs)))

    for item_id, rec in view.staged.items():
        if rec.get("phase") == "staged" and item_id not in view.running:
            ev, still, _ = questions.stage_status(log, item_id)
            if still:
                staging(item_id, still, "staged", f"staged {clock(ev.ts)}")
    live = [i for i, rec in view.running.items() if rec.get("phase", "exec") == "exec"]     # merging: too late
    for item_id in live:
        if got := inbox_questions.launch_defaults(log, item_id):
            staging(item_id, got[1], "running", "running on defaults")
    held: dict[str, list[questions.Question]] = {}
    for q in questions.scan(cfg.control):
        if q.design and q.is_open and q.item in live and not q.answer_path.exists():
            held.setdefault(q.item, []).append(q)
    for item_id, qs in held.items():
        read = f'read(what="question", name="{qs[0].id}")' if len(qs) == 1 else 'read(what="inbox")'
        out.append((f"design {item_id}", [q.id for q in qs],
                    f"open design questions: {item_id} ({len(qs)}, running on defaults) · {read}",
                    all(q.id in said for q in qs)))
    return out


def after_write(cfg: config_mod.Config, args: dict, said: str) -> str:
    """What to add to `said`, a write tool's answer: "" for a refused or waiting write, and
    with nothing new to name. The write has landed by now, so a failure here never fails it."""
    if not said.startswith("accepted"):
        return ""
    try:
        with closing(EventLog(cfg.events_db)) as log:
            found = waiting(cfg, log, state.scan(cfg, log), said)
        if not found:
            return ""
        named = _named(cfg.control)
        mine = named.pop(who := str(stale.number(args) or 0), {})
        new = [f for f in found if not set(f[1]) <= set(mine.get(f[0], []))]
        if not new:
            return ""
        for key, qs, _, _ in new:
            mine[key] = sorted({*mine.get(key, []), *qs})
        kept = list(named.items())[-(KEEP_SESSIONS - 1):]
        write_text(named_file(cfg.control), json.dumps(dict([*kept, (who, mine)]), ensure_ascii=False) + "\n")
        lines = [line for _, _, line, quoted in new if not quoted]
        return "\n" + "; ".join(lines) if lines else ""
    except Exception:
        return ""
