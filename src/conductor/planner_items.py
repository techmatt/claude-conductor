"""The planner's reads of an item (docs/mcp.md): `progress` (its last notes in full, with
their reply tags), `item` (its front-matter, prompt, amendments and staging questions),
`file` (any tracked control file), `data` (a `[data]` file outside git), `picks` (a saved picker, compact) and `kept`
(an item's kept text files, docs/read-picks.md)."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import config as config_mod
from . import git, items, kept, on_pick, picks, questions, spend, state
from .events import EventLog
from .inbox import outline_line, progress_line, reply_to
from .planner_match import _squash
from .planner_read import IMAGES, disk_file, doc_read, paged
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


def located(cfg: config_mod.Config, view: state.View) -> dict[str, tuple[str, Path]]:
    """Every item conductor holds a file of: id → (state, file), the latest state winning."""
    out: dict[str, tuple[str, Path]] = {}
    for i, it in items.proposed(cfg).items():
        out[i] = ("proposed (not approved)", it.path)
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
        found = located(cfg, view)
        item_id, why = _pick(name, list(cfg.repos), list(found), "held, queued, staged, running or finished item")
        if item_id is None:
            return why, True
        amends = log.query(item=item_id, kinds=["amended"])
        staged = log.last("staged", item=item_id)
        answered = questions.stage_status(log, item_id)[2]
        cost = spend.cost_line(log, item_id) if found[item_id][0].startswith("finished") else ""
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
    out = [f"# {item_id}: {where} ({cfg.rel(path)})", *([cost] if cost else []), "", "## Front-matter", front, "", "## Prompt", text]
    if amends:
        out += ["", "## Amendments", *(f"- #{e.id} {clock(e.ts)} by {e.detail.get('by')}, while "
                                        f"{e.detail.get('state')}: {e.detail.get('text')}" for e in amends)]
    if staged and (qs := questions.asked(staged.detail)):
        out +=["", f"## Staging questions (staged {clock(staged.ts)}; an amendment answers those its "
                    "`answers` names)",
                *(ln + (f" — answered by #{answered[i].id}" if i in answered else "")
                  for i, ln in zip(range(1, len(qs) + 1), questions.default_lines(list(enumerate(qs, 1)), "")))]
    elif not amends:
        out += ["", "(no amendments, no staging questions)"]
    return doc_read("\n".join(out), f"{item_id}.md", section, part, again, match)


def picks_read(cfg: config_mod.Config, name: str, fields: str, section: str, part: int,
               again: str) -> tuple[str, bool]:
    """A saved picker, compact (its JSON runs to several lines a row): a head
    line, then a line a row with a pick (`id: key, key · note`, `(keeps current)` where he chose
    the first option, `(default)` where it was left as it started, `(default dropped)` for a many
    row emptied), a one row with no choice as *not answered* (its own line with a note, else all
    on one), the many rows with nothing picked on one line, then its `on_pick` output. `fields="files"` adds each key's file; `section="json"`
    is the saved file with files."""
    path = cfg.path("picks", f"{Path(name).name}.choices.json")
    if not name or not path.is_file():
        saved = ", ".join(p.name.removesuffix(".choices.json") for p in cfg.path("picks").glob("*.choices.json"))
        return f"no saved choices {name!r}; saved: {saved or 'none'}", True
    try:
        data = json.loads(read_text(path))
        ok = isinstance(data, dict) and isinstance(data.get("rows"), list)
    except ValueError:
        data, ok = None, False
    if ok:
        data = picks.with_files(cfg, data)      # each chosen key's file
    if not ok or section.strip().lower() in ("json", "all", "full"):
        return paged(json.dumps(data, indent=1, ensure_ascii=False) if ok else read_text(path), part, again), False
    want_files = "file" in fields.lower()
    rows, empty, blank, picked, with_pick = [], [], [], 0, 0
    for r in (r for r in data["rows"] if isinstance(r, dict)):
        many = isinstance(r.get("keys"), list)
        if not many and r.get("answered") is False:
            if said := str(r.get("note") or "").strip().replace("\n", "\n  "):
                rows.append(f"{r.get('id')}: not answered · {said}")
            else:
                blank.append(str(r.get("id")))
            continue
        keys = [str(k) for k in (r.get("keys") or [])] if many else [str(r.get("key"))]
        files = (r.get("files") or []) if many else [r.get("file")]
        note = str(r.get("note") or "").strip()
        if not keys and not r.get("changed") and not note:
            empty.append(str(r.get("id")))
            continue
        picked += len(keys)
        with_pick += bool(keys)
        shown = [f"{k} ({f})" if want_files and isinstance(f, str) and f else k
                 for k, f in zip(keys, [*files, *[None] * len(keys)])]
        line = f"{r.get('id')}: {', '.join(shown) or 'none'}"
        if not r.get("changed"):
            line += " (keeps current)" if r.get("answered") else " (default)"
        elif not keys:
            line += " (default dropped)"
        if note:
            line += " · " + note.replace("\n", "\n  ")
        rows.append(line)
    head = (f"{data.get('name')}: \"{data.get('title', '')}\" · saved {clock(data['saved_at']) if data.get('saved_at') else '?'}"
            f" · {picked} pick{'s' * (picked != 1)} in {with_pick} of {len(data['rows'])} rows, "
            f"{data.get('changed')} changed, {data.get('notes')} notes")
    tail = [] if want_files else ["(each pick's file: fields=\"files\"; the saved file: section=\"json\")"]
    out = [head, f"manifest {data.get('manifest')}", *tail, "", *rows]
    if blank:
        out += [f"not answered ({len(blank)}): {', '.join(blank)}"]
    if empty:
        out += [f"nothing picked ({len(empty)}): {', '.join(empty)}"]
    if said := on_pick.read_output(cfg.control, str(data.get("name"))):
        out += ["", "## on_pick", said.rstrip()]
    return paged("\n".join(out), part, again), False


DATA_LISTED = 10                # names a bare read of a data folder lists
DATA_MAX_BYTES = 20_000_000     # a long game's play log passes 5 MB; a read still returns one part


def _by_time(folder: Path) -> list[tuple[float, Path]]:
    """What `folder` holds, last changed first, as (time, path)."""
    return sorted(((p.stat().st_mtime, p) for p in folder.iterdir()), key=lambda f: f[0], reverse=True)


def _row(at: float, p: Path, lead: str = "- ") -> str:
    return f"{lead}{p.name}/" if p.is_dir() else (
        f"{lead}{p.name} ({p.stat().st_size:,} bytes, {clock(datetime.fromtimestamp(at))})")


def _folder(path: Path, ref: str, section: str, part: int, again: str, match: str) -> tuple[str, bool]:
    """A data folder's names, newest first: `DATA_LISTED` and the total on a bare read, all of them
    by `part`, those holding `match` by that."""
    found = _by_time(path)
    if match:
        hits = [f for f in found if _squash(match) in _squash(f[1].name)]
        if not hits:
            return f"no name in {ref}/ holds {match!r} ({len(found)} there)", True
        head = f"{ref}/ ({len(hits)} of {len(found)} names hold {match!r}, newest first):"
        return paged("\n".join([head, *(_row(*f) for f in hits)]), part, again), False
    rows = [f"{ref}/ ({len(found)}, newest first):", *(_row(*f) for f in found)]
    if part == 0 and section.strip().lower() != "all" and len(found) > DATA_LISTED:
        return "\n".join([*rows[:DATA_LISTED + 1], f"… and {len(found) - DATA_LISTED} more: `part=1` lists all, "
                          f"`match` the names holding a phrase; `{ref}/newest` reads the newest file"]), False
    return paged("\n".join(rows), part, again), False


def data_read(cfg: config_mod.Config, name: str, section: str, part: int, again: str, fields: str = "",
              records: str = "", match: str = "", where: str = "", spread: bool = False) -> tuple[str, bool]:
    """A file the project declares under `[data]` (conductor.toml: name = a file or folder outside
    git, a Drive folder's `progress.json`, say), read only, by `<name>` or `<name>/<path>`; a folder
    lists its newest names (`_folder`), and `<folder>/newest` is its last changed file, named in
    the first line. A path that climbs or links out of it is refused. A `match`
    refused though lines hold it says how to search."""
    ref = name.replace("\\", "/").strip().strip("/")
    if not ref:
        rows = [f"- {n}: {p}{'' if p.exists() else ' (missing)'}" for n, p in cfg.data.items()]
        return "\n".join(["Declared data (`<name>`, or `<name>/<path>` under a folder):", *rows] if rows else
                         [f"{cfg.project} declares no data: a `[data]` table in conductor.toml, name = \"<file or folder>\""]), False
    lead, _, rel = ref.partition("/")
    if lead not in cfg.data:
        return f"no declared data {lead!r}; declared: {', '.join(cfg.data) or 'none'} (`[data]` in conductor.toml)", True
    root = cfg.data[lead]
    path = (root / rel).resolve() if rel else root
    if ":" in rel or not path.is_relative_to(root):
        return f"{ref!r} is outside the declared {root}", True
    search = section.strip().lower() == "search"
    head = ""
    if path.name.lower() == "newest" and not path.exists() and path.parent.is_dir():
        found = [f for f in _by_time(path.parent) if f[1].is_file() and f[1].resolve().is_relative_to(root)]
        folder = ref.rpartition("/")[0]
        if not found:
            return f"no file directly in {folder}/", True
        path = found[0][1]
        asked, ref = name, f"{folder}/{path.name}"
        head = f"{_row(*found[0], f'{folder}/')}, the newest of {len(found)} files:\n\n"
        esc = [f'name="{n}"'.replace("{", "{{").replace("}", "}}") for n in (asked, ref)]
        again = again.replace(*esc, 1)          # the next part is this file's, whatever is newest by then
    if path.is_dir():
        if search:
            return f"{ref}/ is a folder: a data search takes one file (without `section`: its names)", True
        return _folder(path, ref, section, part, again, match)
    if not path.is_file():
        return f"no file {ref!r} in the declared data", True
    if path.suffix.lower() in IMAGES:
        return f"{ref} is an image: only text files read", True
    if path.stat().st_size > DATA_MAX_BYTES:
        return f"{ref} is {path.stat().st_size} bytes: over the {DATA_MAX_BYTES} a read takes", True
    label = ref if rel else root.name
    if match and fields.strip() and not search and not label.lower().endswith(".json"):
        got, err = "`match` with `fields` reads a `.json` file's records", True
    else:
        got, err = disk_file(path, label, section, part, again, fields, records, match, where=where, spread=spread)
    if err and match and not search and not records.strip() and not disk_file(path, label, "search", 0, "", match=match)[1]:
        got += ("\n\nEvery line holding it: `section=\"search\"` with this `match`"
                " (JSON lines: `fields=\"a, b.c\"` for just those keys).")
    return (got if err else head + got), err


KEPT_MAX_BYTES = 2_000_000      # a kept file larger than this isn't read (a farm's games.jsonl)
KEPT_LISTED = 60


def _kept_dirs(cfg: config_mod.Config) -> dict[str, list[tuple[str, Path]]]:
    """item id → its kept folders, as (where, folder): `.conductor/kept/<repo>/<item>/` once its
    worktree went, and the main checkout's git-ignored `out/keep/<item>/`."""
    out: dict[str, list[tuple[str, Path]]] = {}
    for repo, root in cfg.repos.items():
        for where, base in ((f".conductor/kept/{repo}", kept.root(cfg, repo)), (f"{repo}/out/keep", Path(root) / kept.KEEP_DIR)):
            try:
                found = sorted(p for p in base.iterdir() if p.is_dir())
            except OSError:
                continue
            for p in found:
                out.setdefault(f"{repo}/{p.name}", []).append((where, p))
    return out


def kept_read(cfg: config_mod.Config, name: str, section: str, part: int, again: str,
              match: str = "") -> tuple[str, bool]:
    """An item's kept text files: `name` = an item (`NNN`, `NNN_name`, `repo/NNN_name`)
    lists them; `<item>/<path>` reads one, as `repo` reads a file. Only these two places:
    nothing else git-ignored reads (`repo` and `file` take tracked files only)."""
    dirs = _kept_dirs(cfg)
    ref = name.replace("\\", "/").strip().strip("/")
    if not ref:
        rows = [f"- {i}: {', '.join(w for w, _ in d)}" for i, d in sorted(dirs.items())]
        return "\n".join(["Items with kept files (name one; `<item>/<path>` reads a file):", *rows]
                         if rows else ["No item has kept files (`.conductor/kept/` or a repo's `out/keep/`)."]), False
    bits = ref.split("/")
    lead = bits[:2] if bits[0] in cfg.repos and len(bits) > 1 else bits[:1]
    rel = "/".join(bits[len(lead):])
    item_id, why = _pick("/".join(lead), list(cfg.repos), list(dirs), "item with kept files")
    if item_id is None:
        return why + (f"; with kept files: {', '.join(sorted(dirs))}" if dirs else ""), True
    if not rel:
        lines = [f"{item_id}: kept files (read one: name=\"{item_id}/<path>\")"]
        for where, d in dirs[item_id]:
            files = sorted(f for f in d.rglob("*") if f.is_file())
            lines.append(f"{where}/{d.name}/ ({len(files)} files)")
            lines += [f"  {f.relative_to(d).as_posix()} ({f.stat().st_size:,} bytes)" for f in files[:KEPT_LISTED]]
            if len(files) > KEPT_LISTED:
                lines.append(f"  … and {len(files) - KEPT_LISTED} more")
        return paged("\n".join(lines), part, again), False
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if ".." in parts or ":" in rel:
        return f"{rel!r} leaves {item_id}'s kept folder", True
    for where, d in dirs[item_id]:
        target = d.joinpath(*parts)
        try:
            inside = target.resolve().is_relative_to(d.resolve())
        except OSError:
            inside = False
        if inside and target.is_file():
            break
    else:
        return f"no kept file {rel!r} for {item_id} (list them: name=\"{item_id}\")", True
    label = f"{where}/{d.name}/{'/'.join(parts)}"
    if target.suffix.lower() in IMAGES:
        return f"{label} is an image: the planner looks at it itself, over the file bridge", True
    if target.stat().st_size > KEPT_MAX_BYTES:
        return f"{label} is {target.stat().st_size:,} bytes, over the {KEPT_MAX_BYTES:,} a read takes", True
    return disk_file(target, label, section, part, again, match=match)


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
