"""A dead `[remote]` contract shows up (175). helium-hustle's named `hh-sim farm` and
`scripts/farm/build.mjs` long after both were removed: no item could farm and nothing said so
until Matt asked (session 36). At daemon start, and after a commit that touches a file the
contract names (or one of its `build_inputs`) or a change to the section itself, the daemon
checks that the `fingerprint` command runs and that every program and script the commands name
exists; a problem is one `warning` event (the inbox and the digest show it), never a hold.

What it can see: the main checkout as it is. The fingerprint runs the exe already built there
(no build is run for a check), so a missing exe with a `native_build` to make it is "not built
yet", not broken; and a stale exe can pass a check its source would fail."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import settings

CHECK_SECONDS = 60.0            # how often the daemon looks at the repo's HEAD
RUN_SECONDS = 30.0              # the fingerprint command's limit in a check
SCRIPTS = {".mjs", ".cjs", ".js", ".ts", ".py", ".ps1", ".sh", ".bat", ".cmd", ".rb", ".pl"}
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
_seen: dict[str, dict] = {}     # control -> {"due", "head", "digest", "problems"}


def _pathlike(arg: str) -> bool:
    return "/" in arg or "\\" in arg


def _exists(cwd: Path, arg: str) -> bool:
    p = cwd / arg
    return p.exists() or (sys.platform == "win32" and p.with_suffix(".exe").exists())


def _program(cwd: Path, prog: str) -> bool:
    return _exists(cwd, prog) if _pathlike(prog) else shutil.which(prog) is not None


def scripts(argv: list[str]) -> list[str]:
    """The script files a command names after its program (`scripts/farm/build.mjs`)."""
    return [a for a in argv[1:] if "{" not in a and not a.startswith("-") and Path(a).suffix.lower() in SCRIPTS]


def named(r: settings.Remote) -> list[str]:
    """Repo-relative paths the contract names: its scripts (a commit touching one re-checks)."""
    pre = f"{r.dir.strip('/')}/" if r.dir.strip("./") else ""
    return [(pre + s).replace("\\", "/") for argv in (r.build, r.native_build, r.fingerprint) for s in scripts(argv)]


def problems(r: settings.Remote, repo: Path) -> list[str]:
    """What is broken in the contract as the main checkout stands, each in a few words."""
    cwd = repo / r.dir if r.dir else repo
    out = []
    for name, argv in (("build", r.build), ("native_build", r.native_build)):
        if argv and not _program(cwd, argv[0]):
            out.append(f"{name} program `{argv[0]}` not found")
        out += [f"{name} script `{s}` is missing" for s in scripts(argv) if argv and not _exists(cwd, s)]
    out += [f"fingerprint script `{s}` is missing" for s in scripts(r.fingerprint) if not _exists(cwd, s)]
    prog = r.fingerprint[0]
    if not _program(cwd, prog):
        if not (_pathlike(prog) and r.native_build):       # not built yet: a farm's native_build makes it
            out.append(f"fingerprint program `{prog}` not found")
        return out
    from .client import resolve
    try:
        p = subprocess.run(resolve(r.fingerprint, cwd), cwd=str(cwd), stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=RUN_SECONDS, **NO_WINDOW)
    except subprocess.TimeoutExpired:
        return out + [f"fingerprint `{' '.join(r.fingerprint)}` ran past {RUN_SECONDS:.0f} s"]
    except OSError as exc:
        return out + [f"fingerprint `{' '.join(r.fingerprint)}` would not start ({exc})"]
    if p.returncode != 0 or not p.stdout.strip():
        last = (p.stderr or p.stdout).strip().splitlines()
        out.append(f"fingerprint `{' '.join(r.fingerprint)}` exits {p.returncode}"
                   + (f" ({last[-1].strip()[:160]})" if last else "") if p.returncode else
                   f"fingerprint `{' '.join(r.fingerprint)}` prints nothing")
    return out


def line(found: list[str]) -> str:
    return f"remote contract broken: {'; '.join(found)}; items run locally (fix `[remote]` in conductor.toml)"


def _repo(r: settings.Remote, repos: dict[str, Path]) -> Path | None:
    """The repo the commands run in: the first whose `dir` exists (`[remote]` names none)."""
    return next((p for p in repos.values() if (p / r.dir).is_dir()), None)


def _changed(repo: Path, old: str, new: str) -> list[str]:
    out = subprocess.run(["git", "-C", str(repo), "diff", "--name-only", old, new], capture_output=True,
                         text=True, encoding="utf-8", errors="replace", **NO_WINDOW)
    return out.stdout.splitlines() if out.returncode == 0 else ["?"]


def check(control: Path, repos: dict[str, Path], warn, start: bool = False) -> None:
    """At daemon start (`start`) and each tick (at most every CHECK_SECONDS): check the
    contract when it is new, changed, or a commit touched what it names; `warn(line)` once per
    new set of problems. Never raises."""
    try:
        _check(Path(control), repos, warn, start)
    except Exception:                            # noqa: BLE001 - never in the daemon's way
        pass


def _check(control: Path, repos: dict[str, Path], warn, start: bool) -> None:
    from .. import git
    from ..globs import matches
    key, now = str(control), time.monotonic()
    seen = _seen.setdefault(key, {"due": 0.0, "head": None, "digest": None, "problems": []})
    if not start and now < seen["due"]:
        return
    seen["due"] = now + CHECK_SECONDS
    try:
        r = settings.load(control)
    except settings.RemoteError:
        return                                   # the broker start warns of a bad section
    if r is None or (repo := _repo(r, repos)) is None:
        return
    head = git.head(repo)
    digest = (r.digest(), tuple(r.build_inputs))
    if not start and digest == seen["digest"]:
        if head == seen["head"]:
            return
        watch = named(r) + list(r.build_inputs)
        changed = _changed(repo, seen["head"], head) if seen["head"] and head else ["?"]
        if not any(f == "?" or any(matches(f, g) for g in watch) for f in changed):
            seen["head"] = head
            return
    seen["head"], seen["digest"] = head, digest
    found = problems(r, repo)
    if found and (start or found != seen["problems"]):
        warn(line(found))
    seen["problems"] = found
