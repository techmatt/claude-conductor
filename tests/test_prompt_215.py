"""Prompt 215: a finished item's Claude Code transcript goes a week after its finish, once its
run log is stored, unless something may still resume it; other sessions are never touched."""

import os
import time
from datetime import timedelta
from pathlib import Path

import pytest

from conductor import disk, resume, transcripts
from conductor.util import now


def session(folder: str, sid: str, age_days: float) -> Path:
    path = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" / folder / f"{sid}.jsonl"
    side = path.with_suffix("") / "subagents"
    side.mkdir(parents=True)
    (side / "agent-1.jsonl").write_bytes(b"s" * 500)
    path.write_bytes(b"x" * 1000)
    t = time.time() - age_days * 86400
    os.utime(path, (t, t))
    return path


def finished(env, name: str, age_days: float, log: bool = True, stage: str = "") -> Path:
    ts = (now() - timedelta(days=age_days)).isoformat()
    if stage:
        env.d.log.append("stage", item=f"code/{name}", repo="code", happened=ts, session_id=stage)
    for kind in ("start", "finish"):
        env.d.log.append(kind, item=f"code/{name}", repo="code", happened=ts, status="done", session_id=f"sid-{name}")
    if log:
        p = env.cfg.report_path("code", name).with_suffix(".log")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.with_name(p.name + ".gz").write_bytes(b"gz")
    return session(f"wt-{name}", f"sid-{name}", age_days)


def test_an_old_items_transcript_goes_and_a_recent_ones_stays(env):
    old, recent = finished(env, "001_old", 8, stage="sid-stage"), finished(env, "002_recent", 6)
    stage = session("wt-001_old", "sid-stage", 8)
    mine = session("wt-002_recent", "matts-own", 60)         # not conductor's: never, whatever its age
    dry = transcripts.prune(env.cfg, env.d.log, set(), dry=True)
    assert dry["removed"] == 2 and old.exists()
    [row] = [r for r in disk.sweep(env.cfg, env.d.log, set()) if r["what"] == "transcripts"]
    assert (row["removed"], row["bytes"], row["kept"]) == (2, 3000, 1)
    assert not old.parent.exists() and not stage.exists()
    assert recent.exists() and mine.exists() and mine.with_suffix("").is_dir()
    assert resume.session_file("sid-002_recent") == recent    # `ask X` still finds it
    ev = env.d.log.last("pruned")
    assert ev.detail["what"] == "transcripts" and ev.detail["removed"] == 2
    disk.sweep(env.cfg, env.d.log, set())
    assert env.d.log.last("pruned").id == ev.id               # nothing more to say


def test_a_folder_holding_anything_else_stays(env):
    old = finished(env, "001_old", 8)
    (old.parent / "memory").mkdir()
    (old.parent / "memory" / "a.md").write_text("note\n", encoding="utf-8")
    transcripts.prune(env.cfg, env.d.log, set())
    assert not old.exists() and (old.parent / "memory" / "a.md").exists()


@pytest.mark.parametrize("why", ["no run log", "kept worktree", "resume queued", "live", "started again", "reopened"])
def test_what_may_still_be_wanted_stays(env, why):
    old = finished(env, "001_old", 8, log=why != "no run log")
    live = {"code/001_old"} if why == "live" else set()
    if why == "kept worktree":
        env.worktree("001_old").mkdir(parents=True)
    elif why == "resume queued":
        q = env.control / "proposed" / "code" / "003_ask.md"
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text("---\nrepo: code\nresume: code/001_old   # why\n---\nWhy?\n", encoding="utf-8")
    elif why == "started again":
        env.d.log.append("start", item="code/001_old", repo="code", session_id="sid-001_old")
    elif why == "reopened":
        os.utime(old)
    assert transcripts.prune(env.cfg, env.d.log, live)["removed"] == 0 and old.exists()
