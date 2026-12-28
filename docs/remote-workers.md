# Remote workers

Opt-in and removable: a project's seeded simulation jobs can be spread over other
machines on the LAN. A browser tab is the main worker kind (nothing to install); the
main box keeps working and runs whatever no worker takes. All of it lives in
`src/conductor/remote/` (tests in `src/conductor/remote/tests/`).

## Off unless both opt-ins are present

- The project's `conductor.toml` has a `[remote]` section, and
- the item's front-matter says `remote: true`, or says nothing under `[remote] default =
  true`. The default skips readonly and template items; `remote: false` opts one out. An
  item with no `remote:` whose body names `farm-seeds` or remote workers farms too, readonly
  included; any
  other non-watch item gets a `farm-seeds` (`.conductor/remote/nofarm/`) that only says it has
  no farm and exits 2 (`remote.item_no_farm`).

Without the section: no broker, no port, no build, and an item's prompt, environment,
inbox and digest are the same text as without it (`test_remote_hooks.py` checks this).
`remote: true` in a project without `[remote]` (or with one that fails to load) **holds**
at the head of its queue: a `hold` event whose reason, in the inbox, digest and `status`,
reads `remote: true, but conductor.toml has no [remote] section; …`. It launches on the
first tick after a request adds the section (`remote.launch_hold`, from `state._hold`).
`remote: false` releases it. Only an explicit `remote: true` holds; `default` never does.
A remote item's paragraph says workers are Matt's: with none joined it farms anyway or
`ask`s him (`design: true`) to open the page, never sets up workers through conductor.
`[remote]` without the flag (or `default`) starts the broker but changes no item. An item
that farmed has `remote: true` on its `start` event, however it got it.

## Shape

- **The broker** (`broker.py`, its state in `board.py`, its views in `board_views.py`) is its own process, started by the
  daemon at its start for a project with `[remote]`, and kept across a daemon restart
  unless the section changed. It exits once the daemon has been gone a minute. If it
  dies, the daemon starts it again within 10 s (one warning); its jobs carry on (`remote-url.md`).
  By hand: `python -m conductor.remote.broker <control> [--stay] [--after <pid>]`; `--stay`
  serves with no daemon, `--after` is a handover.
- **LAN only, one shared token.** It binds `bind:port` (default `0.0.0.0:8770`, outside every port block, so a `[remote]` sets its own) and serves
  every path under `/w/<token>/`: the worker page, the wasm bundles and the job API.
  Workers pull: they poll for shards and post results; a worker never listens. The main
  box's own calls (jobs, claims, bundles, status) are taken from loopback only, without an
  `Origin` header, and so is a local-remote worker; every POST must be `application/json`,
  so a web page open on the main box can't forge one. Bodies are capped at 16 MB and a
  stalled connection drops after 30 s. The native command is the section's, never a
  request's. The token is `.conductor/remote/token`, kept out of every other file
  (`remote-url.md`). The app's **Copy worker link** gives the join URL.
- **Trust.** Anyone holding the token is trusted: the fingerprint gate catches a worker
  that computes differently, not one that lies (it is served the bundle, so it can pass the
  gate and post anything). Share the URL only on a LAN you trust.
- **Firewall.** The first time the broker binds, Windows asks whether to allow conductor's
  `python.exe` on networks. Allow **Private networks** only. Conductor never changes
  firewall settings itself.

## The project contract (`[remote]`)

| Key | Meaning |
|---|---|
| `native` | The native command for a seed range (a list): `{first}`, `{count}`, `{out}` filled in, an element `{args}` replaced by the item's arguments. It writes its output file at `{out}`. |
| `native_build` | Optional, run once per job before any native shard (e.g. `cargo build --release`). |
| `build` | The wasm bundle build; it writes the bundle into `{bundle}`. |
| `bundle_js` | The bundle's ES module (default `bundle.js`): default export `init()`, plus `fingerprint() -> string` and `run(first, count, args) -> string`, the shard's output text. |
| `fingerprint` | A command whose stdout (stripped) is the native reference: what a native worker must reproduce before it gets shards. The wasm reference is the bundle's own `fingerprint()` (`remote-trust.md`). |
| `merge` | `concat` (the default and only one): shard outputs in seed order. |
| `dir` | The commands' folder inside the repo (relative paths in commands resolve there). |
| `port`, `bind` | The broker's address (above). Never write a `token`: conductor takes it out (`remote-url.md`). |
| `host` | The join URL's host: this PC's name unless set (an IP, when other machines can't resolve the name). |
| `shard_seeds` (25), `seed_seconds` (0.05), `local_below_seconds` (10) | Shard size, and the size check: a job of `count × seed_seconds` under `local_below_seconds` stays local. |
| `default` (false) | `true`: an item without `remote:` farms unless readonly or a template (*Off unless…*). Not part of the broker's settings digest: changing it restarts nothing. |
| `start_cores` (4) | A browser worker's core count when its name is new; a known name keeps its learned plan (`remote-cores.md`), under the tab's cores and slider cap. |
| `accent` (`#7c9cff`) | The worker page's accent colour (`#rgb` or `#rrggbb`), so projects' tabs differ; its title is `project`. |
| `lease_seconds` (sized to the shard), `fresh_seconds` (10), `main_slots` (1) | How long a worker may hold a shard without renewing it (*Leases*); a worker not heard from in this long is gone; shards the main box runs at once, over every open job (`remote-placement.md`): a single-threaded native command's usual thread budget, else 1. |
| `pin` (true) | Farm from a pinned tree of the item's commit (`farm-seeds.md`). |
| `range` (`"seeds"`) | What `{first}` `{count}` index: `"seeds"`, or `"cases"` (case indices). With `"cases"`, `seeds.jsonl` records `range: cases`, *Kept reads* says `cases farmed: 0-359`, not `seeds spent`, the farm paragraph says no seed ledger takes them, and the preamble's calibration line drops its seed-ledger sentence. Not in the broker's digest. |
| `build_inputs` (none) | Globs of what the builds read: the bundle and the farm tree's `native_build` are keyed on those files, not the commit, so a doc-only commit rebuilds nothing (`farm-seeds.md`, *Bundles keyed on build inputs*). Not in the broker's digest. |
| `header`; `keep_*` | A command printing a job's header (`farm-seeds.md`); retention (`retention.md`). |

**A dead contract warns.** At daemon start, and after a commit to the main checkout
touching a script the contract names or a `build_inputs` file (or a change to the section),
the daemon checks that every program and script the commands name exists and that the
`fingerprint` command runs (exit 0, some output; 30 s cap) in the first repo holding `dir`.
A problem is one `warning` event, shown in the inbox and digest, never a hold; the same
problems don't warn again until they change:

    warning: remote contract broken: build script `scripts/farm/build.mjs` is missing;
    fingerprint `… farm --fingerprint` exits 2 (…); items run locally (fix `[remote]` in conductor.toml)

The check sees the main checkout's exe as built: a missing one with a `native_build` is "not built yet", and a stale one can pass
(`remote/contract.py`).

## The executor interface

A `remote: true` item gets `farm-seeds` first on its PATH (`.conductor/remote/bin/`,
a `sh` shim and a `.cmd` one), `CONDUCTOR_REMOTE_CONTROL` and `CONDUCTOR_REMOTE_ITEM`
(its id, which the worker page shows) in its environment, and one
paragraph at the end of its prompt naming the command:

    farm-seeds <first seed> <count> <out file> [args…]

It leaves at `<out file>` exactly what the native command leaves for that range (bytes,
line endings included), and says on its last stderr line where the shards ran. The
executor never sees placement. It runs locally (and says why) outside a git repo, when
an argument holds a space (the wasm side gets the arguments joined by spaces), or when
the fingerprint command fails. The shims run Python with `-P`, so a file in the item's
folder never shadows a module; the `.cmd` one mangles `%`, `^` and `&` in arguments.
The paragraph also says to commit before farming a change (a project's build may take
only committed code) and that a lost broker means the main box finishes, said
(`remote-placement.md`). Each run that exits 0 appends `{item, first, count, args, range, at}` to
`.conductor/remote/seeds.jsonl`, which the *Kept reads* rows read (`worktrees.md`).

Its farm tree (`pin`), commit, `--at`, `--native-only`, `--shard-seeds`, `--workers`, its job record, failed shards, `--cancel`, a cold bundle's wait: `farm-seeds.md`.

**Farming alone** (`remote/alone.py`, 216). Matt hears, once per item, that its farms run on the
main box alone: when it launches, if it asks for the farm itself (`remote: true`, or its prompt
names it: `remote.named`), else when a farm job of its own is open with no worker joined
(`status.json`'s `farming`, not a `--native-only` job). So an item with the farm only by `default`
that never uses it says nothing, and a worker leaving mid-item counts (helium-hustle 537). It is one `notify` (`by: conductor`, `farm_alone`), a toast `from the
conductor`, and a line under *Farming alone* in the inbox (brief too) and in `status` while the item runs
and nobody has joined: `<item> is farming with no remote worker joined: its farms run on the
main box alone; open the worker page on Work laptop, last here 12:41am (the app's Copy worker link
button) to share them`. The machine named is the browser worker seen last, within 7 days, among those that won shards and
aren't on the main box (`alone.usual`, from `board.json`). A worker or broker gone under 60 s
(`GRACE_SECONDS`) isn't missed yet. The queue receipt of an item naming the farm
`warning`s too when nobody is joined. The item hears it at launch (`remote_alone` in its prompt:
before a farm over ~15 minutes, look again with `farm-seeds --workers`).
**A missing worker is a notice, never a question** (200): the item farms on the main box and
says so in a `progress` line. The preamble and the staging template say a default needing Matt to act goes
through `progress` or `ask`, never PushNotification, which reaches no one headless.

A `remote` item that runs the native sim itself (the `native` executable's name, or any
executable under `out/`, with a seed range or game count: the flags `native` puts before
`{first}` and `{count}`, or two numbers in a row) gets one reminder to use `farm-seeds`
through the message hook, never a denial: a native run is the fallback. Each such call is logged in `.conductor/touch/<item>.native.jsonl`
(`rules.native_run`, `talk.farm_note`; `hooks.md`).

## Placement

`remote-placement.md`: a job under `local_below_seconds` (or with no broker) runs
locally; otherwise its shards go each to the worker expected to finish it soonest, the
main box running at most `main_slots` at once over every job; leases, the tail re-run,
dropped shards and a broker that goes away.

## Workers

- **The browser page** (`page/`): one Web Worker per core, the broker choosing how many
  (`remote-cores.md`). Closing the tab costs nothing but the shards it held, which run elsewhere. It
  is named in its Name box, else `Chrome on Win32` and the like; it compiles a bundle once
  for all its cores. What it shows: `remote-status.md`.
- **On a real laptop over Wi-Fi** (Chrome, 7 of 8 cores): it works in the background,
  minimised and locked (Web Workers aren't throttled): wasm 58 ms a seed in front, 64
  behind a tab, 66 minimised, 81 locked, against native 61. A closed lid sleeps it (its
  shards go to the main box); it rejoins on open, no new gate. 5,000 seeds: 34–50 s against
  303 s local, byte-identical.
- **The local-remote worker** (`python -m conductor.remote.worker <control> [--cores N] [--id ID]`, id `lr<pid>` by default): a
  second process on the main box speaking the same protocol with the native command, for
  tests and failure injection (`--bad-fingerprint`, `--die-after N`, `--fail-every N`,
  `--hang-after N`). A native worker for other PCs is not built; the protocol allows one
  (it would fetch the code instead of using the main box's folder).

## One URL for good

The join URL never changes and an open tab survives restarts, commits and new page
versions: `remote-url.md`.

## Status views

The page, the *Now* line, the app's chip and Workers tab: `remote-status.md`; the
planner's digest and the deadlines: `remote-diag.md`.

## Trust, builds, provenance

The token, the fingerprint gate (*Trust gate*), bundles and provenance: `remote-trust.md`.

## Runtime files (`.conductor/remote/`)

`broker.json` (pid, port, `url`, `url_ip`, `local`, settings digest, `handover`; just its pid and
`starting` until it serves), `status.json` (the app's view, every 2 s), `board.json` (the board,
every 2 s, for the next broker), `broker.log` (a port already taken
shows here; `port` lies in the project's port block, its last port by convention: `control-folder.md`, *Port blocks*), `token` (never print it: `remote-url.md`), `bin/`, `bundles/<commit>/` (with `wasm.fingerprint`; and
`<commit>.build.log`), `jobs/<job>/` (shards, logs capped at 2 MB per worker, `job.json`;
pruned: `retention.md`), `gates.log`, `steps.log` and `workers/` (`remote-diag.md`),
`selftest.json` and `selftest.log` (the worker test: `remote-status.md`).

## Removing it

Delete `src/conductor/remote/`, the three hooks (the end of `Daemon.startup` and the
`keep_broker` lines in `Daemon.tick`, in `daemon.py`; the `remote.wants` lines in
`daemon_setup._start_exec`, and `rec.get("remote")`'s in `daemon_machine._continue_interrupted`), the app's
optional import of `remote.app` in `app/window.py` (with `self.remote` and its refresh line), the imports
and `alone` lines in `inbox.py`, `planner_read.py`, `daemon_queue.py` and `check_farm_alone`, the import in `planner_mcp.py` (`hide_token`), `daemon_api.py`, `daemon_merge.py`, `disk.py` and `cli.py`, `remote` from
`items.FIELDS` and `Item`, the `src/conductor/remote/tests` entry of `pytest.ini`'s
`testpaths`, every project's `[remote]` section, and these docs with their index lines.
`inbox.now_files`, `ReposPanel.note_suffix` and `remote-diag.md` in `config.RUNTIME` may stay, as may the
imports `executor.py`, `kept.py` and `state.py` guard.

## The test project

`C:\Code\conductor-sandbox\sim` (a Rust crate, native and wasm) with `[remote]` in the
sandbox's control folder; cost per seed is `--cost N` (270000 ≈ 60 ms native). Built with
`--features std-math` (in `native_build`, and after `--` in `build`) it is the project that
keeps its fastest math: references differ (`remote-trust.md`).
