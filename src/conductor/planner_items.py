"""The planner's reads of an item (172, docs/mcp.md): `progress` (its last notes in full, with
their reply tags), `item` (its front-matter, prompt, amendments and staging questions) and
`file` (any tracked control file). Before 172 only the newest note showed, an item's prompt
couldn't be read, and helium-hustle paged balance-study.md through failing edits."""

from __future__ import annotations

from pathlib import Path

from . import config as config_mod
from . import git, items, questions, state
from .events import EventLog
from .inbox import outline_line, progress_line, reply_to
from .planner_read import IMAGES, doc_read, paged
from .util import FrontMatterError, clock, read_text, split_front_matter

NOTES = 10                  # progress notes a `progress` read returns, newest last


def _pick(ref: str, repos: list[str], known: list[str], what: str) -> tuple[str | None, str]:
    """The one item id `ref` names among `known`, or (None, why not)."""
    ref = ref.strip()
    if not ref:
        return None, "name the item: `NNN`, `NNN_name` or `repo/NNN_name`"
    in_repos = [ref.split("/", 1)[0]] if "/" in ref else repos
    hits = sorted({h for r in in_repos for h in items.ref_matches(ref, r, known)})
    if len(hits) == 1:
        return hits[0], ""
    return None, (f"{ref!r} names several: {', '.join(hits)}" if hits else f"no {what} {ref!r}")


def progress(cfg: config_mod.Config, name: str, part: int, again: str) -> tuple[str, bool]:
    """The item's last `NOTES` progress notes, oldest first, each whole with its reply tag and
    figures; an outline-only update as its outline line."""
    log = EventLog(cfg.events_db)
    try:
        known = [r[0] for r in log.conn.execute(
            "SELECT DISTINCT item FROM events WHERE kind = 'progress' AND item IS NOT NULL")]
        item_id, why = _pick(name, list(cfg.repos), known, "item with progress notes")
        if item_id is None:
            return why, True
        evs = log.query(item=item_id, kinds=["progress"])
    finally:
        log.close()
    shown = evs[-NOTES:]
    head = f"{item_id}: progress, {'the last ' + str(len(shown)) + ' of ' if len(evs) > len(shown) else ''}{len(evs)}"
    lines = [f"- #{e.id} {clock(e.ts)}{reply_to(e)}: "
             + (progress_line(e) if e.detail.get("note") else outline_line(e)) for e in shown]
    return paged("\n".join([head, *lines]), part, again), False


def _located(cfg: config_mod.Config, view: state.View) -> dict[str, tuple[str, Path]]:
    """Every item conductor holds a file of: id → (state, file), the latest state winning."""
    out: dict[str, tuple[str, Path]] = {}
    for p in items.item_files(cfg.path("proposed")):
        if repo := items.front_repo(p):
            out[f"{repo}/{p.stem}"] = ("proposed (not approved)", p)
    for repo in cfg.repos:
        for p in items.item_files(cfg.path("done", repo)):
            ev = view.finishes.get(f"{repo}/{p.stem}")
            out[f"{repo}/{p.stem}"] = (f"finished {ev.detail.get('status')} {clock(ev.ts)}" if ev else "finished", p)
        for it in view.queued.get(repo, []):
            out[it.id] = ("staged" if it.id in view.staged else "queued", it.path)
        for p in items.item_files(cfg.path("running", repo)):
            rec = view.running.get(f"{repo}/{p.stem}") or {}
            out[f"{repo}/{p.stem}"] = (("merging" if rec.get("phase") == "merge" else "running")
                                       + (f" since {clock(rec['started'])}" if rec.get("started") else ""), p)
    return out


def item(cfg: config_mod.Config, name: str, section: str, part: int, again: str,
         match: str = "") -> tuple[str, bool]:
    """A queued, staged, running or finished item as conductor holds it: its front-matter and
    prompt, then the amendments it was sent and its stage's questions with their defaults."""
    log = EventLog(cfg.events_db)
    try:
        view = state.scan(cfg, log)
        found = _located(cfg, view)
        item_id, why = _pick(name, list(cfg.repos), list(found), "queued, staged, running or finished item")
        if item_id is None:
            return why, True
        amends = log.query(item=item_id, kinds=["amended"])
        staged = log.last("staged", item=item_id)
    finally:
        log.close()
    where, path = found[item_id]
    try:
        meta, body = split_front_matter(read_text(path))
    except (OSError, UnicodeDecodeError, FrontMatterError) as exc:
        return f"{item_id}'s file {cfg.rel(path)} doesn't read ({exc})", True
    front = "\n".join(f"{k}: {v}" for k, v in (meta or {}).items()) or "(none)"
    text = body.strip() or (f"(no body: the `{meta['template']}` template's text is conductor's)"
                            if (meta or {}).get("template") else "(empty)")
    out = [f"# {item_id}: {where} ({cfg.rel(path)})", "", "## Front-matter", front, "", "## Prompt", text]
    if amends:
        out += ["", "## Amendments", *(f"- #{e.id} {clock(e.ts)} by {e.detail.get('by')}, while "
                                        f"{e.detail.get('state')}: {e.detail.get('text')}" for e in amends)]
    if staged and (qs := staged.detail.get("questions")):
        out += ["", f"## Staging questions (staged {clock(staged.ts)}; an amendment answers them)",
                *questions.default_lines(qs, "")]
    elif not amends:
        out += ["", "(no amendments, no staging questions)"]
    return doc_read("\n".join(out), f"{item_id}.md", section, part, again, match)


def control_file(cfg: config_mod.Config, name: str, section: str, part: int, again: str,
                 match: str = "") -> tuple[str, bool]:
    """A tracked text file of the control folder (what `edit_state` can write), as `repo` reads
    a file: header-first when a long Markdown page, `section` and `match` as anywhere."""
    rel = name.replace("\\", "/").strip().strip("/")
    tracked = set(git.ls_files(cfg.control))
    if rel not in tracked:
        listed = ", ".join(sorted(t for t in tracked if t.endswith((".md", ".toml"))))
        return f"{rel!r} is not a tracked control file; tracked: {listed or 'none'}", True
    if rel.lower().endswith(IMAGES):
        return f"{rel} is an image: the planner looks at it itself, over the file bridge", True
    try:
        text = read_text(cfg.control / rel)
    except (OSError, UnicodeDecodeError) as exc:
        return f"{rel} doesn't read as text ({exc})", True
    return doc_read(text, rel, section, part, again, match)
