"""Queue items: `queue/<repo>/NNN_name.md` with YAML front-matter."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import globs, repo_config
from .audits import TEMPLATES, canonical
from .models import MODELS
from .picks import NAME_RE as PICK_NAME_RE
from .util import FrontMatterError, file_hash, read_text, split_front_matter

NAME_RE = re.compile(r"^(\d{3,}|W\d+|E\d+)_([A-Za-z0-9][A-Za-z0-9_.-]*)$")
WATCH_RE = re.compile(r"^W(\d+)_")     # a watch's own series (`W12_watch`): never a queue number
EMERGENCY_RE = re.compile(r"^E(\d+)_")     # an emergency response's (`E3_emergency`): the same
# Conductor's lookers: a watch, and an emergency response to a red. Each starts at
# once beside anything, past a pause, a hold or a barrier, and never stages or runs setup.
LOOKERS = ("watch", "emergency")
FIELDS = {"repo", "locks", "depends_on", "after_red", "needs_planner", "readonly", "max_hours",
          "paths", "stage", "ultracode", "audit", "template", "alongside", "resume", "rules", "needs_pick",
          "remote", "external_data", "model", "images", "memory_gb", "config", "waits_for"}
GIST_CHARS = 160
# `waits_for`: another project's item, `<project>/<repo>/<NNN_name>` (docs/held-items.md)
WAITS_RE = re.compile(r"^[^/\\]+/[^/\\]+/(\d{3,}_[A-Za-z0-9][A-Za-z0-9_.-]*)$")
# An image in the control folder's `images/` (docs/images.md): a plain file name
IMAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*\.(png|jpe?g|webp|gif)$", re.IGNORECASE)


@dataclass
class Item:
    repo: str
    name: str                    # `001_hello` (file stem)
    path: Path
    num: int = 0                 # 0 for a watch (`W12_watch`), which sorts first and shares no number
    locks: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    after_red: str = "stop"
    needs_planner: bool = False
    readonly: bool = False
    max_hours: float | None = None
    paths: list[str] = field(default_factory=list)     # globs the item may change; [] = undeclared
    stage: bool | None = None                           # None: the repo's `stage` setting
    ultracode: bool = False                             # launch with Claude Code's ultracode on
    audit: bool = False                                 # keep audit notes beside the report
    rules: bool = False                                 # bumps the rules revision: carries `[rules]` parked edits
    remote: bool | None = None                          # `farm-seeds` on its PATH, with `[remote]`; None: its `default`
    external_data: bool = False                         # changes data outside git (restart.md, *Interrupted items*)
    template: str | None = None                         # a conductor template (`audits.TEMPLATES`)
    alongside: str | None = None                        # what it touches: may start beside running items
    resume_of: str | None = None                        # `resume:` the finished item whose session it forks
    needs_pick: list[str] = field(default_factory=list)  # pickers' names: waits for their choices, then carries them
    model: str | None = None                            # a resume item's model (`opus`), not its source's
    images: list[str] = field(default_factory=list)     # Matt's pictures in `images/`, copied in at launch
    memory_gb: float | None = None                      # its memory budget; None: `[defaults] memory_budget_gb`
    config: dict = field(default_factory=dict)          # conductor.toml values set when it lands (`repo_config`)
    waits_for: str | None = None                        # held: announced as ready once this one finishes (`waits`)
    body: str = ""
    errors: list[str] = field(default_factory=list)
    read: tuple | None = None       # (hash, mtime_ns, text) of the version parsed: a rewrite may land since

    @property
    def id(self) -> str:
        return f"{self.repo}/{self.name}"

    def meta(self) -> dict:
        return {"locks": self.locks, "depends_on": self.depends_on, "after_red": self.after_red,
                "needs_planner": self.needs_planner, "readonly": self.readonly,
                "max_hours": self.max_hours, "paths": self.paths, "stage": self.stage,
                "ultracode": self.ultracode, "audit": self.audit, "template": self.template,
                "alongside": self.alongside, "resume_of": self.resume_of, "rules": self.rules,
                "needs_pick": self.needs_pick, "external_data": self.external_data, "model_override": self.model,
                "config": self.config}

    def gist(self) -> str:
        """One line on what the item does, for the items started beside it: its `alongside`
        line, else its title (the body's first heading), else its template or name."""
        title = next((ln.lstrip("#").strip() for ln in self.body.splitlines() if ln.startswith("#")), "")
        text = self.alongside or title or (f"the {self.template} template" if self.template else
                                           f"questions for {self.resume_of}" if self.resume_of else self.name)
        return text if len(text) <= GIST_CHARS else text[:GIST_CHARS - 1] + "…"


# Front-matter a stage never reads: a change to only these keeps a finished stage.
STAGE_FREE = ("audit", "after_red", "depends_on", "locks", "needs_planner", "alongside", "waits_for")


def stage_hash(path: Path) -> str | None:
    """The item file's hash as its stage reads it: front-matter less `STAGE_FREE`, and the
    body. None when unreadable; the whole file's hash when the front-matter won't parse."""
    try:
        text = read_text(path)
    except (OSError, UnicodeDecodeError):
        return None
    try:
        meta, body = split_front_matter(text)
    except FrontMatterError:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
    kept = {k: v for k, v in (meta or {}).items() if k not in STAGE_FREE}
    return hashlib.sha256((json.dumps(kept, sort_keys=True, default=str) + "\n" + body).encode("utf-8")).hexdigest()


def stage_kept(path: Path, srec: dict) -> bool:
    """Whether a stage (its record `srec`) still fits the item file: byte for byte, or every
    change in `STAGE_FREE` (an older record with no `stage_hash`: bytes only)."""
    if file_hash(path) == srec.get("item_hash"):
        return True
    return bool(srec.get("stage_hash")) and stage_hash(path) == srec["stage_hash"]


def _list(value, what: str, errors: list[str]) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (str, int)):
        return [str(value)]
    if isinstance(value, list) and all(isinstance(x, (str, int)) for x in value):
        return [str(x) for x in value]
    errors.append(f"`{what}` must be a name or a list of names")
    return []


def pick_names(value, errors: list[str]) -> list[str]:
    """`needs_pick:` (an item's or an amendment's): a picker's name or a list, each kept once."""
    names = [value] if isinstance(value, str) else value if isinstance(value, list) and value else None
    if names is None or not all(isinstance(n, str) and PICK_NAME_RE.fullmatch(n) for n in names):
        errors.append(f"`needs_pick`: {value!r} must be a picker's name or a list of them")
        return []
    return list(dict.fromkeys(names))


def image_names(value, errors: list[str]) -> list[str]:
    """`images:` (an item's or an amendment's): file names in the control folder's `images/`."""
    names = [value] if isinstance(value, str) else value if isinstance(value, list) else None
    if names is None or not all(isinstance(n, str) and IMAGE_RE.fullmatch(n) for n in names):
        errors.append(f"`images`: {value!r} must be a list of image file names in the control folder's images/ "
                      "(`021_1.png`; png, jpg, webp or gif)")
        return []
    return list(dict.fromkeys(names))


def parse(path: Path, repo: str, text: str | None = None) -> Item:
    """Parse an item file (or `text`, about to be written there). Problems are collected in
    `errors`, never raised."""
    item = Item(repo=repo, name=path.stem, path=path)
    m = NAME_RE.match(path.stem)
    if not m:
        item.errors.append("file name must be NNN_name.md")
    elif m.group(1).isdigit():
        item.num = int(m.group(1))
    if amend_of(path) is not None:          # the queue would take it for an amendment
        item.errors.append("named like an amendment (.amend[.<tag>].md); rename it")
    try:
        if text is None:
            with open(path, "rb") as fh:
                mtime, raw = os.fstat(fh.fileno()).st_mtime_ns, fh.read()
            digest = hashlib.sha256(raw).hexdigest()        # as `util.file_hash`
            item.read = (digest, mtime, None)               # not UTF-8: no text
            text = raw.decode("utf-8-sig").replace("\r\n", "\n")
            item.read = (digest, mtime, text)
        meta, body = split_front_matter(text)
    except (FrontMatterError, OSError, UnicodeDecodeError) as exc:
        item.errors.append(str(exc))
        return item
    item.body = body.strip() + "\n"
    if not meta:
        item.errors.append("front-matter with at least `repo:` is required")
        return item
    unknown = set(meta) - FIELDS
    if unknown:
        item.errors.append(f"unknown front-matter fields: {sorted(unknown)}")
    if meta.get("repo") != repo:
        item.errors.append(f"`repo: {meta.get('repo')}` does not match queue folder `{repo}`")
    item.locks = _list(meta.get("locks"), "locks", item.errors)
    item.depends_on = _list(meta.get("depends_on"), "depends_on", item.errors)
    item.after_red = str(meta.get("after_red", "stop"))
    if item.after_red not in ("stop", "continue"):
        item.errors.append("`after_red` must be stop or continue")
    for flag in ("needs_planner", "readonly", "ultracode", "audit", "rules", "remote", "external_data"):
        value = meta.get(flag, False)
        if not isinstance(value, bool):
            item.errors.append(f"`{flag}` must be true or false")
        setattr(item, flag, bool(value))
    if "remote" not in meta:
        item.remote = None                              # the project's `[remote] default` decides
    if meta.get("max_hours") is not None:
        try:
            item.max_hours = float(meta["max_hours"])
            if item.max_hours <= 0:
                raise ValueError
        except (TypeError, ValueError):
            item.errors.append("`max_hours` must be a positive number")
    item.paths = _list(meta.get("paths"), "paths", item.errors)
    for glob in item.paths:
        if globs.invalid(glob):
            item.errors.append(f"`paths`: {glob!r} must be a relative glob inside the repo")
    if meta.get("stage") is not None:
        if not isinstance(meta["stage"], bool):
            item.errors.append("`stage` must be true or false")
        else:
            item.stage = meta["stage"]
    if meta.get("template") is not None:
        if canonical(meta["template"]) not in TEMPLATES:
            item.errors.append(f"`template` must be one of {', '.join(TEMPLATES)}")
        else:
            item.template = canonical(meta["template"])       # an old name runs the renamed text
    if meta.get("alongside") is not None:
        value = meta["alongside"]
        if not isinstance(value, str) or not value.strip() or "\n" in value.strip():
            item.errors.append("`alongside` must be one line on what this item touches")
        elif meta.get("template") is not None:
            # A template is repo-wide: it waits its turn (the exclusive ones run alone).
            item.errors.append("`alongside` is refused on a template item: templates are repo-wide and wait their turn")
        else:
            item.alongside = value.strip()
    if meta.get("needs_pick") is not None:
        item.needs_pick = pick_names(meta["needs_pick"], item.errors)
    if meta.get("images") is not None:
        item.images = image_names(meta["images"], item.errors)
    if meta.get("memory_gb") is not None:
        try:
            item.memory_gb = float(meta["memory_gb"])
            if item.memory_gb < 0:
                raise ValueError
        except (TypeError, ValueError):
            item.errors.append("`memory_gb` must be a number of GB (0: no budget)")
    if meta.get("config") is not None:
        if why := repo_config.shape(meta["config"]):
            item.errors.append(why)
        elif item.readonly:
            item.errors.append("`config` is refused on a readonly item: nothing of it lands")
        else:
            item.config = meta["config"]
    if meta.get("waits_for") is not None:
        if not isinstance(meta["waits_for"], str) or not WAITS_RE.match(meta["waits_for"].strip()):
            item.errors.append("`waits_for` must name one item of another project as <project>/<repo>/<NNN_name>")
        else:
            item.waits_for = meta["waits_for"].strip()
    if meta.get("model") is not None:
        value = str(meta["model"]).strip().lower()
        if meta.get("resume") is None:
            item.errors.append("`model` is for a resume item only (a new session takes the machine-wide "
                               "`model:` signal)")
        elif value not in MODELS:
            item.errors.append(f"`model` must be one of {', '.join(MODELS)}")
        else:
            item.model = value
    if meta.get("resume") is not None:
        _resume(item, meta)
    elif item.template in RESUME_TEMPLATES:
        item.errors.append(f"`template: {item.template}` needs `resume: <repo>/<NNN_name>`, the finished item it looks back on")
    if WATCH_RE.match(item.name) and item.template != "watch":
        item.errors.append("a `W<n>_` name is a watch item's; name the item NNN_name.md")
    if EMERGENCY_RE.match(item.name) and item.template != "emergency":
        item.errors.append("an `E<n>_` name is an emergency response's; name the item NNN_name.md")
    if not body.strip() and item.template is None:          # a template is a whole prompt
        item.errors.append("the prompt body is empty")
    return item


RESUME_TEMPLATES = ("self_audit",)     # the templates a resume item may use, and only it


def _resume(item: Item, meta: dict) -> None:
    """`resume: <repo>/<NNN_name>`, in its own repo: readonly, except a self-audit, which fixes
    what it finds and lands like any serial item (`readonly: true` keeps one a look only).
    Whether that item has finished with a session is the queue's to say (`resume.problem`)."""
    value = meta["resume"]
    repo, slash, name = str(value).partition("/") if isinstance(value, str) else ("", "", "")
    if not slash or not NAME_RE.match(name):
        item.errors.append("`resume` must name a finished item as <repo>/<NNN_name>")
        return
    if repo != item.repo:
        item.errors.append(f"`resume`: {value} is in another repo; queue the item in `{repo}`")
        return
    if meta.get("readonly") is False and item.template is None:
        item.errors.append("`readonly: false` is refused on a resume item: only a self-audit writes")
    if item.template is not None and item.template not in RESUME_TEMPLATES:
        item.errors.append(f"`template: {item.template}` is refused on a resume item (only "
                           f"{', '.join(RESUME_TEMPLATES)})")
    item.readonly = item.template is None or meta.get("readonly") is True
    item.resume_of = f"{repo}/{name}"


def front_repo(path: Path) -> str | None:
    """The `repo:` front-matter field of an item file (e.g. one in `proposed/`), or None."""
    try:
        meta, _ = split_front_matter(read_text(path))
    except (FrontMatterError, OSError, UnicodeDecodeError):
        return None
    repo = (meta or {}).get("repo")
    return str(repo) if repo is not None else None


def proposed(cfg) -> dict[str, Item]:
    """The held items (`proposed/`) of configured repos, by the id each takes when approved."""
    out = {}
    for p in item_files(cfg.path("proposed")):
        if (repo := front_repo(p)) in cfg.repos:
            out[f"{repo}/{p.stem}"] = parse(p, repo)
    return out


def number_matches(name: str, ref: str) -> bool:
    """`ref` (`NNN_name` or `NNN`, numerically) names the item `name`."""
    num = name.split("_", 1)[0]
    return name == ref or num == ref or (ref.isdigit() and num.isdigit() and int(num) == int(ref))


# An amendment to an item: `NNN_name.amend.md`, or `NNN_name.amend.<anything>.md` (`.amend.2.md`,
# a timestamp, ...) beside it in `queue/<repo>/`, applied in name order. Never an item file itself.
AMEND_RE = re.compile(r"^(.+?)\.amend(?:\.(.+))?$")


def amend_of(path: Path) -> tuple[str, int | str] | None:
    """(item name, order) for an amend file's path, or None for anything else: the order
    is 1 for `.amend.md`, N for `.amend.N.md`, else the free-form part."""
    m = AMEND_RE.match(path.stem) if path.suffix == ".md" else None
    if not m:
        return None
    tag = m.group(2) or "1"
    return m.group(1), int(tag) if tag.isdigit() else tag


def amend_key(order: int | str) -> tuple:
    """Name order of amend files, numbers compared as numbers: `.amend.md` < `.amend.2.md` <
    `.amend.10.md` < `.amend.20261020-1530.md`."""
    return tuple((0, int(c), "") if c.isdigit() else (1, 0, c) for c in re.split(r"(\d+)", str(order)) if c)


def item_files(folder: Path) -> list[Path]:
    """The item files in `folder`: every `*.md` but an amend file."""
    return [p for p in sorted(folder.glob("*.md")) if amend_of(p) is None] if folder.is_dir() else []


def find(folder: Path, ref: str) -> list[Path]:
    """The item files in `folder` that `ref` names."""
    return [p for p in item_files(folder) if number_matches(p.stem, ref)]


# A reorder renames `NNN_name.md` to `NNN_name<REORDER_TEMP><new name>` first, then to
# `<new name>.md`: the temp name is not `*.md`, so a crash never leaves a half-renamed
# file that looks like an item, and it names its own target for recovery.
REORDER_TEMP = ".reorder~"


def renumber(names: list[str]) -> list[str]:
    """New names for `names`, given in their new order: they take the sorted numbers they
    already hold (each number string keeps its own zero padding); the rest of each name stays."""
    nums = sorted((n.split("_", 1)[0] for n in names), key=int)
    return [f"{num}_{n.split('_', 1)[1]}" for num, n in zip(nums, names)]


def resolve_ref(ref: str, repo: str, known: list[str]) -> str | None:
    """`001_x`, `001`, `repo/001_x` or `repo/001` → a known item id, or None.

    A bare number matches numerically: YAML reads an unquoted `001` as the integer 1. A number
    two items share (a conductor-numbered watch or draw took one the planner also wrote) names
    neither: None, never a guess (`ref_matches` lists them).
    """
    found = ref_matches(ref, repo, known)
    return found[0] if len(found) == 1 else None


def ref_matches(ref: str, repo: str, known: list[str]) -> list[str]:
    """Every known item `ref` names: the one with its full name, else all with its number."""
    ref_repo, _, rest = ref.rpartition("/")
    ref_repo = ref_repo or repo
    out = []
    for item_id in known:
        r, _, name = item_id.partition("/")
        num = name.split("_", 1)[0]
        if r != ref_repo:
            continue
        if name == rest:
            return [item_id]
        if num == rest or (rest.isdigit() and num.isdigit() and int(num) == int(rest)):
            out.append(item_id)
    return out
