"""Kept reads: what an item leaves in its worktree's `out/keep/` (a farm's `games.jsonl`,
its specs, a readonly item's write-up) outlives the worktree, so the next item reads it
instead of farming it again.

When a worktree is discarded its `out/keep/` moves to `.conductor/kept/<repo>/<item>/`;
each repo keeps its newest `KEEP_ITEMS`, and any a report names for `CITED_DAYS`, at most
`KEEP_BYTES` in all, so disk doesn't grow. The preamble's tail names what is kept for the item's repo (`section`).
"""

from __future__ import annotations

import json
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

from . import git, preambles
from .config import Config
from .util import clock

KEEP_DIR = Path("out") / "keep"
KEEP_ITEMS = 3                   # newest items kept per repo
CITED_DAYS = 7                   # one a report names stays this long (as its session: `transcripts.KEEP_DAYS`)
KEEP_BYTES = 2_000_000_000       # and at most this much per repo; the newest always stays

SEEDS = Path("remote") / "seeds.jsonl"      # `farm-seeds`' ledger (`remote.client.note_seeds`)


def root(cfg: Config, repo: str) -> Path:
    return cfg.state_dir / "kept" / repo


def save(cfg: Config, repo: str, worktree: Path) -> Path | None:
    """Move `worktree/out/keep/` aside before the worktree goes; prune to the bounds.
    Where it went, or None (nothing to keep, or the move failed: never blocks a discard)."""
    src = Path(worktree) / KEEP_DIR
    try:
        if not src.is_dir() or not (entries := list(src.iterdir())):
            return None
        name = Path(worktree).name
        # `out/keep/<item>/` alone (mirroring `out/<item>/`) would land doubled, kept/<repo>/<item>/<item>/
        # where nobody finds it: its contents are the keep.
        if len(entries) == 1 and entries[0].is_dir() and entries[0].name == name:
            src = entries[0]
        dest = root(cfg, repo) / name
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))
        os.utime(dest)                       # its age is when it was kept
    except OSError:
        return None
    prune(cfg, repo)
    return dest


def where(cfg: Config, item, run: dict) -> Path:
    """Where an item's `out/keep/` ends up, named in its preamble so its report points there:
    the kept folder once its worktree goes, else the main checkout's `out/keep/` itself."""
    if wt := run.get("worktree"):
        return root(cfg, item.repo).resolve() / Path(wt).name
    return (cfg.repos[item.repo] / KEEP_DIR).resolve()


def no_results(cfg: Config, repo: str) -> bool:
    """The repo commits no results folder: its `results` is under `out/` or git-ignores,
    so working papers go in `out/keep/<item>/`."""
    rel = cfg.opts(repo).results
    return rel == KEEP_DIR.as_posix() or rel.startswith("out/") or git.ignores(cfg.repos[repo], f"{rel}/x")


def papers(cfg: Config, item, run: dict) -> Path:
    """Where a readonly item's `out/keep/<item>/` can be read once it ends: its report and
    carry lines name this, since a later item's worktree has no `out/keep/` of its own.
    A lone `<item>/` is unwrapped by `save`."""
    return where(cfg, item, run) if run.get("worktree") else where(cfg, item, run) / item.name


def listed(cfg: Config, repo: str) -> list[Path]:
    """The repo's kept folders, newest first."""
    base = root(cfg, repo)
    try:
        return sorted((p for p in base.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []


def size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def cited(cfg: Config, repo: str, name: str) -> bool:
    """Whether one of the repo's reports names `name`'s kept folder (`kept/<repo>/<name>`, or
    `out/keep/<name>`)."""
    marks = (f"kept/{repo}/{name}", f"out/keep/{name}")
    for p in cfg.path("reports").glob(f"{repo}__*.md"):
        try:
            text = p.read_text(encoding="utf-8", errors="replace").replace("\\", "/")
        except OSError:
            continue
        if not p.name.endswith((".prompt.md", ".steps.md")) and any(m in text for m in marks):
            return True
    return False


def prune(cfg: Config, repo: str) -> list[str]:
    """Drop all but the newest `KEEP_ITEMS` and those `cited` in the last `CITED_DAYS`, then the
    oldest past `KEEP_BYTES`; the names dropped."""
    dropped, total, cutoff = [], 0, time.time() - CITED_DAYS * 86400
    for i, p in enumerate(listed(cfg, repo)):
        total += size(p)
        past = i >= KEEP_ITEMS and not (p.stat().st_mtime > cutoff and cited(cfg, repo, p.name))
        if past or (i and total > KEEP_BYTES):
            total -= size(p)
            shutil.rmtree(p, ignore_errors=True)
            dropped.append(p.name)
    return dropped


def seeds(cfg: Config, repo: str) -> dict[str, list[str]] | None:
    """Item name → the seed ranges its `farm-seeds` runs spent (`first-last`, with args);
    None when the project never farmed (no ledger)."""
    out: dict[str, list[str]] = {}
    try:
        lines = (cfg.state_dir / SEEDS).read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for ln in lines:
        try:
            d = json.loads(ln)
            item_repo, _, name = str(d.get("item") or "").partition("/")
            if item_repo == repo and name:
                a, k = int(d["first"]), int(d["count"])
                args = " ".join(d.get("args") or [])
                cases = "cases " if d.get("range") == "cases" else ""   # a farm's range may be case indices
                out.setdefault(name, []).append(f"{cases}{a}-{a + k - 1}" + (f" ({args})" if args else ""))
        except (ValueError, KeyError, TypeError):
            continue
    return out


# A repo with no seed ledger gets no "take them in the repo's seed ledger" step. A ledger
# is a tracked `seeds.py` (its `--take`) or a file named for one.
LEDGER_GLOBS = (":(glob)**/seeds.py", ":(glob)**/*seed_ledger*", ":(glob)**/*seed-ledger*")


def seed_ledger(cfg: Config, repo: str) -> str | None:
    """The repo's seed ledger, as a path in its main checkout (the shortest found), or None
    when it has none, or git can't say."""
    try:
        found = [p for p in git.run(cfg.repos[repo], "ls-files", "-z", "--", *LEDGER_GLOBS).split("\0") if p]
    except (git.GitError, OSError, KeyError):
        return None
    return min(found, key=lambda p: (p.count("/"), len(p))) if found else None


def farms_cases(cfg: Config) -> bool:
    """`[remote] range = "cases"`: farmed ranges are case indices, so the preamble's
    calibration line names no seed ledger."""
    try:
        from . import remote             # optional (docs/remote-workers.md)
        return remote.farms_cases(cfg.control)
    except ImportError:
        return False


def section(cfg: Config, repo: str) -> str:
    """The prompt's *Kept reads* section for an item of `repo`, or nothing."""
    rows, spent = [], seeds(cfg, repo)
    for p in listed(cfg, repo)[:KEEP_ITEMS]:
        files = sorted(f.relative_to(p).as_posix() for f in p.rglob("*") if f.is_file())
        shown = ", ".join(files[:6]) + (f" and {len(files) - 6} more" if len(files) > 6 else "")
        when = clock(datetime.fromtimestamp(p.stat().st_mtime).astimezone())
        ranges = (spent or {}).get(p.name, [])
        what = "cases farmed" if ranges and all(x.startswith("cases ") for x in ranges) else "seeds spent"
        shown_ranges = [x.removeprefix("cases ") if what == "cases farmed" else x for x in ranges[-4:]]
        used = (f"; {what}: {', '.join(shown_ranges)}" + (f" and {len(ranges) - 4} more" if len(ranges) > 4 else "")
                if ranges else "; no seeds farmed" if spent is not None else "")
        rows.append(f"- `{p.resolve()}` ({p.name}, kept {when}): {shown}{used}")
    return preambles.text("kept_reads", lead="\n\n", trail="\n", rows="\n".join(rows)) if rows else ""
