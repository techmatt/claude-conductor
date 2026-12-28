"""`conductor.toml` in the control folder, and the control folder's fixed layout."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import globs, portblocks, regen

CONFIG_NAME = "conductor.toml"

# Runtime folders and files under the control folder. All git-ignored; none is ever
# committed. A request may not target anything under these.
RUNTIME = (
    "queue", "proposed", "running", "done", "reports", "questions", "picks", "requests",
    "signals", "receipts", "inbox.md", "session.md", "review.md", "events.db", ".conductor",
    "remote-diag.md",          # remote workers' digest (docs/remote-diag.md); checked only where they run
)

REPO_KEYS = {"path", "worktrees", "stage", "main", "shared", "setup", "prose", "background", "push", "append_only",
             "doc_budget_exempt", "warning_checks", "rebuildable", "results", "worktree_skip", "search_skip", "regenerate", "images"}
DEFAULT_RESULTS = "experiments/results"     # where the full preamble files working papers
DEFAULT_IMAGES = "references/feedback"      # where an item's `images:` (Matt's pictures) are placed
DEFAULT_REBUILDABLE = ["target", "node_modules"]   # build output a kept worktree loses once reviewed (disk.py)

# Shared prose nearly every item touches: exempt from `paths`, merged textually.
DEFAULT_PROSE = ["CLAUDE.md", "README.md", "docs/**/*.md"]


class ConfigError(ValueError):
    pass


@dataclass
class RepoOptions:
    """Per-repo settings from a `[repos.<name>]` table; the short form `name = "path"`
    takes every default."""
    worktrees: bool = True       # false: run in the main checkout, one item at a time
    stage: bool = True           # stage the queue head while the repo is busy (needs worktrees)
    main: str = "main"           # the branch items are cut from and merged into
    push: bool = True            # push `main` to the remote after each merge (daemon_push); no remote: skipped quietly
    shared: list[str] = field(default_factory=list)      # untracked dirs junctioned into worktrees
    setup: list[str] = field(default_factory=list)       # shell commands run in a new worktree
    prose: list[str] = field(default_factory=lambda: list(DEFAULT_PROSE))   # globs outside `paths`
    background: list[str] = field(default_factory=list)  # command globs an executor always backgrounds
    append_only: list[str] = field(default_factory=list) # files rows are only appended to: merged by union on landing
    doc_budget_exempt: list[str] = field(default_factory=list)  # doc globs the digest's doc trim skips (generated docs)
    warning_checks: list[str] = field(default_factory=list)     # commands the preamble has an executor run for `warnings:`
    rebuildable: list[str] = field(default_factory=lambda: list(DEFAULT_REBUILDABLE))  # folder names trimmed from a reviewed kept worktree ([] off)
    worktree_skip: list[str] = field(default_factory=list)      # tracked-file globs new worktrees leave out (sparse)
    search_skip: list[str] = field(default_factory=list)        # globs `read` `repo`'s folder search leaves out (generated copies)
    results: str = DEFAULT_RESULTS   # committed working papers' folder; git-ignored or "out/keep": papers kept, not committed
    images: str = DEFAULT_IMAGES     # the folder an item's `images:` are copied into (docs/images.md)
    regenerate: regen.Regenerate | None = None   # generated files a rebase conflict in is regenerated, not red

    def is_prose(self, path: str) -> bool:
        return any(globs.matches(path, g) for g in self.prose)


@dataclass
class RunTarget:
    """A `[run.<name>]` table: a long-running server conductor starts on request (the
    `run:` signal) and whose URL it opens in the default browser."""
    name: str
    cwd: Path
    command: list[str] | str     # a string runs through the platform shell
    url: str                     # "" for a target without one: a job that opens nothing
    ready: str                   # the URL that must answer before `url` opens (default: url)
    ready_seconds: float = 60.0
    label: str = ""              # a tool's button text
    job: bool = False            # no url, or one on another host: a one-shot command, judged by its exit (targets.py)


RUN_KEYS = {"repo", "cwd", "command", "url", "ready", "ready_seconds"}
JOB_SECONDS = 1800.0            # a job's default ready_seconds: how long it may run
TOOL_KEYS = {"label", "run", "cwd", "url"}

MEMORY_KEYS = ("memory_sample_seconds", "memory_keep_hours", "memory_pressure_percent",
               "memory_pressure_free_gb", "memory_critical_percent", "memory_critical_free_gb",
               "memory_calm_seconds", "load_warn_free_threads", "load_warn_seconds", "load_tell_minutes",
               "memory_budget_gb")
NIGHT_KEYS = ("watch_check_minutes", "watch_quiet_minutes", "watch_every_minutes", "watch_planner_minutes",
              "watch_blocked_minutes", "watch_max_hours", "watch_stuck_minutes", "night_start_hour", "night_end_hour")
RETIRED_KEYS = {"backlog_night_hours"}     # keys no longer read: an old `[defaults]` line is ignored
GRACE_KEYS = ("design_grace_minutes", "planner_active_minutes")     # `grace.py`

# `[defaults]` refuses an unknown key, so a typo such as `auto_retro` is never silently ignored.
DEFAULT_KEYS = {"max_hours", "backstop_hours", "poll_seconds", "ask_default_minutes", "stage_minutes",
                "setup_minutes", "merge_minutes", "foreground_seconds", "toasts", "auto_retros",
                "emergency_response", "emergency_minutes", "api_retry_minutes", "api_retry_night_minutes",
                "doc_budget_kb", "state_budget_kb", "paged_budget_kb", "habits_budget_kb", "to_delete_days", *MEMORY_KEYS, *NIGHT_KEYS, *GRACE_KEYS,
                *RETIRED_KEYS}


@dataclass
class Config:
    control: Path
    project: str
    repos: dict[str, Path]
    repo_opts: dict[str, RepoOptions] = field(default_factory=dict)
    worktree_root: Path | None = None
    locks: set[str] = field(default_factory=set)
    max_hours: float = 2.0           # night-shift sizing of an item that sets none; never its kill
    backstop_hours: float = 8.0      # the kill of an item with no `max_hours`: ends a hung run, not a budget
    poll_seconds: float = 2.0
    ask_default_minutes: float = 10.0
    stage_minutes: float = 30.0
    setup_minutes: float = 10.0
    merge_minutes: float = 10.0      # a merge executor resolving a prose conflict
    foreground_seconds: float = 60.0  # an executor's foreground shell call moves to the background after this (0: off)
    toasts: bool = True
    doc_budget_kb: float = 15.0      # a tracked repo doc past this shows **due** in the digest (session.doc_facts)
    state_budget_kb: float = 15.0    # `state.md` past this: receipt warning, **due** split state or trim state (session.state_size)
    paged_budget_kb: float = 15.0    # `paged.md` past this: receipt warning, **due** trim paged (session.state_size)
    habits_budget_kb: float = 6.0    # `habits.md` past this: receipt warning, **due** trim habits
    to_delete_days: float = 7.0      # a repo's `_to_delete/<date>/` folder is purged past this age (picks.purge)
    auto_retros: bool = True         # conductor queues a due workflow retro itself (daemon_retros, docs/retros.md)
    emergency_response: bool = True  # an item-level red first gets an emergency response item (daemon_emergency)
    emergency_minutes: float = 45.0  # its time cap
    api_retry_minutes: list[float] = field(default_factory=lambda: [2.0, 10.0, 30.0])  # waits before each API retry (docs/api-retry.md)
    api_retry_night_minutes: float = 90.0   # the last retry's wait at least this in the night shift's hours
    # Memory (`memory.py`): sampled every N seconds (0: off); a level is commit at or over
    # a percent of its limit, or free RAM at or under a size (0 turns either off).
    memory_sample_seconds: float = 30.0
    memory_keep_hours: float = 24.0
    # Free RAM is the main signal: an auto-managed page file grows the commit limit on
    # demand, so commit can sit near 90% through an ordinary test run.
    memory_pressure_percent: float = 90.0
    memory_pressure_free_gb: float = 3.0
    memory_critical_percent: float = 95.0
    memory_critical_free_gb: float = 1.5
    memory_calm_seconds: float = 300.0   # a level falls only after the box stays clear this long
    memory_budget_gb: float = 0.0        # each item's own budget (its preamble says it, a sample past it tells it); 0 off
    # The load warning (`daemon_memory._check_load`, docs/memory.md): under this many threads
    # free for this long logs `load_high`, again every N minutes; an item causing it is told at most as often.
    load_warn_free_threads: float = 2.0
    load_warn_seconds: float = 180.0
    load_tell_minutes: float = 15.0
    # The night shift (`daemon_watch.py`, docs/night-shift.md).
    watch_check_minutes: float = 5.0     # the daemon's stall check (no tokens; 0: off)
    watch_quiet_minutes: float = 15.0    # a running item with no progress line this long is flagged
    watch_every_minutes: float = 0.0     # a routine watch this often while any item runs (0: only on flags)
    watch_planner_minutes: float = 30.0  # no watch item within this long of a planner signal or request
    watch_blocked_minutes: float = 15.0  # a blocking question unanswered this long launches a watch (0: never)
    watch_max_hours: float = 0.5         # a watch item's max_hours
    watch_stuck_minutes: float = 15.0    # silent this long after a watch's `stuck:` tell: killed red (0: never)
    night_start_hour: float = 18.0       # the night: from this local hour ...
    night_end_hour: float = 8.0          # ... to this one (the next morning when it is smaller)
    # Design grace (`grace.py`): an item with an open design question holds its finish up to
    # this long for the answer (0: off), only while the planner read or wrote within the second.
    design_grace_minutes: float = 10.0
    planner_active_minutes: float = 5.0
    command: list[str] = field(default_factory=lambda: ["claude"])
    args: list[str] = field(default_factory=list)
    targets: dict[str, RunTarget] = field(default_factory=dict)
    tools: dict[str, RunTarget] = field(default_factory=dict)   # `[tools.<name>]` (`targets.ToolRunner`)
    open_roots: list[Path] = field(default_factory=list)   # more folders `open:` may act in
    write_roots: list[Path] = field(default_factory=list)  # folders outside the repos items may write (preambles)
    data: dict[str, Path] = field(default_factory=dict)    # `[data]` name = a file or folder outside git `read` serves
    links: dict[str, str] = field(default_factory=dict)    # `[links]` name = URL, first in session.md
    display_name: str = ""     # `display_name`: how Matt's chat titles name it ("AIcomplete"); `name` falls back
    ports: range | None = None  # `ports = "5260-5279"`: this project's port block (portblocks.py)

    @property
    def name(self) -> str:
        """The project as a chat title names it: `display_name`, else `project` capitalised."""
        return self.display_name or self.project[:1].upper() + self.project[1:]

    # Layout ---------------------------------------------------------------
    def path(self, *parts: str) -> Path:
        return self.control.joinpath(*parts)

    @property
    def events_db(self) -> Path:
        return self.path("events.db")

    @property
    def state_dir(self) -> Path:
        return self.path(".conductor")

    def opts(self, repo: str) -> RepoOptions:
        return self.repo_opts.get(repo) or RepoOptions()

    def worktree(self, repo: str, name: str) -> Path:
        return (self.worktree_root or self.control.parent / f"{self.project}-worktrees") / repo / name

    def report_path(self, repo: str, name: str) -> Path:
        return self.path("reports", f"{repo}__{name}.md")

    def rel(self, path: Path) -> str:
        """Path relative to the control folder when inside it, else absolute; `/` separators."""
        try:
            return path.resolve().relative_to(self.control.resolve()).as_posix()
        except ValueError:
            return path.resolve().as_posix()


def check_repo_name(name: str) -> None:
    if not name or "__" in name or "/" in name or "\\" in name:
        raise ConfigError(f"{CONFIG_NAME}: repo name {name!r} may not be empty or contain '__' or slashes")


def _resolve(control: Path, value: str) -> Path:
    p = Path(value)
    return (p if p.is_absolute() else control / p).resolve()


def _repo_options(name: str, table: dict) -> RepoOptions:
    where = f"{CONFIG_NAME}: repos.{name}"
    unknown = set(table) - REPO_KEYS
    if unknown:
        raise ConfigError(f"{where}: unknown keys {sorted(unknown)}")
    opts = RepoOptions()
    for key in ("worktrees", "stage", "push"):
        if key in table:
            if not isinstance(table[key], bool):
                raise ConfigError(f"{where}.{key} must be true or false")
            setattr(opts, key, table[key])
    if "main" in table:
        if not isinstance(table["main"], str) or not table["main"]:
            raise ConfigError(f"{where}.main must be a branch name")
        opts.main = table["main"]
    for key in ("results", "images"):
        if key in table:
            rel = table[key]
            if not isinstance(rel, str) or not rel.strip("/") or Path(rel).is_absolute() or ".." in Path(rel).parts:
                raise ConfigError(f"{where}.{key} must be a folder inside the repo")
            setattr(opts, key, rel.replace("\\", "/").strip("/"))
    for key in ("shared", "setup", "prose", "background", "append_only", "doc_budget_exempt", "warning_checks",
                "rebuildable", "worktree_skip", "search_skip"):
        value = table.get(key, getattr(opts, key))
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list) or not all(isinstance(x, str) and x for x in value):
            raise ConfigError(f"{where}.{key} must be a list of strings")
        setattr(opts, key, value)
    for rel in opts.shared:
        p = Path(rel)
        if p.is_absolute() or ".." in p.parts:
            raise ConfigError(f"{where}.shared: {rel!r} must be a path inside the repo")
    for name in opts.rebuildable:
        if any(c in name for c in "/\\:*?") or name in (".", "..", ".git", "out"):
            raise ConfigError(f"{where}.rebuildable: {name!r} must be a folder name (like \"target\"), not a path")
    if "regenerate" in table:
        try:
            opts.regenerate = regen.parse(f"{where}.regenerate", table["regenerate"])
        except ValueError as exc:
            raise ConfigError(str(exc)) from None
    opts.worktree_skip = [g.replace("\\", "/").lstrip("/") for g in opts.worktree_skip]
    for glob in opts.worktree_skip:
        if glob.startswith(("!", "#")) or glob.endswith("/"):
            raise ConfigError(f"{where}.worktree_skip: {glob!r} must be a glob of files (like \"a/**/*.png\")")
    for key in ("prose", "append_only", "doc_budget_exempt", "worktree_skip", "search_skip"):
        for glob in getattr(opts, key):
            if globs.invalid(glob):
                raise ConfigError(f"{where}.{key}: {glob!r} must be a relative glob inside the repo")
    return opts


def _num(table: dict, key: str, default: float) -> float:
    """A number, or a ConfigError naming the key (never a bare ValueError a request lets escape)."""
    value = table.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{CONFIG_NAME}: defaults.{key} must be a number")
    return float(value)


def _nums(table: dict, key: str, default: list) -> list[float]:
    value = table.get(key, default)
    if not isinstance(value, list) or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in value):
        raise ConfigError(f"{CONFIG_NAME}: defaults.{key} must be a list of numbers")
    return [float(x) for x in value]


def _flag(table: dict, key: str, default: bool) -> bool:
    value = table.get(key, default)
    if not isinstance(value, bool):
        raise ConfigError(f"{CONFIG_NAME}: defaults.{key} must be true or false")
    return value


def _is_command(value) -> bool:
    return (isinstance(value, str) and bool(value.strip())) or (
        isinstance(value, list) and bool(value) and all(isinstance(x, str) and x for x in value))


def _tool_cwd(where: str, repos: dict[str, Path], value) -> Path:
    """`<repo>` or `<repo>/<subfolder>`; left out, the project's only repo."""
    if value is None:
        if len(repos) > 1:
            raise ConfigError(f"{where}: `cwd` (a repo name) is required with several repos")
        value = next(iter(repos))
    if not isinstance(value, str) or not value:
        raise ConfigError(f"{where}.cwd must be a repo name, with an optional subfolder")
    repo, _, sub = value.replace("\\", "/").partition("/")
    if repo not in repos:
        raise ConfigError(f"{where}.cwd: {repo!r} is not in [repos]")
    if Path(sub).is_absolute() or ".." in Path(sub).parts:
        raise ConfigError(f"{where}.cwd: {sub!r} must be a folder inside the repo")
    return repos[repo] / sub


def _tools(repos: dict[str, Path], raw) -> dict[str, RunTarget]:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or not all(isinstance(t, dict) for t in raw.values()):
        raise ConfigError(f"{CONFIG_NAME}: `tools` must be tables `[tools.<name>]`")
    out = {}
    for name, table in raw.items():
        where = f"{CONFIG_NAME}: tools.{name}"
        if not name or any(c in name for c in " /\\:"):
            raise ConfigError(f"{where}: a tool name may not be empty or hold spaces, slashes or colons")
        if unknown := set(table) - TOOL_KEYS:
            raise ConfigError(f"{where}: unknown keys {sorted(unknown)}")
        if not _is_command(table.get("run")):
            raise ConfigError(f"{where}.run must be a shell command string or a list of strings")
        url = table.get("url")
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            raise ConfigError(f"{where}.url must be an http(s) URL")
        label = table.get("label", name)
        if not isinstance(label, str) or not label.strip():
            raise ConfigError(f"{where}.label must be a string")
        out[name] = RunTarget(name, _tool_cwd(where, repos, table.get("cwd")), table["run"], url, url, label=label)
    return out


def _targets(control: Path, repos: dict[str, Path], raw) -> dict[str, RunTarget]:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or not all(isinstance(t, dict) for t in raw.values()):
        raise ConfigError(f"{CONFIG_NAME}: `run` must be tables `[run.<name>]`")
    out = {}
    for name, table in raw.items():
        where = f"{CONFIG_NAME}: run.{name}"
        if not name or any(c in name for c in " /\\:"):
            raise ConfigError(f"{where}: a target name may not be empty or hold spaces, slashes or colons")
        if unknown := set(table) - RUN_KEYS:
            raise ConfigError(f"{where}: unknown keys {sorted(unknown)}")
        if ("repo" in table) == ("cwd" in table):
            raise ConfigError(f"{where}: give exactly one of `repo` (a repo name) or `cwd` (a folder)")
        if "repo" in table:
            if table["repo"] not in repos:
                raise ConfigError(f"{where}.repo: {table['repo']!r} is not in [repos]")
            cwd = repos[table["repo"]]
        elif isinstance(table["cwd"], str) and table["cwd"]:
            cwd = _resolve(control, table["cwd"])
        else:
            raise ConfigError(f"{where}.cwd must be a path string")
        command = table.get("command")
        if not _is_command(command):
            raise ConfigError(f"{where}.command must be a shell command string or a list of strings")
        urls = {}
        if "url" not in table and "ready" in table:
            raise ConfigError(f"{where}.ready needs a `url` (a target without one is a job, judged by its exit)")
        for key in ("url", "ready") if "url" in table else ():    # no url: a job that opens nothing
            value = table.get(key, table.get("url"))
            if not isinstance(value, str) or not value.startswith(("http://", "https://")):
                raise ConfigError(f"{where}.{key} must be an http(s) URL")
            urls[key] = value
        urls.setdefault("url", ""), urls.setdefault("ready", "")
        job = not portblocks.is_local(urls["ready"])    # a deploy to a site, or no url: nothing local to answer
        try:
            ready_seconds = float(table.get("ready_seconds", JOB_SECONDS if job else 60))
            if ready_seconds <= 0:
                raise ValueError
        except (TypeError, ValueError):
            raise ConfigError(f"{where}.ready_seconds must be a positive number") from None
        out[name] = RunTarget(name, cwd, command, urls["url"], urls["ready"], ready_seconds, job=job)
    return out


def _declared_ports(cfg: Config, data: dict) -> list[tuple[str, int]]:
    """Every local port the config names, with where: run targets' and tools' URLs, a
    command's `--port N`, `[remote] port` (its default when left out)."""
    out = []
    for kind, table in (("run", cfg.targets), ("tools", cfg.tools)):
        for t in table.values():
            urls = dict.fromkeys((t.url, t.ready))
            out += [(f"{kind}.{t.name}", p) for u in urls if (p := portblocks.local_port(u))]
            out += [(f"{kind}.{t.name} command", p) for p in portblocks.command_ports(t.command)]
    remote = data.get("remote")
    if isinstance(remote, dict):
        port = remote.get("port", portblocks.REMOTE_DEFAULT_PORT)
        if isinstance(port, int) and port:
            out.append(("[remote] port" + ("" if "port" in remote else " (its default)"), port))
    return list(dict.fromkeys(out))


def load(control: Path, claim: bool = True) -> Config:
    """Load and check `control`'s conductor.toml; `claim` records its port block in the
    machine's registry (portblocks.py)."""
    control = Path(control).resolve()
    cfg_file = control / CONFIG_NAME
    if not cfg_file.is_file():
        raise ConfigError(f"no {CONFIG_NAME} in {control}")
    return parse(control, cfg_file.read_text(encoding="utf-8-sig"), claim)


def parse(control: Path, text: str, claim: bool = False) -> Config:
    """`text` as `control`'s conductor.toml: a request's new copy is checked here before it applies."""
    control = Path(control).resolve()
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{CONFIG_NAME}: {exc}") from exc

    project = data.get("project")
    if not isinstance(project, str) or not project:
        raise ConfigError(f"{CONFIG_NAME}: `project` (string) is required")
    raw_repos = data.get("repos")
    if not isinstance(raw_repos, dict) or not raw_repos:
        raise ConfigError(f"{CONFIG_NAME}: `[repos]` needs at least one name = path")
    repos: dict[str, Path] = {}
    repo_opts: dict[str, RepoOptions] = {}
    for name, value in raw_repos.items():
        check_repo_name(name)
        opts = RepoOptions()
        if isinstance(value, dict):
            value, opts = value.get("path"), _repo_options(name, value)
        if not isinstance(value, str):
            raise ConfigError(f"{CONFIG_NAME}: repos.{name} must be a path string or a table with `path`")
        repos[name] = _resolve(control, value)
        repo_opts[name] = opts

    root = data.get("worktree_root", f"../{project}-worktrees")
    if not isinstance(root, str) or not root:
        raise ConfigError(f"{CONFIG_NAME}: `worktree_root` must be a path string")
    worktree_root = _resolve(control, root)
    for owner in (control, *repos.values()):
        if worktree_root == owner or worktree_root.is_relative_to(owner):
            raise ConfigError(f"{CONFIG_NAME}: worktree_root {worktree_root} must be outside every repo "
                              f"and the control folder (it is inside {owner})")

    locks = data.get("locks", [])
    if not isinstance(locks, list) or not all(isinstance(x, str) for x in locks):
        raise ConfigError(f"{CONFIG_NAME}: `locks` must be a list of names")
    clash = set(locks) & set(repos)
    if clash:
        raise ConfigError(f"{CONFIG_NAME}: lock names clash with repo names: {sorted(clash)}")

    open_roots = data.get("open_roots", [])
    if not isinstance(open_roots, list) or not all(isinstance(x, str) and x for x in open_roots):
        raise ConfigError(f"{CONFIG_NAME}: `open_roots` must be a list of folder paths")
    write_roots = data.get("write_roots", open_roots)      # unset: the open_roots ([] names none)
    if not isinstance(write_roots, list) or not all(isinstance(x, str) and x for x in write_roots):
        raise ConfigError(f"{CONFIG_NAME}: `write_roots` must be a list of folder paths")

    links = data.get("links", {})
    if not isinstance(links, dict) or not all(isinstance(v, str) and v.strip() for v in links.values()):
        raise ConfigError(f"{CONFIG_NAME}: `[links]` must be name = URL strings")

    files = data.get("data", {})
    if not isinstance(files, dict) or not all(isinstance(v, str) and v.strip() for v in files.values()) or any(
            not n or any(c in n for c in "/\\: ") for n in files):
        raise ConfigError(f"{CONFIG_NAME}: `[data]` must be name = path strings, a name without spaces or slashes")

    display_name = data.get("display_name", "")
    if not isinstance(display_name, str):
        raise ConfigError(f"{CONFIG_NAME}: `display_name` must be a string")

    defaults = data.get("defaults", {})
    if not isinstance(defaults, dict):
        raise ConfigError(f"{CONFIG_NAME}: `[defaults]` must be a table")
    if unknown := sorted(set(defaults) - DEFAULT_KEYS):     # as every other table does
        raise ConfigError(f"{CONFIG_NAME}: [defaults]: unknown keys {unknown}")
    executor = data.get("executor", {})
    command = executor.get("command", ["claude"])
    if isinstance(command, str):
        command = [command]
    try:
        block = portblocks.parse(data["ports"]) if "ports" in data else None
    except portblocks.BlockError as exc:
        raise ConfigError(f"{CONFIG_NAME}: {exc}") from None
    cfg = Config(
        control=control,
        project=project,
        repos=repos,
        repo_opts=repo_opts,
        worktree_root=worktree_root,
        locks=set(locks),
        max_hours=_num(defaults, "max_hours", 2.0),
        backstop_hours=_num(defaults, "backstop_hours", 8.0),
        poll_seconds=_num(defaults, "poll_seconds", 2.0),
        ask_default_minutes=_num(defaults, "ask_default_minutes", 10.0),
        stage_minutes=_num(defaults, "stage_minutes", 30.0),
        setup_minutes=_num(defaults, "setup_minutes", 10.0),
        merge_minutes=_num(defaults, "merge_minutes", 10.0),
        foreground_seconds=_num(defaults, "foreground_seconds", 60.0),
        toasts=_flag(defaults, "toasts", True),
        auto_retros=_flag(defaults, "auto_retros", True),
        emergency_response=_flag(defaults, "emergency_response", True),
        emergency_minutes=_num(defaults, "emergency_minutes", 45.0),
        api_retry_minutes=_nums(defaults, "api_retry_minutes", [2, 10, 30]),
        api_retry_night_minutes=_num(defaults, "api_retry_night_minutes", 90.0),
        doc_budget_kb=_num(defaults, "doc_budget_kb", 15.0),
        state_budget_kb=_num(defaults, "state_budget_kb", 15.0),
        paged_budget_kb=_num(defaults, "paged_budget_kb", 15.0),
        habits_budget_kb=_num(defaults, "habits_budget_kb", 6.0),
        to_delete_days=_num(defaults, "to_delete_days", 7.0),
        **{k: _num(defaults, k, getattr(Config, k)) for k in MEMORY_KEYS + NIGHT_KEYS + GRACE_KEYS},
        command=[str(x) for x in command],
        args=[str(x) for x in executor.get("args", [])],
        targets=_targets(control, repos, data.get("run")),
        tools=_tools(repos, data.get("tools")),
        open_roots=[_resolve(control, x) for x in open_roots],
        write_roots=[_resolve(control, x) for x in write_roots],
        data={k: _resolve(control, v) for k, v in files.items()},
        links={str(k): v.strip() for k, v in links.items()},
        display_name=display_name.strip(),
        ports=block,
    )
    try:
        portblocks.check(control, project, block, _declared_ports(cfg, data), claim)
    except portblocks.BlockError as exc:
        raise ConfigError(f"{CONFIG_NAME}: {exc}") from None
    return cfg
