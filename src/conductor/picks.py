"""Pickers: the manifest an executor writes, the choices Matt saves, and which pickers
still wait for him. Data only; the HTTP server is `picker`, the page `web/picker.html`.

    <repo>/<path>.json               the manifest, in the code repo (main checkout)
    picks/<name>.choices.json        what Matt saved for it, in the control folder

A manifest is named by its ref, `<repo>/<path relative to the repo root>`: the `pick:`
signal's value and the finish event's `detail.pick` (with several `pick:` lines, the first;
`detail.picks` has them all: `refs`). Choices files and `pick_open`
events carry the same ref as `manifest`, so nothing here needs the manifest itself to
say what is saved or opened.

Conductor retires a picker (moves its manifest and unpicked images to the repo's
`_to_delete/`, never its picks or choices) once a later round of its series is saved, or on
a `retire:` signal; executors never delete one. `purge` empties `_to_delete/` after a week.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from . import git
from .config import Config
from .events import Event, EventLog
from .util import clock, parse_stamp, read_text, stamp, write_text

if TYPE_CHECKING:
    from .state import View

MAX_MANIFEST_BYTES = 1024 * 1024
MAX_NOTE_CHARS = 4000
NAME_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
# The image types the page can show, and what the server sends them as.
IMAGE_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".avif": "image/avif", ".svg": "image/svg+xml",
}


@dataclass(frozen=True)
class Option:
    key: str
    label: str
    image: Path          # absolute, normalised (links not followed), inside the repo


@dataclass(frozen=True)
class Row:
    id: str
    label: str
    note: str
    options: tuple[Option, ...]
    many: bool = False                  # `"kind": "many"`: each option kept or dropped, any number kept
    default: tuple[str, ...] = ()       # a many row's keys kept to start with (`default`); none by default
    expect: int = 0                     # a many row's `expect`: the page asks before saving fewer (but some)

    @property
    def keys(self) -> list[str]:
        return [o.key for o in self.options]

    def kept(self, keys) -> list[str]:
        """A many row's keys in option order, dropping any it doesn't offer."""
        got = set(keys)
        return [k for k in self.keys if k in got]


@dataclass(frozen=True)
class Manifest:
    ref: str             # <repo>/<path>
    path: Path
    name: str
    title: str
    intro: str
    rows: tuple[Row, ...]
    root: Path | None = None         # the repo's main checkout, as `_inside` judges it
    on_pick: str = ""                # a command run in the repo after each save (`on_pick`)

    def row(self, row_id: str) -> Row | None:
        return next((r for r in self.rows if r.id == row_id), None)

    def file(self, row: Row, key: str) -> str | None:
        """The option's image, repo-relative with `/` (a key need not name its file)."""
        opt = next((o for o in row.options if o.key == key), None)
        if opt is None or self.root is None:
            return None
        return opt.image.relative_to(self.root).as_posix()


def refs(detail: dict) -> list[str]:
    """Every manifest a finish names: `picks` (several `pick:` lines, 82), else `pick`."""
    many = detail.get("picks")
    if isinstance(many, list) and many:
        return [r for r in many if isinstance(r, str)]
    return [detail["pick"]] if isinstance(detail.get("pick"), str) and detail["pick"] else []


@dataclass
class PickInfo:
    """A finished item whose report named a manifest, and where Matt is with it."""
    item: str
    ref: str
    name: str | None         # known once opened or saved
    state: str               # saved | opened | waiting
    saved_at: str | None = None
    changed: int | None = None
    notes: int | None = None
    unanswered: int | None = None
    rows: int | None = None
    opened_at: str | None = None

    @property
    def choices(self) -> str | None:
        """The choices file, relative to the control folder."""
        return f"picks/{self.name}.choices.json" if self.name else None


# ---------------------------------------------------------------- the manifest
def normal(rel: str) -> str:
    """A manifest path as refs carry it: `/` separators, no `.` or doubled separators.
    A `..` or a root stays, for `load_manifest` to refuse."""
    return PurePosixPath(rel.strip().replace("\\", "/")).as_posix()


def split_ref(cfg: Config, ref: str) -> tuple[str, str]:
    repo, sep, rel = ref.strip().partition("/")
    if not sep or not rel.strip():
        raise ValueError(f"pick: expects `<repo>/<manifest path>`, got {ref!r}")
    if repo not in cfg.repos:
        raise ValueError(f"pick: {repo!r} is not a repo in conductor.toml")
    return repo, normal(rel)


def _inside(path: Path, root: Path) -> bool:
    """Containment by the path as written, never resolved: a `shared` folder is a
    junction out of the main checkout, and what lies behind it is still the repo's."""
    return path == root or path.is_relative_to(root)


def _absolute(path: Path) -> Path:
    """Absolute, `.` and `..` collapsed, links not followed."""
    return Path(os.path.normpath(os.path.abspath(path)))


def _relative(text: str) -> bool:
    """A relative path that climbs nowhere: no drive, no root, no `..`."""
    p = Path(text)
    return not (p.anchor or p.is_absolute() or ".." in p.parts or text.startswith(("/", "\\")))


def _text(obj: dict, key: str, where: str, required: bool) -> str:
    value = obj.get(key)
    if value is None and not required:
        return ""
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValueError(f"{where}{key}: {'a non-empty string is required' if required else 'must be a string'}")
    return value


def load_manifest(cfg: Config, ref: str) -> Manifest:
    """Read and validate the manifest `ref` names, resolved in the repo's main checkout.
    Raises ValueError with the reason, naming the place (`rows[2].options[1].image: ...`)."""
    repo, rel = split_ref(cfg, ref)
    ref = f"{repo}/{rel}"
    if not _relative(rel):
        raise ValueError(f"pick {ref}: the manifest path must be relative to the repo root, inside it")
    root = _absolute(cfg.repos[repo])
    path = _absolute(root / rel)
    if not _inside(path, root):
        raise ValueError(f"pick {ref}: the manifest path leaves the repo")
    if not path.is_file():
        raise ValueError(f"pick {ref}: no manifest file at {path}")
    if path.stat().st_size > MAX_MANIFEST_BYTES:
        raise ValueError(f"pick {ref}: the manifest is over {MAX_MANIFEST_BYTES // 1024} KB")
    try:
        data = json.loads(read_text(path))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f"pick {ref}: the manifest is not valid JSON: {exc}") from None
    try:
        return _manifest(data, ref, path, root)
    except ValueError as exc:
        raise ValueError(f"pick {ref}: {exc}") from None


def _manifest(data, ref: str, path: Path, root: Path) -> Manifest:
    if not isinstance(data, dict):
        raise ValueError("the manifest must be a JSON object")
    name = data.get("name")
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise ValueError(f"name: {name!r} must be a slug (lowercase letters, digits, _ or -; up to 64)")
    title = _text(data, "title", "", True)
    intro = _text(data, "intro", "", False)
    on_pick = _text(data, "on_pick", "", False).strip()
    raw_rows = data.get("rows")
    if not isinstance(raw_rows, list) or not raw_rows:
        raise ValueError("rows: a non-empty list is required")
    rows, ids = [], set()
    for r, raw in enumerate(raw_rows):
        where = f"rows[{r}]."
        if not isinstance(raw, dict):
            raise ValueError(f"rows[{r}]: must be an object")
        row_id = _text(raw, "id", where, True)
        if row_id in ids:
            raise ValueError(f"{where}id: {row_id!r} is used by an earlier row")
        ids.add(row_id)
        label = _text(raw, "label", where, True)
        note = _text(raw, "note", where, False)
        raw_opts = raw.get("options")
        if not isinstance(raw_opts, list) or not raw_opts:
            raise ValueError(f"{where}options: a non-empty list is required")
        options, keys = [], set()
        for o, opt in enumerate(raw_opts):
            at = f"{where}options[{o}]."
            if not isinstance(opt, dict):
                raise ValueError(f"{where}options[{o}]: must be an object")
            key = _text(opt, "key", at, True)
            if any(c.isspace() for c in key):
                raise ValueError(f"{at}key: {key!r} may not hold whitespace")
            if key in keys:
                raise ValueError(f"{at}key: {key!r} is used by an earlier option in this row")
            keys.add(key)
            options.append(Option(key, _text(opt, "label", at, False), _image(opt, at, path, root)))
        kind = raw.get("kind", "one")
        if kind not in ("one", "many"):
            raise ValueError(f"{where}kind: {kind!r} must be \"one\" (pick one option) or \"many\" (keep any)")
        default = raw.get("default", [])
        if kind == "many" and (not isinstance(default, list)
                               or not all(isinstance(k, str) and k in keys for k in default)):
            raise ValueError(f"{where}default: a many row's default is a list of its own option keys")
        expect = raw.get("expect", 0) if kind == "many" else 0
        if type(expect) is not int or expect < 0:
            raise ValueError(f"{where}expect: {expect!r} must be a whole number, the picks a many row expects")
        rows.append(Row(row_id, label, note, tuple(options), kind == "many",
                        tuple(k for k in (o.key for o in options) if kind == "many" and k in default), expect))
    return Manifest(ref, path, name, title, intro, tuple(rows), root, on_pick)


def _image(opt: dict, at: str, manifest: Path, root: Path) -> Path:
    img = _text(opt, "image", at, True)
    if not _relative_up(img):
        raise ValueError(f"{at}image: {img!r} must be a path relative to the manifest")
    image = _absolute(manifest.parent / img)
    if not _inside(image, root):
        raise ValueError(f"{at}image: {img!r} leaves the repo")
    if image.suffix.lower() not in IMAGE_TYPES:
        raise ValueError(f"{at}image: {img!r} is not one of {', '.join(sorted(IMAGE_TYPES))}")
    if not image.is_file():
        raise ValueError(f"{at}image: missing file {image.relative_to(root).as_posix()}")
    return image


def _relative_up(text: str) -> bool:
    """Relative to the manifest: `..` may climb (the repo-root check comes after), but
    nothing may be rooted or name a drive."""
    p = Path(text)
    return not (p.anchor or p.is_absolute() or text.startswith(("/", "\\")))


# ---------------------------------------------------------------- choices
def choices_path(control: Path, name: str) -> Path:
    return Path(control) / "picks" / f"{name}.choices.json"


def load_choices(control: Path, name: str) -> dict | None:
    return _read_choices(choices_path(control, name))


def _read_choices(path: Path) -> dict | None:
    try:
        data = json.loads(read_text(path))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("manifest"), str) or not isinstance(data.get("rows"), list):
        return None
    # A hand-edited stamp must not reach a clock() or a comparison in the daemon's tick.
    try:
        if parse_stamp(data["saved_at"]).tzinfo is None:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return data


def scan_choices(control: Path) -> dict[str, dict]:
    """Every readable choices file, keyed by its manifest ref (the newest save wins)."""
    pdir = Path(control) / "picks"
    if not pdir.is_dir():
        return {}
    out: dict[str, dict] = {}
    for f in sorted(pdir.glob("*.choices.json")):
        data = _read_choices(f)
        if data is None:
            continue
        old = out.get(data["manifest"])
        if old is None or str(data.get("saved_at", "")) >= str(old.get("saved_at", "")):
            out[data["manifest"]] = data
    return out


def applied(manifest: Manifest, saved: dict | None) -> dict | None:
    """The saved choices as they apply to the manifest now: rows matched by id, a row or
    key no longer there falling back to not answered (its note kept). A row saved before
    `answered` existed keeps its key, the first option's included."""
    if not saved:
        return None
    by_id = {r.get("id"): r for r in saved.get("rows", []) if isinstance(r, dict)}
    rows = []
    for row in manifest.rows:
        old = by_id.get(row.id)
        if old is None:
            continue
        note = old.get("note") if isinstance(old.get("note"), str) else ""
        if row.many:
            kept = row.kept(k for k in old.get("keys", []) if isinstance(k, str)) \
                if isinstance(old.get("keys"), list) else list(row.default)
            rows.append({"id": row.id, "keys": kept, "changed": kept != list(row.default), "note": note})
            continue
        rows.append(_one_row(row, old.get("key") if old.get("key") in row.keys else None, note))
    return {**saved, "rows": rows}


def _one_row(row: Row, key: str | None, note: str) -> dict:
    """A one row as saved: `key` None, `answered` false when he chose nothing; the first
    option chosen (keep the current one) is answered and not `changed`."""
    return {"id": row.id, "key": key, "answered": key is not None, "changed": key not in (None, row.keys[0]),
            "note": note}


def unanswered(rows: list) -> int:
    return sum(isinstance(r, dict) and r.get("answered") is False for r in rows)


def check_body(manifest: Manifest, body) -> list[dict]:
    """The page's save body `{"rows": [{"id", "key" | "keys", "note"}]}` as choices rows, in
    manifest order. Every row exactly once; a one row's `key` is one of its options, or null
    for a row he left unanswered, a many row's `keys` a list of them (any number, kept in
    option order); `answered` and `changed` are worked out here, never taken from the page."""
    if not isinstance(body, dict) or not isinstance(body.get("rows"), list):
        raise ValueError('expected {"rows": [{"id", "key", "note"}, ...]}')
    got: dict[str, dict] = {}
    for i, r in enumerate(body["rows"]):
        if not isinstance(r, dict) or not isinstance(r.get("id"), str):
            raise ValueError(f"rows[{i}]: needs a string `id`")
        row = manifest.row(r["id"])
        if row is None:
            raise ValueError(f"rows[{i}]: no row {r['id']!r} in the manifest")
        if row.many and not (isinstance(r.get("keys"), list) and all(isinstance(k, str) for k in r["keys"])):
            raise ValueError(f"rows[{i}]: row {r['id']!r} keeps any number: needs `keys`, a list of strings")
        if not row.many and not ("key" in r and isinstance(r["key"], str | None)):
            raise ValueError(f"rows[{i}]: needs string `id` and `key` (null: not answered)")
        if r["id"] in got:
            raise ValueError(f"rows[{i}]: row {r['id']!r} given twice")
        note = r.get("note", "")
        if note is None:
            note = ""
        if not isinstance(note, str) or len(note) > MAX_NOTE_CHARS:
            raise ValueError(f"rows[{i}]: note must be a string of at most {MAX_NOTE_CHARS} characters")
        got[r["id"]] = {**r, "note": note.strip()}
    out = []
    for row in manifest.rows:
        r = got.get(row.id)
        if r is None:
            raise ValueError(f"row {row.id!r} is missing")
        keys = row.keys
        if row.many:
            if bad := [k for k in r["keys"] if k not in keys]:
                raise ValueError(f"row {row.id!r}: {bad} are not among its options {keys}")
            kept = row.kept(r["keys"])
            out.append({"id": row.id, "keys": kept, "changed": kept != list(row.default), "note": r["note"]})
            continue
        if r["key"] is not None and r["key"] not in keys:
            raise ValueError(f"row {row.id!r}: {r['key']!r} is not one of its options {keys}")
        out.append(_one_row(row, r["key"], r["note"]))
    return out


def save_choices(control: Path, manifest: Manifest, body) -> dict:
    """Validate the page's body and write `picks/<name>.choices.json` (overwriting)."""
    rows = [_with_file(manifest, r) for r in check_body(manifest, body)]
    data = {
        "name": manifest.name, "title": manifest.title, "manifest": manifest.ref, "saved_at": stamp(),
        "changed": sum(r["changed"] for r in rows), "notes": sum(bool(r["note"]) for r in rows),
        "unanswered": unanswered(rows), "rows": rows,
    }
    write_text(choices_path(control, manifest.name), json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return data


def _with_file(manifest: Manifest, r: dict) -> dict:
    """A choices row with its chosen option's image beside its key: `file` (a one row) or
    `files` (a many row's kept keys, in order), repo-relative. Kept in the choices file, so
    it outlives a retired manifest."""
    row = manifest.row(r.get("id"))
    if row is None:
        return r
    out = {}
    for k, v in r.items():
        out[k] = v
        if k == "key" and isinstance(v, str) and (f := manifest.file(row, v)):
            out["file"] = f
        elif k == "keys" and isinstance(v, list):
            out["files"] = [manifest.file(row, x) for x in v if isinstance(x, str)]
    return out


def with_files(cfg: Config, saved: dict) -> dict:
    """Saved choices for `read picks`: each row's chosen file, the one saved with it, else
    found in the manifest if it still loads (an older save without one). `repo` names the
    repo the paths are relative to."""
    try:
        manifest = load_manifest(cfg, saved["manifest"])
    except (ValueError, KeyError):
        manifest = None
    rows = [r if not isinstance(r, dict) or "file" in r or "files" in r or manifest is None
            else _with_file(manifest, r) for r in saved.get("rows", [])]
    repo = str(saved.get("manifest", "")).partition("/")[0]
    head = {k: v for k, v in saved.items() if k != "rows"}
    return {**head, **({"repo": repo} if repo else {}), "rows": rows}


# ---------------------------------------------------------------- what waits for Matt
def pending(cfg: Config, view: View, log: EventLog) -> list[PickInfo]:
    """One PickInfo per finish whose report named a manifest, oldest first: every one in
    the current view, and one settled by a checkpoint while its picker is still unsaved
    (and no later finish names the same manifest), since that still waits for Matt. A
    save or open counts only when it came after that finish, so a manifest path reused by
    a later item starts again at `waiting`."""
    choices = scan_choices(cfg.control)
    gone = {ev.detail.get("manifest"): ev.id for ev in retired(log).values()}
    opens: dict[str, Event] = {}
    for ev in log.query(kinds=["pick_open"]):
        if isinstance(ev.detail.get("manifest"), str):
            opens[ev.detail["manifest"]] = ev
    latest: dict[str, int] = {}
    for fin in view.finishes.values():
        for ref in refs(fin.detail):
            latest[ref] = max(latest.get(ref, 0), fin.id)
    out = []
    for item_id, fin, ref in ((i, f, r) for i, f in sorted(view.finishes.items(), key=lambda kv: kv[1].id)
                              for r in refs(f.detail)):
        if gone.get(ref, 0) > fin.id:
            continue                            # retired: its files are gone
        settled = view.settled(item_id)
        if settled and latest[ref] != fin.id:
            continue
        info = PickInfo(item_id, ref, None, "waiting")
        op = opens.get(ref)
        if op is not None and op.id > fin.id:
            info.state, info.name, info.opened_at = "opened", op.detail.get("name"), op.ts
        saved = choices.get(ref)
        if saved and _after(saved.get("saved_at"), fin.ts):
            info.state, info.name, info.saved_at = "saved", saved.get("name") or info.name, saved["saved_at"]
            info.changed, info.notes = saved.get("changed"), saved.get("notes")
            info.rows, info.unanswered = len(saved.get("rows", [])), saved.get("unanswered")
        if settled and info.state == "saved":
            continue
        out.append(info)
    return out


def saved_at(cfg: Config, view: View) -> dict[str, str]:
    """item id → when its pickers were saved, for each finish whose every `pick:` manifest
    has a choices file saved after it, the latest (the digests' "picks saved <time>")."""
    choices, out = scan_choices(cfg.control), {}
    for item_id, fin in view.finishes.items():
        saves = [c["saved_at"] for ref in refs(fin.detail)
                 if (c := choices.get(ref)) and _after(c.get("saved_at"), fin.ts)]
        if saves and len(saves) == len(refs(fin.detail)):      # every picker saved: the last save
            out[item_id] = max(saves, key=parse_stamp)
    return out


# ---------------------------------------------------------------- `needs_pick:` items
def problem(cfg: Config, log: EventLog, name: str) -> str | None:
    """Why an item's `needs_pick: <name>` can never be met: the picker is retired unsaved,
    or conductor has never seen it (no report named it, no `pick:` opened it, nothing
    saved). A retired one with saved choices is fine: its picks stay in place."""
    if name in retired(log):
        if load_choices(cfg.control, name) is None:
            return f"`needs_pick`: picker {name} is retired with no choices saved"
        return None
    if load_choices(cfg.control, name) is None and name not in known(cfg, log):
        return (f"`needs_pick`: no picker is named {name}, and no item running or queued ahead of this one "
                f"names it in its prompt (or the one that did finished without making it); queue the item "
                f"behind the item that makes it, or once a report names it")
    return None


def maker(ahead: list, name: str) -> str | None:
    """The first of `ahead` (items running or queued before a `needs_pick` item) whose prompt
    names picker `name` as a word: the item expected to make it."""
    word = re.compile(rf"(?<![\w-]){re.escape(name)}(?![\w-])")
    return next((i.id for i in ahead if word.search(i.body or "")), None)


def awaited(cfg: Config, view: View, name: str) -> bool:
    """Do its choices still have to be saved? As for `pending`: a save from before a later
    finish that names the same manifest doesn't count."""
    saved = load_choices(cfg.control, name)
    return saved is None or any(saved["manifest"] in refs(fin.detail) and not _after(saved["saved_at"], fin.ts)
                                for fin in view.finishes.values())


def waiting(cfg: Config, view: View, names: list[str]) -> list[str]:
    """The pickers of a `needs_pick` list whose choices still have to be saved, in order."""
    return [n for n in names if awaited(cfg, view, n)]


def unsaved(cfg: Config, view: View, names: list[str]) -> str | None:
    """Why an amendment can't carry these pickers' choices: it goes out now, so unlike an item it
    never waits for a save."""
    if waits := waiting(cfg, view, names):
        return (f"`needs_pick`: no saved choices for picker{'s' if len(waits) > 1 else ''} {', '.join(waits)} "
                "(none yet, or saved before a later report renewed the picker); amend once Matt has saved")
    return None


def _chosen(key: str, labels: dict[str, str]) -> str:
    return f"`{key}` ({labels[key]})" if labels.get(key) else f"`{key}`"


def section(cfg: Config, names: list[str] | str | None, log: EventLog | None = None) -> str:
    """What a `needs_pick` item's prompt gains: each named picker's saved choices, in the
    order given (`_one`). Two rounds of one series (a partial redo wired with the round it
    redoes): the later round's row wins where both have one, and each section says so. With
    `log`, each ends with what the item that made the picker reported (`_from_maker`)."""
    names = [names] if isinstance(names, str) else list(names or [])
    rounds = {n: s for n in names if (s := series(n))}
    def later(n: str) -> list[str]:
        s = rounds.get(n)
        return [m for m, t in rounds.items() if s and t[0] == s[0] and t[1] > s[1]]
    def earlier(n: str) -> list[str]:
        s = rounds.get(n)
        return [m for m, t in rounds.items() if s and t[0] == s[0] and t[1] < s[1]]
    return "".join(_one(cfg, n, later(n), earlier(n)) + (_from_maker(cfg, log, n) if log else "") for n in names)


def _from_maker(cfg: Config, log: EventLog, name: str) -> str:
    """The `carry:` line and report path of the finished item whose `pick:` named the picker (the
    newest before the save), since the planner may not have read them; nothing if none did."""
    saved = load_choices(cfg.control, name)
    fin = next((ev for ev in reversed(log.query(kinds=["finish"])) if saved and ev.item
                and saved["manifest"] in refs(ev.detail) and _after(saved["saved_at"], ev.ts)), None)
    if fin is None:
        return ""
    carry, report = fin.detail.get("carry"), cfg.report_path(*fin.item.split("/", 1))
    lines = [f"- Its `carry:` line: {carry}"] if carry and carry != "none" else []
    if report.is_file():
        lines.append(f"- Its report, which you may read though it is in the control folder: `{report.resolve()}`")
    return f"\nThese options were made by `{fin.item}`:\n" + "\n".join(lines) + "\n" if lines else ""


def _one(cfg: Config, name: str, later: list[str] = (), earlier: list[str] = ()) -> str:
    """One picker's saved choices, row by row with notes and each chosen image's file. The
    manifest only adds labels, so one no longer on disk (retired) loses nothing Matt chose."""
    saved = load_choices(cfg.control, name) if name else None
    if saved is None:
        return ""
    try:
        manifest = load_manifest(cfg, saved["manifest"])
    except ValueError:
        manifest = None
    if manifest is not None and manifest.name != name:
        manifest = None                     # its path now holds a later round
    repo = str(saved["manifest"]).partition("/")[0]
    lines = []
    for r in saved["rows"]:
        if not isinstance(r, dict):
            continue
        row = manifest.row(r.get("id")) if manifest else None
        labels = {o.key: o.label for o in row.options} if row else {}
        if "keys" in r:
            what = "kept " + (", ".join(_chosen(k, labels) for k in r["keys"]) or "none")
        elif r.get("answered") is False:
            what = "not answered"
        else:
            what = _chosen(r.get("key"), labels)
        files = [f for f in [r.get("file"), *(r.get("files") or [])] if isinstance(f, str) and f]
        if files:
            what += " — " + ", ".join(f"`{repo}/{f}`" for f in files)
        line = f"- {row.label + ' ' if row else ''}(`{r.get('id')}`): {what}{', changed' if r.get('changed') else ''}"
        if r.get("note"):
            line += "\n  Matt's note: " + str(r["note"]).replace("\n", "\n  ")
        lines.append(line)
    title = f" ({saved['title']})" if saved.get("title") else ""
    rounds = (" A row *not answered* is no choice, not even to keep the current one: an earlier round's choice for "
              "it stands, else leave it as it is, and name it in your report." if unanswered(saved["rows"]) else "")
    if later:
        rounds += (f" A later round ({', '.join(f'`{n}`' for n in later)}) redoes some of these rows: where both "
                  "have a row, the later round's choice wins; the rest of this round's choices stand.")
    elif earlier:
        rounds += (f" This round redoes rows of {', '.join(f'`{n}`' for n in earlier)}: where both have a row, "
                  "this round's choice wins.")
    return (f"\n---\n\nMatt's choices from picker `{name}`{title}, saved {clock(saved['saved_at'])}. This is all of "
            f"them: you can't see the control folder. Work from these; a note says what he wants beyond the option. "
            f"Each chosen image's file follows it, as `<repo>/<path>`, and stays in place.{rounds}\n\n"
            + "\n".join(lines) + "\n")


# ---------------------------------------------------------------- retiring
SERIES_RE = re.compile(r"(.+)_r(\d+)")
RETIRED_SHOWN_HOURS = 24.0     # the inbox's *Picks* lists a retired picker this long


def series(name: str) -> tuple[str, int] | None:
    """`art_alts_r2` → (`art_alts`, 2): the name minus a trailing `_r<N>`, and N. None
    for a name with no round: only a `retire:` signal retires it."""
    m = SERIES_RE.fullmatch(name)
    return (m[1], int(m[2])) if m else None


def retired(log: EventLog) -> dict[str, Event]:
    """name → its `pick_retired` event."""
    return {ev.detail["name"]: ev for ev in log.query(kinds=["pick_retired"]) if isinstance(ev.detail.get("name"), str)}


def known(cfg: Config, log: EventLog) -> dict[str, str]:
    """name → manifest ref for every picker conductor has seen: choices files, `pick_open`
    events, and finishes' `pick:` manifests that still load. The newest ref wins."""
    out: dict[str, str] = {}
    for ev in log.query(kinds=["finish"]):
        for ref in refs(ev.detail):
            if ref not in out.values():
                try:
                    out[load_manifest(cfg, ref).name] = ref
                except ValueError:
                    pass
    for ev in log.query(kinds=["pick_open"]):
        if isinstance(ev.detail.get("name"), str) and isinstance(ev.detail.get("manifest"), str):
            out[ev.detail["name"]] = ev.detail["manifest"]
    for c in sorted(scan_choices(cfg.control).values(), key=lambda c: str(c.get("saved_at"))):
        if isinstance(c.get("name"), str):
            out[c["name"]] = c["manifest"]
    return out


def superseded(cfg: Config, log: EventLog) -> list[tuple[str, str, str]]:
    """(name, ref, later name) for each live picker a later round of its series has
    saved choices for: `art_r1` once `art_r2` (or r3) is saved."""
    saved: dict[str, tuple[int, str]] = {}       # series → its highest saved round, and that name
    for c in scan_choices(cfg.control).values():
        if isinstance(c.get("name"), str) and (s := series(c["name"])) and s[1] > saved.get(s[0], (-1, ""))[0]:
            saved[s[0]] = (s[1], c["name"])
    if not saved:
        return []
    gone = retired(log)
    out = []
    for name, ref in sorted(known(cfg, log).items()):
        s = series(name)
        if name not in gone and s and s[0] in saved and s[1] < saved[s[0]][0]:
            out.append((name, ref, saved[s[0]][1]))
    return out


TO_DELETE = "_to_delete"          # one per repo: where retiring moves files
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def to_delete_base(cfg: Config, repo: str, near: Path | None = None) -> Path:
    """The repo's `_to_delete/` folder: in the `shared` folder holding `near` (a picker's
    manifest), else the repo's first `shared` folder, else the main checkout's root, where
    git is told to ignore it locally. Inside what the main checkout reaches, so a move
    stays on the shared folder's own disk (a Drive-homed one included)."""
    root = _absolute(cfg.repos[repo])
    shared = [_absolute(root / s) for s in cfg.opts(repo).shared]
    holding = [s for s in shared if near is not None and _inside(near, s)]
    if holding or shared:
        return (holding or shared)[0] / TO_DELETE
    return root / TO_DELETE


def to_delete_bases(cfg: Config, repo: str) -> list[Path]:
    """Every `_to_delete/` the repo may have: one per `shared` folder, and the root's."""
    root = _absolute(cfg.repos[repo])
    return list(dict.fromkeys([*(_absolute(root / s) / TO_DELETE for s in cfg.opts(repo).shared), root / TO_DELETE]))


def picked_files(cfg: Config, repo: str) -> set[Path]:
    """Every image a saved choices file names as chosen (`file`, a many row's `files`, or
    found in a manifest that still loads for an older save), of any picker in `repo`, any
    round: retiring never moves one, even when a later partial round is saved."""
    root = _absolute(cfg.repos[repo])
    pdir = Path(cfg.control) / "picks"
    out: set[Path] = set()
    for f in sorted(pdir.glob("*.choices.json")) if pdir.is_dir() else []:
        saved = _read_choices(f)
        if saved is None or saved["manifest"].partition("/")[0] != repo:
            continue
        for r in with_files(cfg, saved)["rows"]:
            if isinstance(r, dict):
                for rel in [r.get("file"), *(r.get("files") or [])]:
                    if isinstance(rel, str) and rel:
                        out.add(_absolute(root / rel))
    return out


def retire(cfg: Config, log: EventLog, name: str, ref: str) -> tuple[list[str], list[str], str | None]:
    """Retire a picker's files: (moved, kept, to), repo-relative. Nothing is deleted:
    a picked image (any saved choices file's), a file git tracks (moving it would leave the
    main checkout dirty) and an image another live picker still shows stay in place;
    everything else, the manifest included, moves under `to`
    (`<_to_delete>/<date>/<name>/`), keeping its repo-relative path, until `purge` deletes
    it. A manifest already gone, or one its path now holds under another name (a later
    round written over it), moves nothing."""
    try:
        manifest = load_manifest(cfg, ref)
    except ValueError:
        return [], [], None
    if manifest.name != name:
        return [], [], None
    repo = ref.partition("/")[0]
    root = _absolute(cfg.repos[repo])
    gone = retired(log)
    in_use: set[Path] = picked_files(cfg, repo)
    for other, other_ref in known(cfg, log).items():
        if other != name and other not in gone and other_ref != ref:
            try:
                in_use |= {o.image for r in load_manifest(cfg, other_ref).rows for o in r.options}
            except ValueError:
                pass
    files = list(dict.fromkeys([manifest.path, *(o.image for r in manifest.rows for o in r.options)]))
    try:
        tracked = {_absolute(root / p) for p in git.ls_files(root)}
    except (OSError, RuntimeError):
        tracked = set(files)                    # unknown: move nothing
    base = to_delete_base(cfg, repo, manifest.path)
    dest = base / clock_date() / name
    moved, kept = [], []
    for f in files:
        rel = f.relative_to(root).as_posix()
        if not f.exists():
            continue
        if f in tracked or f in in_use:
            kept.append(rel)
            continue
        try:
            if base.parent == root:
                git.ignore_locally(root, TO_DELETE)
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(target))
            moved.append(rel)
        except (OSError, RuntimeError):
            kept.append(rel)
    return moved, kept, (dest.relative_to(root).as_posix() if moved else None)


def clock_date(at: datetime | None = None) -> str:
    return (at or datetime.now()).strftime("%Y-%m-%d")


def purge(cfg: Config, days: float, today: datetime | None = None) -> dict[str, list[str]]:
    """Delete every `_to_delete/<YYYY-MM-DD>/` folder older than `days` (`[defaults]
    to_delete_days`, 7): repo → the folders removed, repo-relative. Run at daemon start and
    when a `disk_cleanup` launches. Unpicked candidates come back, roughly, by regenerating."""
    cutoff = (today or datetime.now()).date() - timedelta(days=days)
    out: dict[str, list[str]] = {}
    for repo in cfg.repos:
        root = _absolute(cfg.repos[repo])
        for base in to_delete_bases(cfg, repo):
            try:
                dated = sorted(p for p in base.iterdir() if p.is_dir() and DATE_RE.fullmatch(p.name))
            except OSError:
                continue
            for d in dated:
                try:
                    if datetime.strptime(d.name, "%Y-%m-%d").date() >= cutoff:
                        continue
                    _remove_tree(d)
                    out.setdefault(repo, []).append(d.relative_to(root).as_posix())
                except (OSError, ValueError):
                    pass
    return out


def _remove_tree(path: Path) -> None:
    """Delete a folder, removing any link or junction in it as a link, never what it points at."""
    for entry in os.scandir(path):
        p = Path(entry.path)
        if entry.is_symlink() or entry.is_junction():
            os.rmdir(p) if entry.is_junction() or entry.is_dir() else os.unlink(p)
        elif entry.is_dir(follow_symlinks=False):
            _remove_tree(p)
        else:
            p.chmod(0o666)
            p.unlink()
    path.rmdir()


def _after(saved_at, ts: str) -> bool:
    try:
        return parse_stamp(str(saved_at)) >= parse_stamp(ts)
    except (TypeError, ValueError):
        return False
