"""An item's `config:` front-matter (docs/items.md, *Config on landing*): `conductor.toml` values its
repo's later items need, which the daemon sets when the item lands, so a new repo's queue runs
on without a planner turn. Only `KEYS`: nothing here can loosen a guard (`write_roots`, executor
arguments, another repo). It adds keys and tables and never changes one already set: that is
`edit_state`'s.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from .config import CONFIG_NAME, Config, ConfigError, parse

LISTS = ("shared", "setup")     # keys of the item's own `[repos.<name>]` table
RUN = "run"                     # `[run.<name>]` tables, in the item's repo
KEYS = (*LISTS, RUN)
RUN_KEYS = ("command", "url", "ready", "ready_seconds")     # `repo` is the item's; `cwd` could name any folder
BARE_RE = re.compile(r"[A-Za-z0-9_-]+")


def shape(value) -> str | None:
    """Why an item's `config:` isn't one, or None. What it holds is checked by `problem`."""
    if not isinstance(value, dict) or not value:
        return f"`config` must be a table of {', '.join(KEYS)}"
    if other := sorted(str(k) for k in value if k not in KEYS):
        return (f"`config` may set only {', '.join(KEYS)}, not {', '.join(other)}: any other {CONFIG_NAME} key is "
                "a planner edit (`edit_state`)")
    for key in LISTS:
        if key in value and not (isinstance(value[key], list) and value[key]
                                 and all(isinstance(x, str) and x for x in value[key])):
            return f"`config`: {key} must be a list of strings"
    if RUN in value:
        run = value[RUN]
        if not isinstance(run, dict) or not run or not all(isinstance(t, dict) for t in run.values()):
            return "`config`: run must be tables, `run: {dev: {command: npm run dev, url: http://localhost:5260}}`"
        for name, table in run.items():
            if other := sorted(str(k) for k in table if k not in RUN_KEYS):
                return f"`config`: run.{name} may set only {', '.join(RUN_KEYS)}, not {', '.join(other)}"
    return None


def _toml(value) -> str:
    """A string, number or list of strings as TOML (JSON's forms of them are valid TOML)."""
    return json.dumps(value, ensure_ascii=False)


def _key(name: str) -> str:
    return name if BARE_RE.fullmatch(name) else _toml(name)


def _with_repo_keys(lines: list[str], repo: str, new: dict) -> list[str]:
    """`lines` with `new` (key: list) set for `repo`, in whichever form the file gives it: a
    `[repos.<name>]` table, or one line under `[repos]` (`name = "path"` or `{ path = … }`)."""
    names = rf"(?:{re.escape(repo)}|\"{re.escape(repo)}\"|'{re.escape(repo)}')"
    for i, ln in enumerate(lines):
        if re.match(rf"\s*\[\s*repos\s*\.\s*{names}\s*\]", ln):
            return [*lines[:i + 1], *(f"{k} = {_toml(v)}" for k, v in new.items()), *lines[i + 1:]]
    pairs = ", ".join(f"{k} = {_toml(v)}" for k, v in new.items())
    inside = False
    for i, ln in enumerate(lines):
        if re.match(r"\s*\[", ln):
            inside = bool(re.match(r"\s*\[\s*repos\s*\]", ln))
        elif inside and (m := re.match(rf"(\s*{names}\s*=\s*)(\"[^\"]*\"|'[^']*'|\{{.*\}})(.*)$", ln)):
            was = m[2]
            table = f"{was[:-1].rstrip().rstrip(',')}, {pairs} }}" if was.startswith("{") else f"{{ path = {was}, {pairs} }}"
            return [*lines[:i], f"{m[1]}{table}{m[3]}", *lines[i + 1:]]
    raise ConfigError(f"no line for repo {repo} found in {CONFIG_NAME}")


def updated(text: str, repo: str, config: dict) -> str:
    """`text` (conductor.toml) with `config` set for `repo`, comments and layout kept; the same text
    when all of it is there already. Raises ConfigError for a key already set otherwise."""
    data = tomllib.loads(text)
    table = data["repos"][repo]
    table = table if isinstance(table, dict) else {"path": table}
    runs = data.get(RUN) or {}
    want_runs = {str(n): {"repo": repo, **t} for n, t in (config.get(RUN) or {}).items()}
    clash = [f"repos.{repo}.{k}" for k in LISTS if k in config and table.get(k, config[k]) != config[k]]
    clash += [f"run.{n}" for n, t in want_runs.items() if runs.get(n, t) != t]
    if clash:
        raise ConfigError(f"{', '.join(clash)} already set otherwise in {CONFIG_NAME}; change it with `edit_state`")
    new = {k: config[k] for k in LISTS if k in config and k not in table}
    add_runs = {n: t for n, t in want_runs.items() if n not in runs}
    if not new and not add_runs:
        return text
    lines = text.splitlines()
    if new:
        lines = _with_repo_keys(lines, repo, new)
    for name, t in add_runs.items():
        lines += ["", f"[run.{_key(name)}]", *(f"{k} = {_toml(v)}" for k, v in t.items())]
    out = "\n".join(lines) + "\n"
    # The edit is textual, so it is read back: exactly the old data and the new values, or refused.
    expect = {**data, "repos": {**data["repos"], repo: {**table, **new}}}
    if add_runs:
        expect[RUN] = {**runs, **add_runs}
    try:
        got = tomllib.loads(out)
    except tomllib.TOMLDecodeError:
        got = None
    if got is not None and not isinstance(got["repos"].get(repo), dict):
        got["repos"][repo] = {"path": got["repos"].get(repo)}
    if got != expect:
        raise ConfigError(f"{CONFIG_NAME}'s layout can't take `config` for {repo}; set it with `edit_state`")
    return out


def new_text(control: Path, repo: str, config: dict) -> str | None:
    """The control folder's conductor.toml with `config` set and checked to load; None when it holds
    it all already. Raises ConfigError with the reason."""
    text = (Path(control) / CONFIG_NAME).read_text(encoding="utf-8-sig")
    out = updated(text, repo, config)
    if out == text:
        return None
    parse(control, out)
    return out


def problem(cfg: Config, repo: str, config: dict) -> str | None:
    """Why a queued item's `config` could not be set as conductor.toml stands, or None."""
    try:
        new_text(cfg.control, repo, config)
    except (ConfigError, tomllib.TOMLDecodeError, OSError, UnicodeDecodeError, KeyError) as exc:
        return f"`config`: {exc}"
    return None


def lines(repo: str, config: dict) -> list[str]:
    """What it sets, a line a key, for the item's prompt."""
    out = [f"- `[repos.{repo}]` {k} = {_toml(config[k])}" for k in LISTS if k in config]
    return out + [f"- `[run.{n}]` " + ", ".join(f"{k} = {_toml(v)}" for k, v in t.items())
                  for n, t in (config.get(RUN) or {}).items()]
