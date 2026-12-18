"""Remote workers (opt-in, removable; docs/remote-workers.md).

The rest of conductor reaches this package through four hooks only, each a no-op unless
the project's `conductor.toml` has a `[remote]` section (or, for `launch_hold`, an item
says `remote: true`), and none able to raise:

- `start_broker`, from `Daemon.startup`: the broker process (`broker.py`), and a request
  pinning a generated token into `[remote]` (`pin_token`);
- `keep_broker`, from `Daemon.tick`: a broker that died is started again (checked every
  `KEEP_SECONDS`), and a section added or changed since gets its token pinned;
- `launch_hold`, from `state._hold`: a `remote: true` item holds while its project has no
  loadable `[remote]` (160);
- `item_launch`, from `_start_exec` for an item `wants` says farms (`remote: true`, or no
  `remote:` under `[remote] default = true`): the `farm-seeds` command on its PATH, and one
  paragraph naming it at the end of its prompt; there too `launch_alone` (161), the toast
  when no worker is joined, also appended to the prompt (184); `item_no_farm` (184) for any
  other item: a `farm-seeds` that only says it has no farm;
- `farms_cases`, from the executor's preamble: a `range = "cases"` project gets no
  seed-ledger line (161).

The app imports `app.py` (its chip and Workers tab) if it is there, and shows nothing for a
project without `[remote]`. Deleting this folder, those hooks, that import (and
`remote` in `items.FIELDS`) and the `[remote]` sections removes the feature.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

KEEP_SECONDS = 10.0
STATUS_STALE_SECONDS = 10.0      # status.json older than this: no broker serving (as `app.STALE_SECONDS`)
_watch: dict[str, tuple[float, bool]] = {}     # control -> (next check, the broker was up at the last)

PARAGRAPH = """
## Remote workers

`farm-seeds <first seed> <count> <out file> [args…]` is on your PATH for this item. It runs this
project's seeded job ({native}, in `{folder}`) for that seed range and leaves at `<out file>`
exactly what that command would, spread over any remote workers that are connected (locally when
none is). Run seeded batches through it, not the native command. While this box is loaded the
broker gives a joined worker every shard it can take, two farms at once included: leave placement
to it. Its last stderr line says where
the shards ran; its first, the commit the native exe is built from. Commit before you farm a change:
a project's build may take only committed code (aicomplete 204 ran every read natively); on a dirty
tree it warns (`farm-seeds: warning: uncommitted changes`). `farm-seeds --at <commit> <first seed> …`
builds and farms that commit instead, not your working tree: a paired read's older side farms too.
`--at HEAD` reads HEAD when that farm-seeds starts: for a queue of runs (arms), pin each sha once
with `git rev-parse` when you queue them, so a commit made mid-queue changes no later run.
To stop a run, `farm-seeds --cancel`
(this item's runs): it closes the broker job and kills the native shards, which killing the shell
may not. If the broker drops out mid-job, it finishes the remaining shards on the main box and
says so (`farm-seeds: the broker dropped out mid-job ...`): a slower run, not a failure.
Workers are Matt's to join: with none joined, farm anyway (the main box runs it), or `ask` him
(`design: true`, default: run locally) to open the worker page. Never set workers up through
conductor (no daemon or broker start, no token pin, no request); a headless browser worker on this
box is fine only if starting it writes nothing in the control folder.
"""
CASES = """In this project `<first seed> <count>` index cases, not seeds (`[remote] range = "cases"`):
farming them spends no seeds, and no seed ledger takes them.
"""
# 184 (helium-hustle 378): the no-worker notice reached only Matt, so every farm ran on the main box.
ALONE = """**No remote worker had joined at launch**: farms run on the main box alone until one does.
Before a farm over ~15 minutes, `ask` Matt (`design: true`, default: run locally) to {where}.
"""
# 184 (helium-hustle 381, exit 127): an item without the farm still finds `farm-seeds`, saying why.
NO_FARM = ("farm-seeds: this item runs without the farm (no `remote: true`, and its prompt names no "
           "farm-seeds); run the native command directly at your thread cap, and say in the report "
           "that the farm was missing so the planner can add `remote: true`.")
FARM_NAME_RE = re.compile(r"farm-seeds|\bremote workers?\b", re.IGNORECASE)   # as planner_mcp.FARM_RE


def start_broker(control: Path, warn, repos: dict | None = None) -> None:
    """At daemon start: the broker for a project with `[remote]`, unless one under the same
    settings is already serving (a daemon restart keeps it). `warn(note)` logs a problem;
    nothing here can stop the daemon starting. With `repos`, the contract is checked too
    (`contract.py`, 175: a dead one warns)."""
    if repos:
        from . import contract
        contract.check(control, repos, warn, start=True)
    try:
        _watch[str(control)] = (time.monotonic() + KEEP_SECONDS, True)
        if (r := _start_broker(control, warn)[1]) is not None:
            pin_token(r)
    except Exception as exc:                     # noqa: BLE001 - the daemon starts regardless
        warn(f"remote workers: the broker did not start ({exc!r}); remote: true items run locally")


def keep_broker(control: Path, warn, repos: dict | None = None) -> None:
    """Each daemon tick, at most every KEEP_SECONDS: a broker that is gone (killed, crashed)
    is started again; one warning when it had been up, none while it never comes up. With
    `repos`, a commit touching what the contract names re-checks it (`contract.py`)."""
    if repos:
        from . import contract
        contract.check(control, repos, warn)
    try:
        due, was_up = _watch.get(str(control), (0.0, True))
        if time.monotonic() < due:
            return
        did, r = _start_broker(control, lambda note: None)
        _watch[str(control)] = (time.monotonic() + KEEP_SECONDS, did != "started")
        if r is not None:
            pin_token(r)                         # a `[remote]` added or changed since the daemon started (160)
        if did == "started" and was_up:
            warn("remote workers: the broker was not running (killed or crashed); started it again")
    except Exception:                            # noqa: BLE001 - never in the daemon's way
        pass


def _start_broker(control: Path, warn) -> tuple[str, object]:
    """("none" | "kept" | "started" | "replaced" (one under other settings killed first), the
    settings or None)."""
    from . import settings
    try:
        r = settings.load(control)
    except settings.RemoteError as exc:
        warn(f"remote workers off: {exc}")
        return "none", None
    if r is None:
        return "none", None
    import psutil

    from .. import procs
    info_path = r.state / "broker.json"
    did = "started"
    try:
        info = json.loads(info_path.read_text(encoding="utf-8"))
        p = psutil.Process(int(info["pid"]))
        if "conductor.remote.broker" in " ".join(p.cmdline()):
            if info.get("digest") == r.digest():
                return "kept", r
            p.kill()                             # started under other settings
            p.wait(5)
            did = "replaced"                     # not a crash: keep_broker says nothing
    except (OSError, ValueError, KeyError, TypeError, psutil.Error):
        pass
    info_path.unlink(missing_ok=True)
    r.state.mkdir(parents=True, exist_ok=True)
    new = procs.spawn_detached([sys.executable, "-P", "-m", "conductor.remote.broker", str(r.control)], r.control,
                               r.state / "broker.log")
    # Its pid at once, so the next check sees it starting rather than starting another.
    info_path.write_text(json.dumps({"pid": new.pid, "digest": r.digest(), "starting": True}) + "\n",
                         encoding="utf-8", newline="\n")
    return did, r


def pin_token(r) -> None:
    """A `[remote]` without `token` gets the one in effect written into it, through a request
    the daemon applies and commits (the control folder's normal route), so clearing
    `.conductor/remote/` never changes the worker URL. One request at a time; a failed one
    leaves its receipt and the token file still serves."""
    from . import settings
    if r.token:
        return
    from ..util import stamp
    requests = r.control / "requests"
    if any(settings.TOKEN_REQUEST in d.name for d in requests.glob("*") if d.is_dir()):
        return                                   # one waiting or failed already: its receipt says why
    text = (r.control / settings.CONFIG_NAME).read_text(encoding="utf-8-sig")
    header = re.findall(r"^\[remote\][^\r\n]*$", text, flags=re.M)
    if len(header) != 1:
        return
    d = requests / (re.sub(r"[^0-9T]", "", stamp()) + "-" + settings.TOKEN_REQUEST)
    d.mkdir(parents=True, exist_ok=True)
    (d / "request.md").write_text(
        f"---\ntargets: [{settings.CONFIG_NAME}]\nmessage: \"remote: pin the worker page's token, so its URL never "
        f"changes\"\n---\n<<<<<<< {settings.CONFIG_NAME}\n{header[0]}\n=======\n{header[0]}\n"
        f"token = \"{r.secret()}\"\n>>>>>>>\n", encoding="utf-8", newline="\n")


def launch_hold(control: Path, item) -> str | None:
    """Why an explicit `remote: true` item may not launch yet (160): its project has no
    `[remote]` section, or one that fails to load. Helium Hustle 184 launched before the
    planner added the section and ran locally. None otherwise; never raises."""
    if item.remote is not True:
        return None
    try:
        from . import settings
        if settings.load(control) is None:
            return (f"remote: true, but {settings.CONFIG_NAME} has no [remote] section; it launches once a "
                    "request adds one (or set `remote: false`)")
    except Exception as exc:                     # noqa: BLE001 - a bad section holds too, saying why
        return f"remote: true, but the [remote] section does not load ({exc}); fix it by request"
    return None


def launch_alone(control: Path, item: str, prompt: Path | None = None) -> str | None:
    """At a farm item's launch (161): the line telling Matt no worker has joined, so its
    farms run on the main box alone, or None while one is joined (or without `[remote]`).
    helium-hustle 185 searched 27 minutes on the main box; the laptop joined after. With
    `prompt`, the item hears it too (`ALONE` appended, 184). Never raises."""
    try:
        from . import settings
        r = settings.load(control)
        if r is None:
            return None
        try:
            status = json.loads((r.state / "status.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            status = {}
        fresh = time.time() - float(status.get("at") or 0) <= STATUS_STALE_SECONDS
        if fresh and any(w.get("kind") != "main" and w.get("fresh") for w in status.get("workers") or []):
            return None
        where = _where(status, fresh)
        if prompt is not None:
            with open(prompt, "a", encoding="utf-8", newline="\n") as f:
                f.write(ALONE.format(where=where))
        return (f"{item} launched to farm with no remote worker joined: its farms run on the main box alone; "
                f"{where} to share them")
    except Exception:                            # noqa: BLE001 - a note, never in the way of a launch
        return None


def _where(status: dict, fresh: bool) -> str:
    return f"open {status.get('url')} on another machine" if fresh and status.get("url") else "open the worker page"


def farms_cases(control: Path) -> bool:
    """`[remote] range = "cases"`: farmed ranges are case indices, not seeds, so no seed
    ledger takes them (161, helium-hustle's `hh-sim farm`). Never raises."""
    try:
        from . import settings
        r = settings.load(control)
        return bool(r and r.range == "cases")
    except Exception:                            # noqa: BLE001
        return False


def wants(control: Path, item) -> bool:
    """Whether an item gets `farm-seeds`: its `remote:` when it says, else `[remote] default`
    for an item that is neither readonly nor a template; with no `remote:`, also an item whose
    prompt names farm-seeds (184: helium-hustle 381 called it without the farm, exit 127). Never raises."""
    if item.remote is not None:
        return bool(item.remote)
    if item.template:
        return False
    try:
        from . import settings
        r = settings.load(control)
        if r and FARM_NAME_RE.search(getattr(item, "body", "") or ""):
            return True
        return bool(r and r.default and not item.readonly)
    except Exception:                            # noqa: BLE001 - a bad [remote] warns at daemon start
        return False


def item_no_farm(control: Path) -> dict[str, str]:
    """For an item `wants` gives no farm, in a project with `[remote]` (184): a `farm-seeds` on
    its PATH that only says so (`NO_FARM`, exit 2), never a bare `command not found`. Nothing
    without the section, nothing on any error."""
    try:
        from . import settings
        r = settings.load(control)
        if r is None:
            return {}
        from .. import procs
        off = r.state / "nofarm"
        off.mkdir(parents=True, exist_ok=True)
        (off / settings.COMMAND).write_text(f"#!/bin/sh\necho '{NO_FARM}' >&2\nexit 2\n",
                                            encoding="utf-8", newline="\n")
        (off / f"{settings.COMMAND}.cmd").write_text(f"@echo {NO_FARM} 1>&2\r\n@exit /b 2\r\n",
                                                     encoding="utf-8", newline="")
        os.chmod(off / settings.COMMAND, 0o755)
        env = procs.child_env()
        path_key = next((k for k in env if k.upper() == "PATH"), "PATH")
        return {path_key: os.pathsep.join([str(off), env.get(path_key, "")])}
    except Exception:                            # noqa: BLE001 - never in the way of a launch
        return {}


def native_hint(control: Path) -> tuple[list[str], list[str]]:
    """For the message hook's farm reminder (`rules.native_run`, 124): the `[remote] native`
    executable's base name, and the flags it puts before `{first}` and `{count}` (aicomplete:
    `--seed`, `--games`). Empty on any error or without the section."""
    try:
        from . import settings
        r = settings.load(control)
        if not r or not r.native:
            return [], []
        name = r.native[0].replace("\\", "/").rsplit("/", 1)[-1]
        name = name[:-4] if name.lower().endswith(".exe") else name
        flags = [r.native[i - 1] for i, a in enumerate(r.native)
                 if i and a in ("{first}", "{count}") and r.native[i - 1].startswith("-")]
        return [name], flags
    except Exception:                            # noqa: BLE001 - a reminder, never in the way of a launch
        return [], []


def item_launch(control: Path, prompt: Path, item: str = "") -> dict[str, str]:
    """For a `remote: true` item: its extra environment (the `farm-seeds` folder first on
    PATH, and its id for the worker page), with the paragraph added to its prompt. Nothing
    at all without `[remote]`, and nothing on any error: the item then runs as an ordinary one."""
    try:
        return _item_launch(control, prompt, item)
    except Exception:                            # noqa: BLE001 - never in the way of a launch
        return {}


def _item_launch(control: Path, prompt: Path, item: str) -> dict[str, str]:
    from . import settings
    try:
        r = settings.load(control)
    except settings.RemoteError:
        return {}                                # the daemon's start already warned
    if r is None:
        return {}
    from .. import procs
    bin_dir = r.state / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    py = Path(sys.executable).as_posix()
    # -P: the item's folder never shadows a module farm-seeds imports.
    (bin_dir / settings.COMMAND).write_text(f'#!/bin/sh\nexec "{py}" -P -m conductor.remote.client "$@"\n',
                                            encoding="utf-8", newline="\n")
    (bin_dir / f"{settings.COMMAND}.cmd").write_text(
        f'@"{Path(sys.executable)}" -P -m conductor.remote.client %*\r\n', encoding="utf-8", newline="")
    os.chmod(bin_dir / settings.COMMAND, 0o755)
    env = procs.child_env()
    path_key = next((k for k in env if k.upper() == "PATH"), "PATH")
    extra = {path_key: os.pathsep.join([str(bin_dir), env.get(path_key, "")]), settings.CONTROL_VAR: str(r.control),
             settings.ITEM_VAR: item}
    with open(prompt, "a", encoding="utf-8", newline="\n") as f:
        f.write(PARAGRAPH.format(native=f"`{' '.join(r.native)}`", folder=r.dir or ".")
                + (CASES if r.range == "cases" else ""))
    return extra
