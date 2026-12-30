# farm-seeds: its source and stopping it

What `farm-seeds` says about the code it runs, why a shard failed, and how a run is stopped
without leaving work behind (`src/conductor/remote/client.py`). The command itself, its shims and
the item's prompt paragraph: `remote-workers.md`, *The executor interface*.

## Its output file

`<out file>`'s folder is made first if missing.

## Options for a costly job

Before the first seed, `farm-seeds [--at <commit>] [--native-only] [--shard-seeds N] …`
(`--shard-seeds=N` too; a bad value prints the usage, exit 2):

- **`--native-only`**: no browser takes the job's shards (`Job.native_only` on the board), and
  no wasm bundle is built for it: the main box and local-remote workers run them.
- **`--shard-seeds N`**: shards of N seeds instead of `[remote] shard_seeds`, for a job whose
  seeds cost minutes each (or seconds: larger shards, fewer handovers).

## Who is joined

`farm-seeds --workers` lists the workers joined now besides the main box, from the broker's
`status.json` (what the digest's *Now* line counts), and exits 0:

    1 remote worker(s) joined:
    - Work laptop: browser, 8 cores, idle

or `no remote worker joined: farms run on the main box` (with `(no broker is serving)` when
that file is over 10 s old). An executor runs it before saying anything about workers; with
none it farms locally and says so in a `progress` line, never an `ask` (`remote-workers.md`,
*Launched alone*).

## A cold bundle

When the job's wasm bundle isn't built yet and a browser is joined, the main box's slots
hold off until the bundle is ready or failed, for at most 90 s (`remote/coldbundle.py`):
`farm-seeds: a browser is joined and the wasm bundle for <key> is building: the main box
waits for it (at most 90 s) before its N shard(s)`, then `the bundle is settled after 74 s:
the main box starts` (also in the job's `main.log`). The job's heartbeat runs meanwhile, so
the broker keeps it. With no browser joined, or a bundle already built, nothing waits.
The bundle is not primed at the item's launch, because the bundle's key is the farm-time tree, which the executor's edits usually move.

## Its job record

`jobs/<id>/job.json` is written when the job starts, `state: running` with `key`, `args`,
`out`, `first`, `count`, `shard_seeds`, `native_only`, `item`; a run that stops without its
output sets `state: cancelled` or `failed`, and a finished one replaces it with the full
record (`state: done`, who ran each shard, engines, references). So a stopped job's shards
(`shards/<first seed>.out`) say what they are. A project's native command may lead only the
job's first shard with its header; with `[remote] header` set (a command, `{args}` `{first}` `{count}` filled like
`native`), its stdout for the job's whole range is written once to `jobs/<id>/header`. The
shard files themselves stay the native command's bytes: the merged output must equal a local
run's. Old jobs are pruned (`retention.md`).

## A failed shard's cause

Each shard's native run writes its output (stdout and stderr) to a file of its own; a failure
keeps the last 20 non-blank lines (`src/conductor/remote/failures.py`). On a failed run,
`farm-seeds` prints each distinct failure once, with its shards' count and that tail:

    farm-seeds: 3 of the 4 shards failed the same way (exit 2, on the main box; first seeds 0..9); its output ends:
      | config: city_cut_at = 9 is out of range 0..5 (seed 0)

Tails differing only in numbers (seeds) count as the same way. The same holds for a local run
(no broker, or a small job: `shard seeds 0..3 failed (exit 2, on the main box)`) and for workers:
a local-remote worker sends its tail with a failed result, a browser tab its exception (`error`).
The board keeps those on the job (`state`'s `errors`, the last 50) and in
`jobs/<id>/logs/<worker>.log`. A worker's failed shard runs again elsewhere, so on a run that
succeeds `farm-seeds` names the worker and that `logs/` folder, never the tail. The tail can say
"error" and end an item's `wait_for`, which is fine because `farm-seeds` exits straight after.
The main box's whole output still goes to the job's `main.log`.

## The farm tree it runs from

With `[remote] pin` (default `true`), every step of a run happens in a **farm tree**, a copy
of the repo's files (tracked, plus untracked and unignored: the set the job key hashes) made
at its start: `native_build`, the fingerprint, the main box's native shards, a local-remote
worker's (the job's `cwd`) and the wasm build (which holds the tree while it runs, even past
the job). Its second stderr line says `farm-seeds: runs from farm tree <path> (the code as it
is now; N file(s) copied in)`. `src/conductor/remote/tree.py`; tests `test_remote_tree.py`.

- **Why.** Otherwise each step reads the item's working tree while the executor edits it, and
  a build beside a farmed read fails with "Access is denied" on the `target/release` exe its
  shards hold.
- **Where.** `.conductor/remote/trees/<n>/`, with `<n>.json` (its key, the files it copied, its
  holders). Runs of one key share a tree. The repo's
  `worktree_skip` files are left out, as in item worktrees (`--at` archives hold them all).
  Superseded build output is cleared hourly (`retention.md`).
  Deleting `trees/` while no farm runs only costs a full build.
- **Which tree a key takes** (`tree._pick`): the one already holding it; else an idle one (no
  live process holds it) whose last good native build is this code's (*Bundles keyed on build
  inputs*); else a new one while fewer than `keep_trees` (2) are idle; else the least recently
  used idle one, synced (changed files only, with a fresh mtime, so its build is incremental:
  `target/` stays in the tree). So two revisions farmed in turn (`--at A`, `--at B`, A, B…)
  each keep a tree, and going back to either builds nothing. A third revision takes over the
  older one's tree: farm three or more arms one arm at a time. A tree's first build is a full one.
- An argument naming a file the tree lacks (a spec in a git-ignored folder) is copied in at
  the same place; a file outside the repo is read where it is.
- The item's own `target/` is never built or locked by a farm: an item that runs the native exe
  itself builds it itself. `pin = false` runs in the working tree.

## Bundles keyed on build inputs

Without `[remote] build_inputs`, a job's key is its commit (plus a dirty hash), so any commit,
a doc or a results script too, rebuilds the wasm bundle
before the next farm. With `build_inputs = ["crates", "Cargo.toml", "Cargo.lock", "web/farm"]`
(repo-relative `paths:`-style globs, `globs.py`: a folder covers what is under it), the key is
`in` + 12 hex of the hash of the covered files (path and content, from the farm tree's record)
and the native fingerprint. `src/conductor/remote/inputs.py`; tests `test_remote_inputs.py`.

- The job's key, its bundle folder and `job.json`'s `key` are that `in…` key; stderr says
  `farm-seeds: bundle key in… (build inputs, not commit <sha>)`, adding `: its bundle is built,
  reused` when it is. The farm tree is still the commit's.
- **Trust.** The fingerprint is in the key, so a glob list that misses a file the native code
  reads gets a fresh bundle once the fingerprint moves; the gate decides trust as before.
- **Native build.** A farm tree records its last good `native_build` (`<n>.json` `built`: a hash
  of the inputs digest and the command, cleared while a build runs); a farm with the same one skips it:
  `farm-seeds: native_build skipped: its build inputs are unchanged since this farm tree's last build`. List every file the
  builds read: a native build skipped on a stale list runs a stale exe.
- Shown on the sandbox: a doc-only commit's farm kept the key and reused the bundle; `--at` A, B, A, B took
  23, 27, 1.1 and 1.1 s, the last two with both builds skipped.

## A named commit: `--at`

`farm-seeds --at <commit> <first seed> <count> <out file> [args…]` (or `--at=<commit>`) builds
and farms that commit instead of the working tree, so both sides of a paired read farm. The commit's files
come from `git archive` into a farm tree (`tree.take(..., rev=)`), always, `pin` or not; its
key is the commit's first 12 hex digits, as a clean tree there would have, so the bundle
cache is shared. An argument naming a file the commit lacks is copied in from the working
tree; one it has keeps the commit's version. Its first line reads `farm-seeds: native from
commit <sha> (--at <rev>; the working tree is not used)`; a rev that isn't a commit exits 2.
A symbolic rev (`HEAD`, a branch) resolves when that farm-seeds starts, so the line adds
`resolved now: give later queued runs <sha>`, and the farm paragraph says to pin each sha once
when queuing a run of arms (conductor has no arm queue to pin it in).
Synced from a commit, a tree compares files by hash, never size and mtime: `git archive`
stamps every file with its commit time, so two commits in the same second would look unchanged.

## The commit it runs from

Its first stderr line names the commit the native command runs from:
`farm-seeds: native from commit <sha>` (12 characters). On a dirty tree (a tracked change
or an untracked, unignored file: the same test as the job key, `repo_key`) that line adds
"plus uncommitted changes", and a second follows:

    farm-seeds: warning: uncommitted changes (<up to 5 paths> and N more): the farm builds
    from them, but no commit holds the code this read ran, and a bundle build that takes
    only committed code would run different code. Commit before you farm

The farm tree holds the uncommitted changes for both builds, but a read is only
reproducible from a commit.
It warns and carries on; it never refuses.

## Stopping a run

- **`farm-seeds --cancel`** stops this item's runs (`CONDUCTOR_REMOTE_ITEM`); `--all`, every
  item's. A run keeps `owner.json` (`{pid, item}`) in its job folder while it lives; cancel
  kills that process tree (only if the pid is still a farm-seeds, so a reused pid is safe)
  and closes the job on the broker, so workers drop its shards at once (`Board._unwanted`).
  It says `farm-seeds: cancelled N run(s) of item <id>` and exits 0.
- **Ctrl-C, Ctrl-Break or SIGTERM** set its cancel: the main-box slots stop, their native
  runs are killed at once, the job is closed and it exits 130 (`CANCELLED_EXIT`) within a
  second, writing nothing to `<out file>`. A run that stayed local stops the same way, though its native command
  may have begun writing `<out file>`.
- **A hard kill** (TerminateProcess, as stopping its shell may do) runs no handler. Every
  native shard it starts sits in a kill-on-close job object (`procs.die_with_me`, Windows,
  nested in the executor's own), so the shards die with it and nothing is left locking
  `target/release/aic-sim.exe`. Its job stays on the broker until
  the next `farm-seeds` (any item's) closes every job whose owner is gone, or the broker
  drops it once its heartbeat has been quiet `max(lease_seconds or its floor, 3 ×
  fresh_seconds)` (`Board._active`): 10 minutes at `lease_seconds = 600`.

`native_build` (cargo) is not in that job: a build killed mid-way runs to its end.

Tests: `src/conductor/remote/tests/test_remote_cancel.py`.
