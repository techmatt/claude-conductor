"""The `[remote]` section of `conductor.toml`, read here only: `config.py` never sees it
(an unknown top-level table is ignored there), so deleting this module leaves config alone."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shlex
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path

CONFIG_NAME = "conductor.toml"
STATE = (".conductor", "remote")        # everything this module keeps, under the control folder
COMMAND = "farm-seeds"                  # the one command a `remote: true` item gets on its PATH
CONTROL_VAR = "CONDUCTOR_REMOTE_CONTROL"
ITEM_VAR = "CONDUCTOR_REMOTE_ITEM"      # the item's id, for the worker page
ACCENT = "#7c9cff"                      # the worker page's accent colour unless `accent` sets one
ACCENT_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
NOW_LINE = (".conductor", "now", "remote.line")   # the inbox's *Now* line while a worker is connected

KEYS = {"dir","native", "native_build", "build", "bundle_js", "fingerprint", "merge", "port", "bind",
        "token", "shard_seeds", "seed_seconds", "local_below_seconds", "lease_seconds", "fresh_seconds",
        "main_slots", "start_cores", "accent", "host", "default", "pin", "header", "range",
        "keep_jobs_days", "keep_jobs_gb", "keep_bundles", "keep_bundles_days", "keep_trees", "build_inputs"}
# Retention of `.conductor/remote/` (`retention.py`): farm-seeds' and the daemon's, never the broker's.
KEEP_KEYS = ("keep_jobs_days", "keep_jobs_gb", "keep_bundles", "keep_bundles_days", "keep_trees")
TOKEN_REQUEST = "remote-token"          # the request folder's suffix that takes a `token` line out (`retire_token`)
HIDDEN = "<token>"                      # the token's place in every URL written to a file (`Remote.link`)


class RemoteError(ValueError):
    pass


@dataclass
class Remote:
    control: Path
    native: list[str]                      # argv; `{first}` `{count}` `{out}` filled, a `{args}` element expanded
    fingerprint: list[str]                 # argv whose stdout (stripped) a worker must reproduce
    build: list[str] = field(default_factory=list)          # the wasm bundle build; `{bundle}` is its out dir
    native_build: list[str] = field(default_factory=list)   # run once before native shards (e.g. cargo build)
    bundle_js: str = "bundle.js"           # the bundle's ES module, exporting init (default), run, fingerprint
    dir: str = ""                        # the commands' folder inside the repo
    merge: str = "concat"                  # shard outputs, concatenated in seed order
    port: int = 8770
    bind: str = "0.0.0.0"
    token: str | None = None               # a `token` line in the tracked file: never used, taken out (`retire_token`)
    shard_seeds: int = 25
    seed_seconds: float = 0.05             # estimated native seconds per seed, for the size check
    local_below_seconds: float = 10.0      # a job estimated under this stays local
    lease_seconds: float | None = None     # None: each lease sized to its shard (Board.lease_for)
    fresh_seconds: float = 10.0            # a worker not heard from in this long is gone
    main_slots: int = 1                    # shards the main box runs at once
    start_cores: int = 4                   # a new browser worker's core count (remote-cores.md)
    accent: str = ACCENT                   # the worker page's accent colour (#rgb or #rrggbb)
    host: str = ""                         # the join URL's host: this PC's name unless set (an IP, say)
    project: str = ""                      # conductor.toml's `project` (else the control folder's name)
    default: bool = False                  # an item without `remote:` gets farm-seeds (unless readonly or a template)
    pin: bool = True                       # a farm runs from a farm tree pinned at its start (`tree.py`)
    header: list[str] = field(default_factory=list)   # argv printing the job's spec header (`{args}` `{first}` `{count}`): jobs/<id>/header
    range: str = "seeds"                   # what `{first}` `{count}` index: "seeds", or "cases"
    keep_jobs_days: float = 2.0            # job folders past this age are pruned (`retention.py`) ...
    keep_jobs_gb: float = 5.0              # ... and the oldest past this much in all
    keep_bundles: int = 20                 # wasm bundles: the newest this many ...
    keep_bundles_days: float = 3.0         # ... none older than this
    keep_trees: int = 3                    # farm trees no live process holds, past this many in all, are removed
    build_inputs: list[str] = field(default_factory=list)   # globs the builds read: bundles keyed on them (`inputs.py`)

    @property
    def state(self) -> Path:
        return self.control.joinpath(*STATE)

    def digest(self) -> str:
        """Settings identity: a broker started under other settings is replaced. The token
        counts as the one in effect: a new one replaces the broker."""
        d = asdict(self)
        d["control"], d["token"] = str(self.control), self.secret()
        d.pop("default")                   # items' business, not the broker's
        for key in ("pin", "header", "range", "build_inputs", *KEEP_KEYS):   # farm-seeds' own, and the daemon's retention
            d.pop(key)
        return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16]

    def secret(self) -> str:
        """The token in effect: `.conductor/remote/token`, untracked, generated once."""
        try:
            return (self.state / "token").read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return self.new_secret()

    def new_secret(self) -> str:
        self.state.mkdir(parents=True, exist_ok=True)
        token = secrets.token_urlsafe(18)
        tmp = self.state / "token.tmp"
        tmp.write_text(token + "\n", encoding="utf-8", newline="\n")
        os.replace(tmp, self.state / "token")
        return token

    def link(self, url: str) -> str:
        """A URL from `broker.json` or `status.json` with the token in its place: for a call or
        Matt's clipboard, never for a file, a log or an event."""
        return url.replace(HIDDEN, self.secret())


def _argv(where: str, value, required: bool) -> list[str]:
    if value is None and not required:
        return []
    if isinstance(value, str) and value.strip():
        try:
            return shlex.split(value)      # a list is safer for Windows paths
        except ValueError as exc:
            raise RemoteError(f"{CONFIG_NAME}: remote.{where}: {exc}") from None
    if isinstance(value, list) and value and all(isinstance(x, str) and x for x in value):
        return list(value)
    raise RemoteError(f"{CONFIG_NAME}: remote.{where} must be a command (a list of strings)")


def _toml(control: Path) -> dict:
    try:
        return tomllib.loads((Path(control) / CONFIG_NAME).read_text(encoding="utf-8-sig"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def load(control: Path) -> Remote | None:
    """The project's remote settings, or None when it has no `[remote]` section."""
    control = Path(control).resolve()
    data = _toml(control)
    table = data.get("remote")
    if not isinstance(table, dict):
        return None
    if unknown := set(table) - KEYS:
        raise RemoteError(f"{CONFIG_NAME}: remote: unknown keys {sorted(unknown)}")
    r = Remote(control=control, native=_argv("native", table.get("native"), True),
               fingerprint=_argv("fingerprint", table.get("fingerprint"), True),
               build=_argv("build", table.get("build"), False),
               native_build=_argv("native_build", table.get("native_build"), False),
               header=_argv("header", table.get("header"), False))
    project = data.get("project")
    r.project = project if isinstance(project, str) and project else control.name.removesuffix("-control")
    for key in ("dir", "merge", "bind", "token", "bundle_js", "accent", "host", "range"):
        if key in table:
            if not isinstance(table[key], str):
                raise RemoteError(f"{CONFIG_NAME}: remote.{key} must be a string")
            setattr(r, key, table[key])
    for key in ("default", "pin"):
        if key in table:
            if not isinstance(table[key], bool):
                raise RemoteError(f"{CONFIG_NAME}: remote.{key} must be true or false")
            setattr(r, key, table[key])
    if Path(r.dir).is_absolute() or ".." in Path(r.dir).parts:
        raise RemoteError(f"{CONFIG_NAME}: remote.dir must be a folder inside the repo")
    if not ACCENT_RE.match(r.accent):
        raise RemoteError(f"{CONFIG_NAME}: remote.accent must be a colour like \"#7c9cff\"")
    if r.range not in ("seeds", "cases"):
        raise RemoteError(f"{CONFIG_NAME}: remote.range must be \"seeds\" or \"cases\"")
    if r.merge != "concat":
        raise RemoteError(f"{CONFIG_NAME}: remote.merge: only \"concat\" (by seed) is supported")
    for key in ("port", "shard_seeds", "main_slots", "start_cores", "keep_bundles", "keep_trees"):
        if key in table:
            if (not isinstance(table[key], int) or isinstance(table[key], bool)
                    or table[key] < (0 if key == "port" else 1)):
                raise RemoteError(f"{CONFIG_NAME}: remote.{key} must be a whole number")
            setattr(r, key, table[key])
    for key in ("seed_seconds", "local_below_seconds", "lease_seconds", "fresh_seconds",
                "keep_jobs_days", "keep_jobs_gb", "keep_bundles_days"):
        if key in table:
            try:
                value = float(table[key])
                if value < 0:
                    raise ValueError
            except (TypeError, ValueError):
                unit = "seconds" if key.endswith("seconds") else "days" if key.endswith("days") else "GB"
                raise RemoteError(f"{CONFIG_NAME}: remote.{key} must be a number of {unit}") from None
            setattr(r, key, value)
    if "build_inputs" in table:
        from ..globs import invalid
        g = table["build_inputs"]
        if not isinstance(g, list) or not g or not all(isinstance(x, str) and x and not invalid(x) for x in g):
            raise RemoteError(f"{CONFIG_NAME}: remote.build_inputs must be a list of repo-relative globs")
        r.build_inputs = list(g)
    if "{out}" not in r.native:
        raise RemoteError(f"{CONFIG_NAME}: remote.native must hold `{{out}}` (and `{{first}}`, `{{count}}`)")
    if r.build and "{bundle}" not in " ".join(r.build):
        raise RemoteError(f"{CONFIG_NAME}: remote.build must write to `{{bundle}}`")
    return r


def fill(argv: list[str], **values: str) -> list[str]:
    """`{name}` placeholders filled; an element that is exactly `{args}` expands to the args list."""
    args = values.pop("args", [])
    out: list[str] = []
    for part in argv:
        if part == "{args}":
            out.extend(args)
            continue
        for k, v in values.items():
            part = part.replace("{" + k + "}", v)
        out.append(part)
    return out
