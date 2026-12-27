"""A held item that waits for another project's item (docs/held-items.md): `waits_for:
<project>/<repo>/<NNN_name>` in the front-matter of a `proposed/` item. When that item
finishes, however it ends, the held one is announced as ready to approve, once: a
`held_ready` event (which toasts), and a line in `status`, the inbox and the digest until it
is approved or cancelled. Nothing here approves it.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from . import config as config_mod
from . import items
from .config import Config
from .events import Event, EventLog
from .util import clock

CHECK_SECONDS = 30.0        # how often the daemon looks for an ended one; only a file test each


@dataclass
class Held:
    repo: str
    name: str
    path: Path
    waits_for: str

    @property
    def id(self) -> str:
        return f"{self.repo}/{self.name}"


def held(cfg: Config) -> list[Held]:
    """The valid held items that name another project's item."""
    return [Held(i.repo, i.name, i.path, i.waits_for) for i in items.proposed(cfg).values()
            if i.waits_for and not i.errors]


# ----------------------------------------------------------------- the other project
def project(cfg: Config, name: str) -> Config | None:
    """The project called `name`: this one, a control folder beside this one, else one the app
    remembers (elsewhere on disk). A folder whose config won't load is passed over."""
    if name == cfg.project:
        return cfg

    def among(folders) -> Config | None:
        for folder in folders:
            try:
                other = config_mod.load(Path(folder), claim=False)
            except Exception:               # noqa: BLE001 - another project's broken config is its own
                continue
            if other.project == name:
                return other
        return None

    from . import planner_read              # its Qt read of the app's list, only when needed
    return (among(p.parent for p in sorted(cfg.control.parent.glob(f"*/{config_mod.CONFIG_NAME}")))
            or among(planner_read.remembered()))


def _files(other: Config, repo: str) -> list[str]:
    """Every item name `other` holds for `repo`: held, queued, running or done."""
    names = {p.stem for d in ("queue", "running", "done") for p in items.item_files(other.path(d, repo))}
    return sorted(names | {i.name for i in items.proposed(other).values() if i.repo == repo})


def problem(cfg: Config, ref: str) -> str | None:
    """Why `ref` names no item, or None."""
    proj, repo, name = ref.split("/")
    other = project(cfg, proj)
    if other is None:
        return f"`waits_for`: no project {proj!r} (its conductor.toml `project`)"
    if repo not in other.repos:
        return f"`waits_for`: {proj} has no repo {repo!r}; its repos: {', '.join(other.repos)}"
    names = _files(other, repo)
    if name in names:
        return None
    num = name.split("_", 1)[0]
    near = [n for n in names if n.split("_", 1)[0] == num]
    return (f"`waits_for`: {proj}'s {repo} has no item {name!r}" + (f"; {num} there is {', '.join(near)}" if near else ""))


def ended(cfg: Config, ref: str) -> Event | None:
    """The `finish` of the item `ref` names, or None while it has not finished. The file in
    `done/` is looked for first: the other project's log is opened only once it is there."""
    proj, repo, name = ref.split("/")
    other = project(cfg, proj)
    if other is None or not other.path("done", repo, f"{name}.md").is_file():
        return None
    try:
        log = EventLog(other.events_db)
    except sqlite3.Error:
        return None                         # busy: the next look has it
    try:
        return log.last("finish", item=f"{repo}/{name}")
    except sqlite3.Error:
        return None
    finally:
        log.close()


# ----------------------------------------------------------------- what is announced
def announced(log: EventLog, h: Held) -> Event | None:
    """The `held_ready` that announced `h`, or None. A reorder changes only a held item's
    number, so it is known by the rest of its name; one approved or cancelled since is gone,
    and the same name held again is a new item."""
    slug, found = h.name.split("_", 1)[-1], None
    for e in log.query(kinds=["held_ready", "approve", "cancel"], repo=h.repo):
        if (e.item or "").rsplit("/", 1)[-1].split("_", 1)[-1] != slug:
            continue
        if e.kind != "held_ready":
            found = None
        elif e.detail.get("waits_for") == h.waits_for:
            found = e
    return found


def how(ev: Event) -> str:
    """`mathwarriors/app/045_x finished **red** 10:53am`, of a `held_ready`."""
    d = ev.detail
    return f"{d.get('waits_for')} finished **{d.get('status')}** {clock(d.get('finished') or ev.ts)}"


def lines(cfg: Config, log: EventLog, waiting: bool = False) -> list[str]:
    """A line for each held item now ready to approve, and each whose `waits_for` names
    nothing any more; with `waiting`, for those still waiting too."""
    out = []
    for h in held(cfg):
        if ev := announced(log, h):
            out.append(f"{h.id} is ready to approve: {how(ev)}. Check its prompt against that report, "
                       f"then `approve: {h.name}`")
        elif why := problem(cfg, h.waits_for):
            out.append(f"{h.id} waits for {h.waits_for}, which is gone ({why}): rewrite or drop its `waits_for`")
        elif waiting:
            out.append(f"{h.id} waits for {h.waits_for}")
    return out
