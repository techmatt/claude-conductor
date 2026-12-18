"""The merge executor's prompt: settle a rebase's conflict in prose files, nothing else
(`docs/merge-conflicts.md`)."""

from __future__ import annotations

from . import preambles
from .config import Config




def build_merge_prompt(cfg: Config, item_id: str, run: dict, files: list[str], upstream: list[tuple[str, str]],
                       commit: str, body: str) -> str:
    repo = run["repo"]
    ups = "\n".join(f"- {sha[:10]} {subject}" for sha, subject in upstream) or "- (none listed)"
    return preambles.text("merge", project=cfg.project, item_id=item_id, cwd=run["worktree"], branch=run["branch"],
                        main=cfg.opts(repo).main, files="\n".join(f"- {f}" for f in files), upstream=ups,
                        commit=commit or "(unknown)", body=body.strip() + "\n")
