"""Conductor's own prompts: numbered when run, not when written (CLAUDE.md, *Run next prompt*).

Planner sessions write `prompts/inbox/<YYYYMMDD-HHMMSS>-<project>-<slug>.md`; nothing
picks a number until a Claude Code session here runs one. Then this tool gives it the next
free number, moves it to `prompts/<NN>_<slug>.md` and appends the ledger's `start` line.

    uv run python tools/prompts.py list                  # waiting, oldest first; and any open start
    uv run python tools/prompts.py next [--anyway]       # claim the oldest
    uv run python tools/prompts.py run <slug|file> [--anyway]   # claim one by name, out of order
    uv run python tools/prompts.py done <NN_slug> <report path> | stopped
    uv run python tools/prompts.py migrate               # unrun numbered prompts back to the inbox

A claim prints `Running <NN_slug>` and the prompt's path. It refuses (exit 2) while the
ledger has a `start` with no `done`/`stopped` after it, naming that run and its start;
`--anyway` (Matt says it's stale) records `<time> stale <name> (run anyway)` and goes on.

`done` puts the session's own dollars on its line, `[$12.34, 2026-12-17]` (186): the Claude
Code transcript of `$CLAUDE_CODE_SESSION_ID` (and its subagents') from the run's `start`,
priced by `conductor.spend`; `[$?: <why>]` when it can't be read. `conductor stats` sums them.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from conductor import spend

ROOT = Path(__file__).resolve().parent.parent
STAMP = re.compile(r"^(\d{8}-\d{6})-([A-Za-z0-9_]+)-(.+)\.md$")
STAMPISH = re.compile(r"^\d{8}-\d{1,6}-(.+)$")
NUMBERED = re.compile(r"^(\d+)([a-z]*)_(.+)$")
LINE = re.compile(r"^(\S+) (start|done|stopped|stale) (\S+)")
START_AT = re.compile(r"\(at (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\)")
CLOSES = {"done", "stopped", "stale"}


@dataclass
class Waiting:
    path: Path
    written: datetime
    project: str
    slug: str

    def line(self) -> str:
        return f"{self.written:%Y-%m-%d} {clock(self.written)}  {self.project:<14} {self.slug}"


def clock(dt: datetime | None = None) -> str:
    dt = dt or datetime.now()
    return f"{dt.hour % 12 or 12}:{dt.minute:02d}{'am' if dt.hour < 12 else 'pm'}"


def slug_of(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower() or "prompt"


def inbox(root: Path) -> list[Waiting]:
    """Waiting prompts, oldest first (by the stamp in the name)."""
    out = []
    for p in (root / "prompts" / "inbox").glob("*.md"):
        if m := STAMP.match(p.name):
            out.append(Waiting(p, datetime.strptime(m[1], "%Y%m%d-%H%M%S"), m[2], slug_of(m[3])))
    return sorted(out, key=lambda w: (w.written, w.path.name))


def misnamed(root: Path) -> list[str]:
    """Inbox `.md` files `inbox` skips, each with the name it wants (stamped with its write
    time). 106: a prompt saved as `106_<slug>.md` sat unseen behind "Nothing waiting"."""
    out = []
    for p in sorted((root / "prompts" / "inbox").glob("*.md")):
        if STAMP.match(p.name):
            continue
        stamp = f"{datetime.fromtimestamp(p.stat().st_mtime):%Y%m%d-%H%M%S}"
        if s := STAMPISH.match(p.stem):  # a short stamp (118): keep its `<project>-<slug>`, not the stamp twice
            want = f"{stamp}-{s[1]}.md"
        else:
            m = NUMBERED.match(p.stem)
            slug = (m[3] if m else p.stem).replace("_", "-").strip("-") or "prompt"
            want = f"{stamp}-<project>-{slug}.md"
        out.append(f"Skipped, misnamed: inbox/{p.name} (rename it to {want} to queue it)")
    return out


def ledger(root: Path) -> list[tuple[str, str, str]]:
    """(time, word, name) per ledger line the tool reads."""
    try:
        text = (root / "prompts" / "ledger.md").read_text(encoding="utf-8")
    except OSError:
        return []
    return [(m[1], m[2], m[3]) for ln in text.splitlines() if (m := LINE.match(ln))]


def open_runs(root: Path) -> list[tuple[str, str]]:
    """(name, start time) of each run whose latest `start` has nothing closing it after."""
    state: dict[str, str | None] = {}
    for at, word, name in ledger(root):
        if word == "start":
            state[name] = at
        elif word in CLOSES:
            state[name] = None
    return [(n, at) for n, at in state.items() if at]


def append(root: Path, text: str) -> None:
    path = root / "prompts" / "ledger.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(f"{clock()} {text}\n")


def start_line(name: str) -> str:
    return f"start {name} (at {datetime.now():%Y-%m-%dT%H:%M:%S})"


def started(root: Path, name: str) -> datetime | None:
    """When `name`'s latest start was: its `(at …)` stamp, else its clock time today (a
    cleanup pass writes its own start line), else None."""
    try:
        lines = (root / "prompts" / "ledger.md").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for ln in reversed(lines):
        m = LINE.match(ln)
        if not m or m[2] != "start" or m[3] != name:
            continue
        if at := START_AT.search(ln):
            return datetime.fromisoformat(at[1])
        t = re.fullmatch(r"(\d{1,2}):(\d{2})(am|pm)", m[1])
        if t:
            h = int(t[1]) % 12 + (12 if t[3] == "pm" else 0)
            got = datetime.now().replace(hour=h, minute=int(t[2]), second=0, microsecond=0)
            return got if got <= datetime.now() else None
        return None
    return None


def session_cost(root: Path, name: str, env=os.environ, projects: Path | None = None) -> str:
    """The `done` line's `[$12.34, <date>]`, or `[$?: <why>]`."""
    sid = env.get("CLAUDE_CODE_SESSION_ID")
    if not sid:
        return "[$?: no CLAUDE_CODE_SESSION_ID: not run from a Claude Code session]"
    since = started(root, name)
    if since is None:
        return "[$?: no start time for it in the ledger]"
    projects = projects or Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    hits = sorted(projects.glob(f"*/{sid}.jsonl"))
    if not hits:
        return f"[$?: no transcript {sid}.jsonl under {projects}]"
    usd, unpriced = spend.transcript_cost(spend.transcript_files(hits[0]), since.astimezone())
    if unpriced:
        return f"[$?: no prices for {', '.join(unpriced)}; ${usd:.2f} priced]"
    return f"[${usd:.2f}, {datetime.now():%Y-%m-%d}]"


def next_number(root: Path) -> int:
    """One past the highest number in `prompts/` or the ledger (duplicates are history)."""
    names = [p.stem for p in (root / "prompts").glob("*.md")] + [n for _, _, n in ledger(root)]
    return 1 + max((int(m[1]) for n in names if (m := NUMBERED.match(n))), default=0)


def guard(root: Path, anyway: bool) -> str | None:
    """None to go on; else why not."""
    runs = open_runs(root)
    if not runs:
        return None
    if anyway:
        for name, _ in runs:
            append(root, f"stale {name} (run anyway)")
        return None
    return "; ".join(f"{n} started at {at} and has no done line" for n, at in runs) + \
        ". One prompt at a time: if it's stale, say 'run anyway'."


def claim(root: Path, w: Waiting) -> str:
    n = next_number(root)
    name = f"{n:02d}_{w.slug}"
    target = root / "prompts" / f"{name}.md"
    os.replace(w.path, target)
    append(root, start_line(name))
    return name


def find(root: Path, want: str) -> Waiting | Path | None:
    """An inbox prompt by slug, file name or stem; else an unrun numbered `prompts/` file."""
    key = Path(want).name.removesuffix(".md")
    for w in inbox(root):
        if key == w.path.stem or w.slug == slug_of(key):
            return w
    p = root / "prompts" / f"{key}.md"
    if NUMBERED.match(key) and p.is_file():
        return p
    hits = [q for q in (root / "prompts").glob("*.md") if (m := NUMBERED.match(q.stem)) and m[3] == key]
    return hits[0] if len(hits) == 1 else None


def migrate(root: Path) -> list[str]:
    """Numbered prompts with no ledger line go to the inbox, stamped with their write time."""
    named = {n for _, _, n in ledger(root)}
    moved = []
    for p in sorted((root / "prompts").glob("*.md")):
        m = NUMBERED.match(p.stem)
        if not m or p.stem in named or (root / "reports" / f"{p.stem}_report.md").exists():
            continue
        stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(p.stat().st_mtime))
        dest = root / "prompts" / "inbox" / f"{stamp}-conductor-{m[3].replace('_', '-')}.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(p, dest)
        moved.append(f"{p.name} -> inbox/{dest.name}")
    return moved


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    ap = argparse.ArgumentParser(prog="prompts.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    nx = sub.add_parser("next")
    nx.add_argument("--anyway", action="store_true")
    rn = sub.add_parser("run")
    rn.add_argument("name")
    rn.add_argument("--anyway", action="store_true")
    dn = sub.add_parser("done")
    dn.add_argument("name")
    dn.add_argument("report")
    sub.add_parser("migrate")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for name, at in open_runs(root):
            print(f"open: {name} (started {at}, no done line)")
        waiting = inbox(root)
        print("\n".join(w.line() for w in waiting) if waiting else "Nothing waiting in prompts/inbox/.")
        for line in misnamed(root):
            print(line)
        return 0
    if a.cmd == "done":
        cost = session_cost(root, a.name)
        append(root, f"stopped {a.name} {cost}" if a.report == "stopped" else f"done {a.name} → {a.report} {cost}")
        print(f"{a.name}: {cost}")
        return 0
    if a.cmd == "migrate":
        print("\n".join(migrate(root)) or "Nothing to migrate: every numbered prompt has a ledger line or a report.")
        return 0
    if (why := guard(root, a.anyway)) is not None:
        print(f"Refused: {why}")
        return 2
    if a.cmd == "next":
        waiting = inbox(root)
        if not waiting:
            print("\n".join(["Nothing waiting in prompts/inbox/.", *misnamed(root)]))
            return 1
        print("Waiting, oldest first:\n" + "\n".join("  " + w.line() for w in waiting))
        name = claim(root, waiting[0])
        left = len(waiting) - 1
    else:
        hit = find(root, a.name)
        if hit is None:
            print(f"No waiting or unrun prompt matches {a.name!r}.")
            return 1
        if isinstance(hit, Waiting):
            name = claim(root, hit)
        else:
            name = hit.stem
            append(root, start_line(name))
        left = len(inbox(root))
    print(f"Running {name}\n{root / 'prompts' / (name + '.md')}\n{left} more waiting")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
