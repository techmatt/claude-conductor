"""Matt's pictures for executors (docs/images.md).

The planner saves an image Matt pasted into its chat to the control folder's `images/`
(over the file bridge: the folder ignores itself, as `receipts/` does). A queue item's or an
amendment's `images:` names them; at launch (or, for a running item, when the amendment
arrives) conductor copies each into the item's worktree under its repo's `images` folder
(`references/feedback` by default), so the executor opens the real picture and its commit
keeps it in the repo.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from .util import write_text

DIR = "images"


def ensure(control: Path) -> Path:
    """`images/`, ignoring itself; made at daemon start so the bridge can write into it."""
    root = Path(control) / DIR
    root.mkdir(parents=True, exist_ok=True)
    if not (root / ".gitignore").is_file():
        write_text(root / ".gitignore", "*\n")
    return root


def missing(control: Path, names: list[str]) -> list[str]:
    return [n for n in names if not (Path(control) / DIR / n).is_file()]


def place(control: Path, cwd: Path, folder: str, names: list[str]) -> tuple[list[str], list[str]]:
    """Copy each of `names` from `images/` to `cwd/<folder>/`: (the repo-relative paths placed,
    the names not found). A copy already there with the same bytes is left alone."""
    placed, gone = [], []
    for name in names:
        src, dest = Path(control) / DIR / name, Path(cwd) / folder / name
        if not src.is_file():
            gone.append(name)
            continue
        if not (dest.is_file() and dest.read_bytes() == src.read_bytes()):
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
        placed.append(f"{folder}/{name}")
    return placed, gone


def listing(rels: list[str]) -> str:
    return "\n".join(f"- `{r}`" for r in rels)
