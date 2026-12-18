"""`farm-seeds <first> <count> <out> [args…]`: the one command a `remote: true` item gets.
It leaves at `<out>` exactly what the project's native command leaves for that seed
range (bytes, never re-encoded); where the shards ran is its business, never the executor's.

Placement: no broker, or a job estimated under `local_below_seconds`, runs the native
command at once over the whole range. Otherwise the range is split into shards whether or
not a worker is connected, so one that joins mid-job takes those still pending; the main
box claims shards too (`main_slots` at once) and copies one still out on a worker once
that worker is late (`board.Board._overdue`; the first copy back wins). The main box hands
its shard outputs over as files in the job's folder, never as bytes in a request (126).

A broker that restarts part-way is waited for (`PATIENCE`) and the job carries on. One
that stays gone, refuses the job's calls or no longer knows the job is looked for once more
(`broker.json` may name a new one); failing that, the shards not yet in are finished on the
main box (`main_slots` at once, those it already ran kept), and stderr says so. A run never
ends with shards missing (126: aicomplete's job 221 did, at exit 3)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import coldbundle, diag, failures, inputs, record, settings, tree
from .board import write_who
from .record import MAIN_DONE, kept_by, say, shard_path  # noqa: F401 - callers' names

STATUS_TIMEOUT = 0.5        # a dead broker never delays a local start past a second
CALL_TIMEOUT = 10.0
BEAT_SECONDS = 2.0          # the job's heartbeat: a job the broker stops hearing about is dropped
BUILD_STALE_SECONDS = 45 * 60   # a build lock this old is a dead build's (two tries of 20 min)
FAULT_VAR = "CONDUCTOR_REMOTE_FAULT"   # `node-hang`: the Node wasm reference hangs (tests, the sandbox walk)
PATIENCE = 45.0             # a broker restarting (a handover, or the daemon starting one that died) is waited this long
RECONNECTS = 2              # a broker gone past PATIENCE is looked for again this many times before the main box finishes
CANCELLED_EXIT = 130
CANCEL = threading.Event()  # a stop signal or `farm-seeds --cancel`: the job closes, its native runs die
OWNER = "owner.json"        # in a job's folder while its farm-seeds runs: pid, item (`--cancel` reads it)
WIN = sys.platform == "win32"
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if WIN else {}


class BrokerDown(Exception):
    """The broker not answering a call (`refused` None), or answering it with an HTTP status
    other than 503 (`refused`: 413 for a body over `broker.MAX_BODY`, which every one of
    aicomplete job 221's 35 MB shard results got, 126)."""

    def __init__(self, op: str, refused: int | None = None, cause: object = ""):
        self.op, self.refused = op, refused
        super().__init__(f"{op}: {cause}")

    def plain(self) -> str:
        """Its words for a stderr line. Never "error": an item's `wait_for` ends on that."""
        return f"it refused `{self.op}` (HTTP {self.refused})" if self.refused else f"it stopped answering `{self.op}`"


# ------------------------------------------------------------------ native runs
def resolve(argv: list[str], cwd: Path) -> list[str]:
    """A relative program path is the command folder's (Windows looks in the caller's own)."""
    prog = argv[0]
    if ("/" in prog or "\\" in prog) and not Path(prog).is_absolute():
        p = cwd / prog
        if WIN and not p.exists() and p.with_suffix(".exe").exists():
            p = p.with_suffix(".exe")
        return [str(p), *argv[1:]]
    return argv


def run_native(argv: list[str], cwd: Path, first: int, count: int, out: Path, args: list[str],
               log=None, stop=None) -> int:
    """The project's native command for one seed range. `stop()` true kills it (another copy
    won), as does a cancel (`CANCEL`): -1. It dies with this process however that ends."""
    from .. import procs
    cmd = resolve(settings.fill(argv, first=str(first), count=str(count), out=str(out), args=list(args)), cwd)
    p = subprocess.Popen(cmd, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=log or subprocess.DEVNULL,
                         stderr=subprocess.STDOUT if log else subprocess.DEVNULL, **NO_WINDOW)
    procs.die_with_me(p)
    while True:
        try:
            return p.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            if CANCEL.is_set() or (stop and stop()):
                p.kill()
                p.wait()
                return -1


run_shard = failures.run_shard


def run_timed(argv: list[str], cwd: Path, out: Path, err: Path | None, deadline: float) -> int | None:
    """A preparing step's child process, its output to files (a pipe a grandchild holds open
    would outlive any timeout). Past `deadline` its whole tree is killed: None."""
    from .. import procs
    with open(out, "ab") as o, open(err, "ab") if err else open(os.devnull, "wb") as e:
        p = subprocess.Popen(resolve(argv, cwd), cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=o,
                             stderr=e if err else subprocess.STDOUT, **NO_WINDOW)
        try:
            return p.wait(timeout=deadline)
        except subprocess.TimeoutExpired:
            procs.kill_tree(p.pid)
            p.wait()
            return None


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def run_simple(argv: list[str], cwd: Path, log=None) -> subprocess.CompletedProcess:
    return subprocess.run(resolve(argv, cwd), cwd=str(cwd), stdin=subprocess.DEVNULL, capture_output=log is None,
                          stdout=log, stderr=log, text=log is None, **NO_WINDOW)


def fingerprint(r: settings.Remote, cwd: Path) -> str:
    out = run_simple(r.fingerprint, cwd)
    if out.returncode != 0:
        raise RuntimeError(f"the fingerprint command failed ({out.returncode}): {out.stderr.strip()[-300:]}")
    return out.stdout.strip()


# ------------------------------------------------------------------ the broker
class Broker:
    def __init__(self, url: str):
        self.url = url.rstrip("/") + "/"

    @classmethod
    def find(cls, r: settings.Remote) -> "Broker | None":
        try:
            info = json.loads((r.state / "broker.json").read_text(encoding="utf-8"))
            return cls(info["local"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def call(self, op: str, body: dict | None = None, timeout: float = CALL_TIMEOUT, patience: float = 0.0) -> dict:
        """One call; with `patience`, a broker that isn't answering (or says it is restarting)
        is tried again for that long first: a broker restart is a gap, not the job's end."""
        end = time.monotonic() + patience
        data = json.dumps(body or {}).encode()
        while True:
            req = urllib.request.Request(self.url + "api/" + op, data=data, method="POST",
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    return json.loads(resp.read())
            except (urllib.error.URLError, OSError, ValueError) as exc:
                answered = isinstance(exc, urllib.error.HTTPError) and exc.code != 503
                if answered or time.monotonic() >= end:
                    raise BrokerDown(op, exc.code if answered else None, exc) from exc
                time.sleep(0.5)


# ------------------------------------------------------------------ the job
def repo_key(folder: Path) -> tuple[Path, str]:
    """The repo's root and the code the job runs: HEAD, plus a hash of any tracked change
    and any untracked, unignored file (a new source file is a new key)."""
    def git(*a: str) -> str:
        return subprocess.run(["git", *a], cwd=str(folder), capture_output=True, text=True, check=True,
                              encoding="utf-8", errors="replace", **NO_WINDOW).stdout
    root = Path(git("rev-parse", "--show-toplevel").strip())
    head = git("rev-parse", "HEAD").strip()[:12]
    diff = git("diff", "HEAD")
    untracked = git("-C", str(root), "ls-files", "--others", "--exclude-standard", "-z").split("\0")
    h = hashlib.sha256(diff.encode())
    for rel in sorted(u for u in untracked if u):
        h.update(rel.encode() + b"\0")
        try:
            h.update(hashlib.sha256((root / rel).read_bytes()).digest())
        except OSError:
            pass
    if diff or any(untracked):
        head += "-" + h.hexdigest()[:8]
    return root, head


def build_bundle(r: settings.Remote, key: str, cwd: Path) -> int:
    """`farm-seeds --build`: its own detached process, so a job that ends first never cuts
    a build short. One build per key at a time (a lock file); the result is cached by key."""
    bundles = r.state / "bundles"
    bundles.mkdir(parents=True, exist_ok=True)
    final, lock = bundles / key, bundles / f"{key}.lock"
    if (final / ".ok").exists():
        return 0
    try:
        if lock.exists() and time.time() - lock.stat().st_mtime > BUILD_STALE_SECONDS:
            lock.unlink()
        os.close(os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
    except OSError:
        return 0                                 # another build of this key is under way
    tmp = bundles / f"{key}.tmp{os.getpid()}"
    log = bundles / f"{key}.build.log"
    deadline = diag.DEADLINES["build"]
    try:
        log.unlink(missing_ok=True)
        for n in (1, 2):                         # a build past its deadline is killed and tried once more
            shutil.rmtree(tmp, ignore_errors=True)
            sid, t0 = f"build-{key}-{os.getpid()}-{n}", time.time()
            diag.step(r.state, "build", "start", sid, key=key, **{"try": n})
            code = run_timed(settings.fill(r.build, bundle=str(tmp)), cwd, log, None, deadline)
            with open(log, "a", encoding="utf-8") as f:
                f.write(f"\nexit {code} after {time.time() - t0:.1f}s\n" if code is not None
                        else f"\nkilled after {deadline:.0f}s (its deadline)\n")
            if code is None:
                diag.step(r.state, "build", "end", sid, key=key, result="timeout", stderr=diag.tail(_read(log)),
                          detail=f"killed at its {deadline / 60:.0f} min deadline" + ("; trying once more" if n == 1 else ""))
                continue
            if code != 0 or not (tmp / r.bundle_js).exists():
                why = f"exit {code}" if code != 0 else f"no {r.bundle_js} in the bundle"
                diag.step(r.state, "build", "end", sid, key=key, result="failed", exit=code, stderr=diag.tail(_read(log)),
                          detail=failure_line(log))
                (bundles / f"{key}.failed").write_text(f"build {why}: {failure_line(log)}\n", encoding="utf-8")
                return 1
            diag.step(r.state, "build", "end", sid, key=key, result="ok", exit=0)
            (tmp / ".ok").write_text("ok\n", encoding="utf-8")
            os.replace(tmp, final)
            return 0
        (bundles / f"{key}.failed").write_text(f"build killed at its {deadline / 60:.0f} min deadline, twice\n",
                                               encoding="utf-8")
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        lock.unlink(missing_ok=True)


def failure_line(log: Path) -> str:
    """The line of a build log that says what went wrong: the first `error` line, else the
    last line before the exit note. Shown with a failed build on the page and in the app."""
    try:
        lines = [x.strip() for x in log.read_text(encoding="utf-8", errors="replace").splitlines() if x.strip()]
    except OSError:
        return ""
    lines = [x for x in lines if not x.startswith("exit ")]
    return next((x for x in lines if x.lower().startswith(("error", "[error]"))), lines[-1] if lines else "")[:240]


def wasm_reference(r: settings.Remote, key: str, retrying=None) -> tuple[str, str]:
    """The bundle's own `fingerprint()`, run on the main box in Node: what a browser must
    reproduce. Cached beside the bundle. Returns (value, "") or ("", why not). A try past its
    deadline (2 min) is killed, and a failed one tried once more; `retrying(why)` hears of it."""
    folder = r.state / "bundles" / key
    cached, gave_up = folder / "wasm.fingerprint", folder / "wasm.fallback"
    try:
        return cached.read_text(encoding="utf-8").strip(), ""
    except OSError:
        pass
    if gave_up.exists():                         # failed twice for this bundle: the next job doesn't wait again
        return "", _read(gave_up).strip() or "the wasm reference failed before"
    node = shutil.which("node")
    if node is None:
        return "", "node is not on PATH"
    cmd = [node, str(Path(__file__).with_name("wasm_fingerprint.mjs")), str(folder), r.bundle_js]
    if os.environ.get(FAULT_VAR) == "node-hang":
        cmd = [node, "-e", "setInterval(() => {}, 1000)"]
    deadline = diag.DEADLINES["reference"]
    for n in (1, 2):
        sid, why = f"reference-{key}-{os.getpid()}-{n}", ""
        out, err = folder / f"node.{os.getpid()}.out", folder / f"node.{os.getpid()}.err"
        for p in (out, err):
            p.unlink(missing_ok=True)
        diag.step(r.state, "reference", "start", sid, key=key, **{"try": n})
        try:
            code = run_timed(cmd, folder, out, err, deadline)
        except OSError as exc:
            code, why = -1, f"node: {exc}"
        value, stderr = _read(out).strip(), _read(err)
        for p in (out, err):
            p.unlink(missing_ok=True)
        if code == 0 and value:
            tmp = cached.with_name(f"wasm.fingerprint.{os.getpid()}.tmp")
            tmp.write_text(value + "\n", encoding="utf-8", newline="\n")
            os.replace(tmp, cached)
            diag.step(r.state, "reference", "end", sid, key=key, result="ok", exit=0, detail=value[:80])
            return value, ""
        if code is None:
            why = f"Node passed its {deadline:.0f} s deadline and was killed"
        elif not why:
            lines = stderr.strip().splitlines()
            line = next((x for x in lines if "Error" in x and not x.lstrip().startswith("at ")), lines[-1] if lines else "")
            why = f"node exited {code}: {line.strip()[:300]}"
        diag.step(r.state, "reference", "end", sid, key=key, result="timeout" if code is None else "failed",
                  exit=code, stderr=diag.tail(stderr), detail=why + ("; trying once more" if n == 1 else ""))
        if n == 1 and retrying:
            retrying(f"{why}; trying once more")
    why += ", twice"
    try:
        gave_up.write_text(why + "\n", encoding="utf-8", newline="\n")
    except OSError:
        pass
    return "", why


def ensure_bundle(r: settings.Remote, key: str, cwd: Path, broker: Broker, ended: threading.Event,
                  notes: dict | None = None, pinned: Path | None = None, settled=None) -> None:
    """Tell the broker when this commit's bundle is ready, with its wasm reference. A bundle
    not yet built is built only once a browser is connected, so a job no browser joins never
    shares the main box with a build. Returns when ready, failed, or the job ends. Without a
    wasm reference, browsers gate against the native one: `notes["fallback"]` says why (the
    job's record). `settled` is set on its return (`coldbundle.py`)."""
    notes = {} if notes is None else notes
    from .. import procs
    bundles = r.state / "bundles"
    final, failed = bundles / key / ".ok", bundles / f"{key}.failed"
    try:
        if not final.exists():
            while not ended.is_set() and not broker.call("status", {"key": key}, patience=PATIENCE).get("browsers"):
                ended.wait(BEAT_SECONDS)
            if ended.is_set():
                return
            failed.unlink(missing_ok=True)
            broker.call("bundle", {"key": key, "state": "building"}, patience=PATIENCE)
            # Detached: out of the executor's job object, so its end never kills a build. It
            # holds the farm tree too, so the tree isn't synced to another key under it.
            d = procs.spawn_detached([sys.executable, "-P", "-m", "conductor.remote.client", "--build", key, str(cwd)],
                                     cwd, bundles / f"{key}.spawn.log")
            if pinned:
                tree.hold(pinned, d.pid, d.create_time)
        while not ended.is_set():
            if final.exists():
                if not (bundles / key / "wasm.fingerprint").exists():
                    broker.call("bundle", {"key": key, "state": "referencing"}, patience=PATIENCE)
                wasm, why = wasm_reference(r, key, retrying=lambda e: broker.call(
                    "bundle", {"key": key, "state": "referencing", "error": e}, patience=PATIENCE))
                note = ""
                if why:
                    note = notes["fallback"] = f"browsers gated against the native reference: {why}"
                    say(f"no wasm reference ({why}); browsers are gated against the native fingerprint")
                    diag.step(r.state, "fallback", "note", f"fallback-{key}-{os.getpid()}", key=key,
                              result="fallback", detail=note)
                broker.call("bundle", {"key": key, "state": "ready", "wasm": wasm, "note": note}, patience=PATIENCE)
                return
            if failed.exists():
                broker.call("bundle", {"key": key, "state": "failed",
                                       "error": failed.read_text(encoding="utf-8").strip()}, patience=PATIENCE)
                say(f"the wasm build failed; see {bundles / (key + '.build.log')}")
                return
            ended.wait(0.5)
    except (BrokerDown, OSError):
        pass
    finally:
        if settled:
            settled.set()


def split(first: int, count: int, size: int) -> list[tuple[int, int]]:
    return [(a, min(size, first + count - a)) for a in range(first, first + count, size)]


def run_local(r: settings.Remote, cwd: Path, first: int, count: int, out: Path, args: list[str], why: str) -> int:
    say(f"running locally ({why})")
    record.note_local(r.state, os.environ.get(settings.ITEM_VAR, ""), first, count)
    code, tail = run_shard(r.native, cwd, first, count, out, args)
    if CANCEL.is_set():
        say("cancelled")
        return CANCELLED_EXIT
    if code != 0:
        failures.report(say, [{"seeds": (first, count), "code": code, "who": "the main box", "tail": tail}], 1)
    return code


def farm(r: settings.Remote, cwd: Path, key: str, broker: Broker, first: int, count: int, out: Path,
         args: list[str], pinned: Path | None = None, opts: dict | None = None) -> int:
    t0 = time.time()
    opts = opts or {}
    try:
        expected = fingerprint(r, cwd)
    except (RuntimeError, OSError) as exc:
        return run_local(r, cwd, first, count, out, args, str(exc))
    if opts.get("inputs"):
        commit, key = key, inputs.bundle_key(opts["inputs"], expected)
        warm = (r.state / "bundles" / key / ".ok").exists()
        say(f"bundle key {key} (build inputs, not commit {commit})" + (": its bundle is built, reused" if warm else ""))
    size = opts.get("shard_seeds") or r.shard_seeds
    native_only = bool(opts.get("native_only"))
    ranges = split(first, count, size)
    item = os.environ.get(settings.ITEM_VAR, "")
    try:
        jid = broker.call("job", {"key": key, "fingerprint": expected, "args": args, "ranges": ranges,
                                  "cwd": str(cwd), "item": item, "native_only": native_only})["job"]
    except (BrokerDown, KeyError) as exc:
        why = exc.plain() if isinstance(exc, BrokerDown) else "its reply named no job"
        return run_local(r, cwd, first, count, out, args, f"the broker took no job: {why}")
    folder = r.state / "jobs" / jid
    (folder / "main").mkdir(parents=True, exist_ok=True)
    (folder / OWNER).write_text(json.dumps({"pid": os.getpid(), "item": item}), encoding="utf-8", newline="\n")
    record.start(folder, key=key, args=args, out=str(out), first=first, count=count, shard_seeds=size,
                 native_only=native_only, item=item)
    if r.header:
        cmd = resolve(settings.fill(r.header, first=str(first), count=str(count), out="", args=list(args)), cwd)
        record.write_header(r, cmd, cwd, folder)
    if native_only:
        say(f"native only: no browser takes this job's shards ({len(ranges)} of {size} seeds)")
    try:
        return _farm(r, cwd, key, broker, first, count, out, args, ranges, jid, folder, t0, pinned,
                     build=not native_only, item=item)
    finally:
        (folder / OWNER).unlink(missing_ok=True)


def _farm(r: settings.Remote, cwd: Path, key: str, broker: Broker, first: int, count: int, out: Path,
          args: list[str], ranges: list[tuple[int, int]], jid: str, folder: Path, t0: float,
          pinned: Path | None = None, build: bool = True, item: str = "") -> int:
    failed: list[dict] = []                      # main-box shards that failed (`failures.report`)
    errors: list[str] = []
    lost: list[tuple[str, bool]] = []            # what the broker did (its words, refused?): the stderr line, a reconnect
    own: dict[int, Path] = {}                    # first seed -> a main-box output the broker didn't take: kept, never re-run
    down, ended = threading.Event(), threading.Event()
    notes: dict = {}
    link = {"broker": broker}                    # a reconnect swaps it
    sid_of = {a: i for i, (a, _) in enumerate(ranges)}
    settled = threading.Event()                  # the bundle is ready or failed, or ensure_bundle gave up
    cold = r.build and build and not (r.state / "bundles" / key / ".ok").exists()
    if r.build and build:
        threading.Thread(target=ensure_bundle, args=(r, key, cwd, broker, ended, notes, pinned, settled),
                         daemon=True).start()
    log = open(folder / "main.log", "ab")

    def note(text: str) -> None:
        log.write(f"{time.strftime('%H:%M:%S')} {text}\n".encode())
        log.flush()

    def broke(text: str, refused: bool = False) -> None:
        lost.append((text, refused))
        note(f"broker: {text}")
        down.set()

    def beat() -> None:
        while not ended.wait(BEAT_SECONDS):
            try:
                link["broker"].call("state", {"job": jid})
            except BrokerDown:
                pass

    def hand_in(b: Broker, a: int, sid: int, tmp: Path, ms: float) -> None:
        """A finished output, by its path: the broker moves the file into `shards/`. One it
        doesn't take is kept here (`own`) unless another copy is already in."""
        try:
            taken = b.call("result", {"worker": "main", "job": jid, "shard": sid, "ok": True, "path": str(tmp),
                                      "ms": ms}, patience=PATIENCE).get("accepted")
        except BrokerDown as exc:
            broke(exc.plain(), bool(exc.refused))
            taken = False
        if taken or not tmp.exists():
            return
        if shard_path(folder, a).exists():
            tmp.unlink(missing_ok=True)          # a worker's copy won
        else:
            own[a] = tmp

    def slot(n: int) -> None:
        while not down.is_set() and not CANCEL.is_set():
            b = link["broker"]
            try:
                c = b.call("claim", {"job": jid}, patience=PATIENCE)
            except BrokerDown as exc:
                return broke(exc.plain(), bool(exc.refused))
            if c.get("gone"):
                return broke("it no longer knows the job")
            if c.get("done") or "shard" not in c:
                if c.get("wait"):
                    time.sleep(0.2)
                    continue
                return
            a, k, sid = c["first"], c["count"], c["shard"]
            if a in own:                         # run here already, before a reconnect: hand that in
                hand_in(b, a, sid, own.pop(a), 0.0)
                continue
            if c.get("rerun"):                   # provenance: a shard re-run here while a worker held it
                note(f"rerun shard {sid} seeds {a}+{k}")
            tmp = folder / "main" / f"{a:012d}.{n}.out"
            t = time.time()
            code, why = run_shard(r.native, cwd, a, k, tmp, args, log=log, stop=lambda: shard_path(folder, a).exists())
            if code == -1:
                tmp.unlink(missing_ok=True)
                continue                         # a worker's copy won
            if code != 0 or not tmp.exists():
                failed.append({"seeds": (a, k), "code": code, "who": "the main box", "tail": why})
                try:
                    b.call("result", {"worker": "main", "job": jid, "shard": sid, "ok": False}, patience=PATIENCE)
                except BrokerDown:
                    pass
                return
            hand_in(b, a, sid, tmp, (time.time() - t) * 1000)

    def guarded(n: int) -> None:
        try:
            slot(n)
        except Exception as exc:                 # noqa: BLE001 - reported; the rest runs locally
            errors.append(repr(exc))
            note(f"a slot stopped: {exc!r}")

    threading.Thread(target=beat, daemon=True).start()
    if cold:                                     # after the heartbeat: the job stays the broker's while it waits
        note(f"waited {coldbundle.hold(broker, key, settled, ranges, CANCEL, patience=PATIENCE):.0f} s for the cold bundle")
    for tries in range(RECONNECTS + 1):
        threads = [threading.Thread(target=guarded, args=(i,), daemon=True) for i in range(max(1, r.main_slots))]
        for t in threads:
            t.start()
        for t in threads:
            while t.is_alive():
                t.join(0.25)                     # never a bare join: a stop signal must get through
        if (CANCEL.is_set() or failed or errors or not down.is_set() or tries == RECONNECTS
                or any(refused for _, refused in lost)):
            break                                # a broker that refuses a call would refuse it again
        b2 = Broker.find(r)                      # the daemon may have started one elsewhere since
        try:
            back = b2 is not None and not b2.call("state", {"job": jid}, patience=PATIENCE).get("gone")
        except BrokerDown:
            back = False
        if not back:
            break
        say(f"the broker is back ({lost[0][0]} for a while): carrying on with job {jid}")
        link["broker"] = b2
        lost.clear()
        down.clear()
        for a in list(own):                      # run here while it was gone: the board still has them leased here
            hand_in(b2, a, sid_of[a], own.pop(a), 0.0)
    ended.set()
    broker = link["broker"]
    if CANCEL.is_set():
        log.close()
        _close(broker, jid)
        record.mark(folder, "cancelled")
        say(f"cancelled: job {jid} closed, its native runs stopped; nothing written to {out}")
        return CANCELLED_EXIT
    if failed:
        log.close()
        record.mark(folder, "failed")
        try:
            failed += failures.remote(broker.call("state", {"job": jid}))   # its workers' failures too
        except BrokerDown:
            pass
        failures.report(say, failed, len(ranges))
        _close(broker, jid)
        return 1
    state = {}
    if not down.is_set() and not errors:
        try:
            state = broker.call("state", {"job": jid}, patience=PATIENCE)
        except BrokerDown as exc:
            broke(exc.plain(), bool(exc.refused))
    if state.get("errors"):                      # ran again elsewhere: where to read why, not the tail itself
        who = ", ".join(sorted({str(e.get("label") or e.get("worker")) for e in state["errors"]}))
        say(f"{len(state['errors'])} shard(s) failed on {who} and ran again elsewhere; why: {folder / 'logs'}")
    missing = [(a, k) for a, k in ranges if not shard_path(folder, a).exists()]
    if missing:
        # Never a failure for want of the broker (126), and never silent or one shard at a
        # time (aicomplete 209-211 lost 6-12 min each to that): `main_slots` at once, said.
        _close(broker, jid)                      # no worker writes into this job any more
        why = (f"the broker dropped out mid-job: {lost[0][0]}" if lost
               else "a main-box slot stopped (main.log has why)" if errors else "the broker handed out no more shards")
        code = _finish_here(r, cwd, folder, args, missing, own, log, why, len(ranges))
        if code:
            log.close()
            record.mark(folder, "cancelled" if code == CANCELLED_EXIT else "failed")
            if code == CANCELLED_EXIT:
                say(f"cancelled: its native runs stopped; nothing written to {out}")
            return code
    for p in own.values():
        p.unlink(missing_ok=True)                # copies another worker's beat in
    log.close()
    merged = out.with_name(out.name + f".farm{os.getpid()}.tmp")
    with open(merged, "wb") as f:
        for a, _ in ranges:
            f.write(shard_path(folder, a).read_bytes())
    os.replace(merged, out)
    record.record(folder, key, args, ranges, state, out, time.time() - t0, notes.get("fallback", ""), item)
    _close(broker, jid)
    return 0


def _land(folder: Path, a: int, tmp: Path) -> None:
    """A main-box output into `shards/`, with its note (who ran it)."""
    dest = shard_path(folder, a)
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        write_who(dest, MAIN_DONE)
        os.replace(tmp, dest)
    except OSError:
        if not dest.exists():
            raise


def _finish_here(r: settings.Remote, cwd: Path, folder: Path, args: list[str], missing: list[tuple[int, int]],
                 own: dict[int, Path], log, why: str, total: int) -> int:
    """The shards not yet in, done on the main box: those it already ran (`own`) are kept,
    the rest run `main_slots` at once. 0 when every one is in; else the first native exit
    code, or CANCELLED_EXIT."""
    kept = [a for a, _ in missing if a in own and own[a].exists()]
    for a in kept:
        _land(folder, a, own.pop(a))
    todo = [(a, k) for a, k in missing if a not in kept]
    width = max(1, min(r.main_slots, len(todo)))
    say(f"{why}; {total - len(missing)} of {total} shards were in. Finishing the other {len(missing)} on the "
        f"main box" + (f" ({len(kept)} already run here, kept)" if kept else "")
        + (f", {width} at a time" if todo else ""))
    lock, codes = threading.Lock(), []

    def one(n: int) -> None:
        while not CANCEL.is_set():
            with lock:
                if not todo or codes:
                    return
                a, k = todo.pop(0)
            if shard_path(folder, a).exists():
                continue
            tmp = folder / "main" / f"{a:012d}.here{n}.out"
            code, why = run_shard(r.native, cwd, a, k, tmp, args, log=log, stop=lambda: shard_path(folder, a).exists())
            if code == -1 and shard_path(folder, a).exists():
                tmp.unlink(missing_ok=True)
            elif code != 0 or not tmp.exists():
                with lock:
                    codes.append({"seeds": (a, k), "code": code, "who": "the main box", "tail": why})
                return
            else:
                _land(folder, a, tmp)

    threads = [threading.Thread(target=one, args=(i,), daemon=True) for i in range(width if todo else 0)]
    for t in threads:
        t.start()
    for t in threads:
        while t.is_alive():
            t.join(0.25)
    if CANCEL.is_set():
        return CANCELLED_EXIT
    if codes:
        failures.report(say, codes, total)
        return codes[0]["code"] or 1
    say(f"all {total} shards in")
    return 0


def _close(broker: Broker, jid: str) -> None:
    try:
        broker.call("close", {"job": jid})
    except BrokerDown:
        pass


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    control = os.environ.get(settings.CONTROL_VAR)
    try:
        r = settings.load(Path(control)) if control else None
    except settings.RemoteError as exc:
        say(str(exc))
        return 2
    if argv[:1] == ["--build"] and len(argv) == 3 and r:
        return build_bundle(r, argv[1], Path(argv[2]))
    if argv[:1] == ["--cancel"] and r:
        return cancel(r, os.environ.get(settings.ITEM_VAR, ""), everyone="--all" in argv[1:])
    try:
        opts, argv = options(argv)
    except ValueError:
        opts, argv = {}, []
    rev = opts.pop("at", None)
    if len(argv) < 3 or not argv[0].isdigit() or not argv[1].isdigit():
        print(f"usage: {settings.COMMAND} [--at <commit>] [--native-only] [--shard-seeds N] <first seed> <count> "
              "<out file> [project args…]", file=sys.stderr)
        return 2
    first, count, out, args = int(argv[0]), int(argv[1]), Path(argv[2]).resolve(), argv[3:]
    if r is None:
        say(f"no [remote] settings (${settings.CONTROL_VAR} unset or no section)")
        return 2
    try:
        out.parent.mkdir(parents=True, exist_ok=True)    # aicomplete 238, 240: a missing out/keep/ crashed the merge
    except OSError as exc:
        say(f"can't make the output folder {out.parent}: {exc}")
        return 2
    CANCEL.clear()
    old = _on_stop(lambda *_: CANCEL.set())
    try:
        code = _dispatch(r, first, count, out, args, rev, opts)
    finally:
        _on_stop(old)
    if code == 0:
        note_seeds(r, first, count, args)
    return code


def options(argv: list[str]) -> tuple[dict, list[str]]:
    """The leading options: `--at <commit>` (133), `--native-only` and `--shard-seeds N` (147:
    a costly agent's browser shards took 60-90+ min for 2 games, aicomplete 316). ValueError
    for one missing its value."""
    opts: dict = {}
    while argv and argv[0].startswith("--"):
        name, eq, value = argv[0].partition("=")
        if name == "--native-only" and not eq:
            opts["native_only"], argv = True, argv[1:]
            continue
        if name not in ("--at", "--shard-seeds"):
            break
        if not eq:
            if len(argv) < 2:
                raise ValueError(name)
            value, argv = argv[1], argv[2:]
        else:
            argv = argv[1:]
        if not value or (name == "--shard-seeds" and (not value.isdigit() or int(value) < 1)):
            raise ValueError(name)
        opts[name[2:].replace("-", "_")] = value if name == "--at" else int(value)
    return opts, argv


STOP_SIGNALS = ("SIGINT", "SIGTERM", "SIGBREAK")   # SIGBREAK: Windows' Ctrl-Break, the console stop


def _on_stop(handler) -> dict:
    """Route every stop signal to `handler` (a dict from an earlier call restores each);
    returns what was there. Off the main thread, nothing."""
    old = {}
    for name in STOP_SIGNALS:
        if (sig := getattr(signal, name, None)) is None:
            continue
        try:
            old[name] = signal.signal(sig, handler[name] if isinstance(handler, dict) else handler)
        except (ValueError, OSError, KeyError, TypeError):
            pass
    return old


def _is_farm(pid) -> bool:
    import psutil
    try:
        return isinstance(pid, int) and pid != os.getpid() and "conductor.remote.client" in " ".join(
            psutil.Process(pid).cmdline())
    except psutil.Error:
        return False


def cancel(r: settings.Remote, item: str, everyone: bool = False, live: bool = True) -> int:
    """`farm-seeds --cancel [--all]`: stop this item's running farm-seeds (every item's with
    `--all`): its process tree is killed (its native shards with it) and its broker job closed,
    so workers drop their shards at once. `live=False`: only jobs whose farm-seeds is already
    gone (a hard kill), which each new run tidies first. Returns 0."""
    from .. import procs
    broker, n = Broker.find(r), 0
    for owner in sorted((r.state / "jobs").glob(f"*/{OWNER}")):
        try:
            o = json.loads(owner.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        alive = _is_farm(o.get("pid"))
        if (alive and not live) or (not everyone and live and o.get("item") != item):
            continue
        if alive:
            procs.kill_tree(o["pid"])
        if broker:
            _close(broker, owner.parent.name)
        owner.unlink(missing_ok=True)
        n += 1
    if live:
        say(f"cancelled {n} run(s)" + ("" if everyone else f" of item {item or '(none)'}"))
    return 0


SEEDS = "seeds.jsonl"       # under the remote state folder: every finished run's item and seed range


def note_seeds(r: settings.Remote, first: int, count: int, args: list[str]) -> None:
    """One line per finished run: the item's *Kept reads* rows name the seeds its read spent
    (aicomplete 209 checked 204's r90 read for reuse; its seeds were spent)."""
    try:
        r.state.mkdir(parents=True, exist_ok=True)
        with open(r.state / SEEDS, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps({"item": os.environ.get(settings.ITEM_VAR, ""), "first": first, "count": count,
                                 "args": args, "range": r.range,      # seeds or cases (161)
                                 "at": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")
    except OSError:
        pass


DIRTY = "warning: uncommitted changes"   # its stderr line on a dirty tree


def source(root: Path, key: str) -> None:
    """Say which commit the native command runs from; on a dirty tree, warn: no commit holds
    that code, and a wasm build that took only committed code would differ (aicomplete 213)."""
    head, _, dirty = key.partition("-")
    if not dirty:
        say(f"native from commit {head}")
        return
    try:
        lines = subprocess.run(["git", "status", "--porcelain"], cwd=str(root), capture_output=True, text=True,
                               encoding="utf-8", errors="replace", **NO_WINDOW).stdout.splitlines()
    except OSError:
        lines = []
    names = [x[3:] for x in lines if x.strip()]
    shown = ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")
    say(f"native from commit {head} plus uncommitted changes")
    say(f"{DIRTY} ({shown or 'untracked files'}): "
        "the farm builds from them, but no commit holds the code this read ran, and a bundle build that "
        "takes only committed code would run different code. Commit before you farm")


def rev_key(folder: Path, rev: str) -> tuple[Path, str]:
    """`--at <rev>`: the repo's root and the commit's full sha (its key is the first 12, as a
    clean tree at that commit would have)."""
    def git(*a: str) -> str:
        return subprocess.run(["git", *a], cwd=str(folder), capture_output=True, text=True, check=True,
                              encoding="utf-8", errors="replace", **NO_WINDOW).stdout.strip()
    return Path(git("rev-parse", "--show-toplevel")), git("rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}")


def _dispatch(r: settings.Remote, first: int, count: int, out: Path, args: list[str], rev: str | None = None,
              opts: dict | None = None) -> int:
    cancel(r, "", live=False)                    # a hard-killed run's job, closed now, not at its heartbeat's end
    opts = opts or {}
    if rev:
        return _dispatch_at(r, first, count, out, args, rev, opts)
    try:
        root, key = repo_key(Path.cwd())
    except (subprocess.CalledProcessError, OSError):
        root, key = Path.cwd(), ""
    if key:
        source(root, key)
    pinned = None
    if key and r.pin:
        try:
            pinned, copied = tree.take(r.state, root, key)
            say(f"runs from farm tree {pinned} (the code as it is now; {copied} file(s) copied in)")
            tree.add_args(root / r.dir, pinned / r.dir, args)
        except tree.TreeError as exc:
            say(f"{exc}; running from the working tree")
    try:
        return _dispatch_in(r, pinned or root, key, first, count, out, args, pinned, opts)
    finally:
        if pinned:
            tree.release(pinned)


def _dispatch_at(r: settings.Remote, first: int, count: int, out: Path, args: list[str], rev: str,
                 opts: dict) -> int:
    """`--at <rev>` (133): build and farm that commit, not the working tree, so both sides of a
    paired read farm (aicomplete 270 ran its old side natively). Always in a farm tree, `pin` or not."""
    try:
        root, sha = rev_key(Path.cwd(), rev)
    except (subprocess.CalledProcessError, OSError):
        say(f"--at {rev}: not a commit in this repo")
        return 2
    key = sha[:12]
    named = "" if sha.startswith(rev.lower()) else f", resolved now: give later queued runs {key}"   # 184
    say(f"native from commit {key} (--at {rev}{named}; the working tree is not used)")
    try:
        pinned, copied = tree.take(r.state, root, key, rev=sha)
    except tree.TreeError as exc:
        say(str(exc))
        return 2
    try:
        say(f"runs from farm tree {pinned} (commit {key}; {copied} file(s) copied in)")
        tree.add_args(root / r.dir, pinned / r.dir, args, missing_only=True)
        return _dispatch_in(r, pinned, key, first, count, out, args, pinned, opts)
    finally:
        tree.release(pinned)


def _dispatch_in(r: settings.Remote, root: Path, key: str, first: int, count: int, out: Path, args: list[str],
                 pinned: Path | None, opts: dict | None = None) -> int:
    cwd = root / r.dir if r.dir else root
    opts = dict(opts or {})
    if r.build_inputs and key:                   # 175: bundles (and the tree's native build) keyed on inputs
        opts["inputs"] = inputs.digest(r.build_inputs, root, pinned)
    if r.native_build and (code := inputs.native_build(r, cwd, pinned, opts.get("inputs", ""), run_simple, say)):
        return code
    if not key:
        return run_local(r, cwd, first, count, out, args, "not in a git repo")
    if any(not a or any(c.isspace() for c in a) for a in args):
        return run_local(r, cwd, first, count, out, args, "an argument holds a space, which the wasm side can't keep")
    if count * r.seed_seconds < r.local_below_seconds:
        return run_local(r, cwd, first, count, out, args, f"estimated {count * r.seed_seconds:.1f}s, "
                                                          f"under {r.local_below_seconds:g}s")
    broker = Broker.find(r)
    if broker is None:
        return run_local(r, cwd, first, count, out, args, "no broker")
    try:
        broker.call("status", {"key": key}, timeout=STATUS_TIMEOUT)["live"]
    except (BrokerDown, KeyError) as exc:
        why = exc.plain() if isinstance(exc, BrokerDown) else "no `live` in its reply"
        return run_local(r, cwd, first, count, out, args, f"broker unreachable ({why})")
    # Sharded even with no worker connected: one that joins mid-job takes the shards still pending.
    return farm(r, cwd, key, broker, first, count, out, args, pinned, opts)


if __name__ == "__main__":
    # Run the imported module, not this `__main__` copy: `failures.run_shard` imports
    # `conductor.remote.client`, and a second copy's CANCEL never hears the stop signal,
    # so a Ctrl-Break waited out every running shard.
    from conductor.remote import client
    sys.exit(client.main())
