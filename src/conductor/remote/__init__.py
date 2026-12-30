"""Remote workers (opt-in, removable; docs/remote-workers.md).

The rest of conductor reaches this package through these hooks only, each a no-op unless
the project's `conductor.toml` has a `[remote]` section (or, for `launch_hold`, an item
says `remote: true`), and none able to raise:

- `start_broker`, from `Daemon.startup`: the broker process (`broker.py`), and a `token` in
  the tracked `[remote]` replaced and taken out (`retire_token`);
- `keep_broker`, from `Daemon.tick`: a broker that died is started again (checked every
  `KEEP_SECONDS`), and a `token` line written since is retired too;
- `launch_hold`, from `state._hold`: a `remote: true` item holds while its project has no
  loadable `[remote]`;
- `item_launch`, from `_start_exec` for an item `wants` says farms (`remote: true`, or no
  `remote:` under `[remote] default = true`): the `farm-seeds` command on its PATH, and one
  paragraph naming it at the end of its prompt; there too `launch_alone`, its paragraph
  when no worker is joined; `item_no_farm` for any
  other item: a `farm-seeds` that only says it has no farm;
- `alone_news`, from `Daemon.tick`, `alone_lines`, from the inbox and `status`, and
  `queued_alone`, from the queue receipt: Matt hears that a farm runs with no worker (`alone.py`);
- `hide_token`, on every text the planner's MCP server returns;
- `farms_cases`, from the executor's preamble: a `range = "cases"` project gets no
  seed-ledger line.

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

# An item without the farm still finds `farm-seeds`, saying why, never a bare `command not found`.
NO_FARM = ("farm-seeds: this item runs without the farm (no `remote: true`, and its prompt names no "
           "farm-seeds); run the native command directly at your thread cap, and say in the report "
           "that the farm was missing so the planner can add `remote: true`.")
FARM_NAME_RE = re.compile(r"farm-seeds|\bremote workers?\b", re.IGNORECASE)   # as planner_mcp.FARM_RE


def start_broker(control: Path, warn, repos: dict | None = None) -> None:
    """At daemon start: the broker for a project with `[remote]`, unless one under the same
    settings is already serving (a daemon restart keeps it). `warn(note)` logs a problem;
    nothing here can stop the daemon starting. With `repos`, the contract is checked too
    (`contract.py`: a dead one warns)."""
    if repos:
        from . import contract
        contract.check(control, repos, warn, start=True)
    try:
        _watch[str(control)] = (time.monotonic() + KEEP_SECONDS, True)
        _start_broker(control, warn)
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
        did = _start_broker(control, lambda note: None)
        _watch[str(control)] = (time.monotonic() + KEEP_SECONDS, did != "started")
        if did == "started" and was_up:
            warn("remote workers: the broker was not running (killed or crashed); started it again")
    except Exception:                            # noqa: BLE001 - never in the daemon's way
        pass


def _start_broker(control: Path, warn) -> str:
    """"none" | "kept" | "started" | "replaced" (one under other settings killed first)."""
    from . import settings
    try:
        r = settings.load(control)
    except settings.RemoteError as exc:
        warn(f"remote workers off: {exc}")
        return "none"
    if r is None:
        return "none"
    retire_token(r)                              # before the digest: a new token replaces the broker
    import psutil

    from .. import procs
    info_path = r.state / "broker.json"
    did = "started"
    try:
        info = json.loads(info_path.read_text(encoding="utf-8"))
        p = psutil.Process(int(info["pid"]))
        if "conductor.remote.broker" in " ".join(p.cmdline()):
            if info.get("digest") == r.digest():
                return "kept"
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
    return did


def retire_token(r) -> None:
    """A `token` in the tracked `[remote]` is readable by every planner and executor, and stays in
    git history: when it is the one in effect a new one takes its place (`.conductor/remote/token`,
    a new worker link), and the line is taken out through a request the daemon applies and commits.
    One request at a time; a failed one leaves its receipt."""
    from . import settings
    if not r.token:
        return
    if r.secret() == r.token:
        r.new_secret()
    from ..util import stamp
    requests = r.control / "requests"
    if any(settings.TOKEN_REQUEST in d.name for d in requests.glob("*") if d.is_dir()):
        return                                   # one waiting or failed already: its receipt says why
    text = (r.control / settings.CONFIG_NAME).read_text(encoding="utf-8-sig")
    lines = [ln for ln in text.splitlines() if re.match(r"\s*token\s*=", ln) and r.token in ln]
    if len(lines) != 1:
        return
    d = requests / (re.sub(r"[^0-9T]", "", stamp()) + "-" + settings.TOKEN_REQUEST)
    d.mkdir(parents=True, exist_ok=True)
    (d / "request.md").write_text(
        f"---\ntargets: [{settings.CONFIG_NAME}]\nmessage: \"remote: the worker token out of the tracked config "
        f"(a new one is in effect)\"\n---\n<<<<<<< {settings.CONFIG_NAME}\n{lines[0]}\n=======\n>>>>>>>\n",
        encoding="utf-8", newline="\n")


# A worker token (24 URL-safe characters) in a worker URL or a `token = "…"` line.
TOKEN_RE = re.compile(r"""(/w/|\btoken\s*=\s*["'])[A-Za-z0-9_-]{24}(?![A-Za-z0-9_-])""")


def hide_token(text: str) -> str:
    """`text` as a planner may read it: no worker token (an old event or config may hold one)."""
    return TOKEN_RE.sub(r"\1<token hidden>", text)


def launch_hold(control: Path, item) -> str | None:
    """Why an explicit `remote: true` item may not launch yet: its project has no
    `[remote]` section, or one that fails to load (it would run locally). None otherwise; never raises."""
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


def joined(r) -> tuple[dict, bool, list[dict]]:
    """The broker's `status.json`, whether a broker is serving it now, and the workers joined
    besides the main box."""
    try:
        status = json.loads((r.state / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        status = {}
    fresh = time.time() - float(status.get("at") or 0) <= STATUS_STALE_SECONDS
    return status, fresh, [w for w in status.get("workers") or []
                           if fresh and w.get("kind") != "main" and w.get("fresh")]


def print_workers(r) -> int:
    """`farm-seeds --workers`: the workers joined now, so an executor looks before it says
    none is (helium-hustle 433 asked Matt for one while a browser was joined). Returns 0."""
    _, fresh, workers = joined(r)
    if not workers:
        print("no remote worker joined" + ("" if fresh else " (no broker is serving)") + ": farms run on the main box")
    else:
        print(f"{len(workers)} remote worker(s) joined:")
    for w in workers:
        detail = f" ({w['detail']})" if w.get("detail") else ""
        print(f"- {w.get('label') or w.get('id')}: {w.get('kind')}, {w.get('cores')} cores, {w.get('state')}{detail}")
    return 0


def launch_alone(control: Path, prompt: Path) -> None:
    """At the launch of an item with the farm and no worker joined: the item hears it
    (`remote_alone` appended to its prompt). Matt hears by `alone_news`. Never raises."""
    try:
        from . import alone, settings
        r = settings.load(control)
        if r is None:
            return
        status, fresh, workers = joined(r)
        if workers:
            return
        from .. import preambles
        text = preambles.text("remote_alone", trail="\n", where=alone.where(r, status, fresh))
        with open(prompt, "a", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except Exception:                            # noqa: BLE001 - a note, never in the way of a launch
        pass


def alone_news(control: Path, items: dict[str, bool]) -> dict[str, str]:
    """Each tick: the running farm items to announce as having no worker (`alone.news`)."""
    try:
        from . import alone
        return alone.news(control, items)
    except Exception:                            # noqa: BLE001 - a notice, never in the daemon's way
        return {}


def alone_lines(control: Path, running: dict[str, dict]) -> list[str]:
    """The inbox's and `status`'s lines for those announced, until a worker joins."""
    try:
        from . import alone
        return alone.standing(control, running)
    except Exception:                            # noqa: BLE001
        return []


def queued_alone(control: Path, item) -> str | None:
    """The queue receipt's warning for an item whose prompt names the farm, with no worker now."""
    try:
        from . import alone, settings
        r = settings.load(control) if named(item) else None
        do = alone.absent(r) if r else None
        return do and f"no remote worker is joined now, so its farms would run on the main box alone: {do}"
    except Exception:                            # noqa: BLE001 - never in the way of an enqueue
        return None


def named(item) -> bool:
    """Whether the item itself asks for the farm (`remote: true`, or its prompt names it), rather
    than having it by `[remote] default`. A retro's `remote: true` only lets it farm."""
    if item.remote is not None:
        return bool(item.remote) and item.template != "self_audit"
    return not item.template and bool(FARM_NAME_RE.search(getattr(item, "body", "") or ""))


def farms_cases(control: Path) -> bool:
    """`[remote] range = "cases"`: farmed ranges are case indices, not seeds, so no seed
    ledger takes them. Never raises."""
    try:
        from . import settings
        r = settings.load(control)
        return bool(r and r.range == "cases")
    except Exception:                            # noqa: BLE001
        return False


def wants(control: Path, item) -> bool:
    """Whether an item gets `farm-seeds`: its `remote:` when it says, else `[remote] default`
    for an item that is neither readonly nor a template; with no `remote:`, also an item whose
    prompt names farm-seeds (it would otherwise call a command it lacks). Never raises."""
    if item.remote is not None:
        return bool(item.remote)
    if item.template:
        return False
    try:
        from . import settings
        r = settings.load(control)
        if r and named(item):
            return True
        return bool(r and r.default and not item.readonly)
    except Exception:                            # noqa: BLE001 - a bad [remote] warns at daemon start
        return False


def item_no_farm(control: Path) -> dict[str, str]:
    """For an item `wants` gives no farm, in a project with `[remote]`: a `farm-seeds` on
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
    """For the message hook's farm reminder (`rules.native_run`): the `[remote] native`
    executable's base name, and the flags it puts before `{first}` and `{count}` (e.g.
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
    from .. import preambles
    with open(prompt, "a", encoding="utf-8", newline="\n") as f:
        f.write(preambles.text("remote", lead="\n", trail="\n", native=f"`{' '.join(r.native)}`", folder=r.dir or ".")
                + (preambles.text("remote_cases", trail="\n") if r.range == "cases" else ""))
    return extra
