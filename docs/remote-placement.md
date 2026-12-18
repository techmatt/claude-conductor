# Remote workers: placement

Which machine runs a farm job's shards, and how many the main box runs at once. The
deal is `src/conductor/remote/placement.py` (pure); `Board.poll`, `Board.claim` and
`Board._share` feed it. Leases, drops and the broker going away are here too.

## The job

- No broker (or one not answering within half a second): the native command runs at once
  over the whole range. A lease is never waited out.
- A job estimated under `local_below_seconds` stays local.
- Otherwise the range is split into shards of `shard_seeds`, **whether or not a worker is
  connected**. A worker that joins mid-job takes shards at once.
- Sharding costs the main box little (sandbox, no worker): 28.5 s against 27.3 s bare,
  ~0.5 s fixed plus ~30 ms a shard, 17 ms of it a hidden console (`CREATE_NO_WINDOW`,
  not `DETACHED_PROCESS`: its children could open windows).

## Who runs a free shard: expected finish

A free shard goes to the worker expected to finish it soonest. Each time a worker asks
for work (a browser core's poll, a local-remote worker's, a main-box slot's claim), the
job's free shards are dealt one at a time, each to the slot that would finish it first:
when that slot is free (now, or when its shard is expected done) plus the worker's time
for a shard. The asker gets a shard only if the deal gives one to a slot of its that is
free now; otherwise it waits (a main-box slot polls again in 0.2 s, a browser core in
0.5 s), and the shard stays for the faster worker.

- **A worker's time for a shard**: its ms a seed a core measured in this job. Before that,
  the main box's rate here times the ratio last measured between the two (`Board.ratios`,
  kept in `board.json`; jobs differ in cost, so only the ratio carries over). A worker
  never measured beside the main box is taken at the main box's rate. Before the main box
  has a rate here, it is derived from a measured worker and its ratio, else the mean of
  what is measured, else `seed_seconds`.
- **Slots**: the main box's `main_slots`; a remote worker's cores. A busy slot is free at
  its shard's start (not its last renewal) plus its expected time; an overdue one is taken as needing a whole shard more.
  A remote worker's free cores count only while it polls (within 5 s): a tab that stops
  asking isn't waited for. Only workers that can take the job count: heard from, gated for
  its commit, with cores, not draining, paused or in error.
- **A tie** goes to a remote worker over the main box, and to the one asking over other
  remote workers. So an unmeasured tab, timed at the main box's rate, gets work and a rate.
- **A worker that fails a shard** gets none of that job's other shards, and the deal no
  longer counts it.

## Remote first while the box is loaded

While the main box is under sustained load (the stretch that sends `load_high`: fewer than
`load_warn_free_threads` free for `load_warn_seconds`, `memory.md`; the broker reads it from the
daemon's latest fresh sample every 2 s, `broker.main_load`) and a remote worker **will** take a
job, the main box takes none of that job's free shards (`Board._remote_first`): it is left out
of the deal, so they queue for the workers, a second job's too, however fast the main box
measured. A worker will take a job when it is heard from, has cores, has not failed a shard of
it, its gate for the key has not failed (pending counts), a browser's bundle is not failed or
building past `BUILD_STUCK_SECONDS` (still building counts) and the job is not `native_only`,
and it is not draining, paused or in error. With none (the worker gone, gated out, or the load
over), the deal is as above. Of the tail, only a stalled shard (past 1.5× its holder's expected
time) is copied on the main box; the "main box would finish in under half" copy waits for the
load to clear. Sandbox (`test_remote_first.py`): two 4-shard jobs, box
loaded, the laptop's 2 cores ran all 8 and the main box none.

**The split on the report.** At its finish each item's report gets a `farm:` header line,
`farm: 18 remote, 2 local shards (3 jobs; 1 run whole on the main box)`, also on the `finish`
event (`farm`), the inbox finish line and the *Unreviewed reports* digest
(`daemon_merge.farm_split`, `record.split`). It counts the kept shards of every job folder
still held that names the item (a shard's `.who.json`; none, as after the broker went away:
the main box), plus each run `farm-seeds` made whole on the main box (no broker, a small job:
`local-runs.jsonl` in the remote state). No farm, no line.

## `main_slots` is over every job

The main box runs at most `main_slots` shards at once over **all** open jobs: a claim
waits while that many are out on it, in this job or another. `farm-seeds` still starts
`main_slots` claiming threads per job; the broker holds the count. Sandbox walk: two 16-shard jobs at once with
`main_slots = 4`, never more than 4 native processes between them.

**Job order.** A free main slot goes to the oldest open job first: a claim waits while
an older open job still has shards nobody holds that the deal gives the main box
(`Board._older_first`). Rows of a multi-row farm finish in launch order, so launch the one
to read first first. Workers poll jobs oldest first, taking a newer job's shards only when the deal gives them none of an older one's.

## The tail

A main slot free while the deal keeps the free shards for a remote worker, or with none
left unleased, copies a shard out only on remote workers once each holder has run it past
1.5× its expected time (`board.OVERDUE`, `Board._overdue`), the most overdue first. Expected time is the holder's ms
a seed measured in this job, so a heavy spec's slow shards are expected slow; it is timed
from when the worker took the shard (`Shard.started`), never from its last check-in. With
none left unleased (the tail) it also copies a shard the main box would finish in under
half the time its holder still needs. The first copy back wins, and a
shard the main box is running is killed when a worker's copy lands (the worker's is dropped
when the main box's lands: "another copy is in"). A copy the main box lands while a browser
holds the shard is a loss for that browser's core count (`remote-cores.md`).

A failed shard is free at once (its lease goes with the result), and the worker that failed
it gets none of that job's others, so the main box's free slots take them straight away.
A spec newer than a worker's bundle is not detected before the first failure: open.

## Leases

A worker no longer heard from (`fresh_seconds`) loses its shards at once. One still heard
from keeps a shard while its check-ins name it (the page's hello and the local-remote
worker's beat list their cores' `[job, shard]` pairs: `Board.renew`), so a slow live
worker never loses one. One that never names it (an old page) loses it after
`lease_seconds` when set, else 4× the shard at the slowest ms a seed measured in the job
(at `seed_seconds` before any), never under 60 s (`Board.lease_for`). The main box's
leases hold while its job is open.

## Dropped shards and a broker that goes away

- **A shard nobody needs is dropped**: the page's hello reply names (`drop`) any shard
  its cores run whose job closed or whose other copy is in; the page replaces that core's
  Web Worker (a wasm run can't be interrupted) and the core goes idle. An idle core's poll
  also prompts a hello, so this holds in a hidden tab (its timers are throttled).
- A broker that stops answering mid-job is waited for 45 s (`client.PATIENCE`: a restart
  takes a few). One still gone, one that refuses a call (an HTTP error), or one that no
  longer knows the job: `farm-seeds` reads `broker.json` again and asks after the job, up to
  `client.RECONNECTS` (2) times, and carries on if it is back (`farm-seeds: the broker is
  back …`), handing in the shards it ran meanwhile. Failing that it closes the job and
  finishes the shards not yet in on the main box, `main_slots` at once, keeping the ones it
  already ran: `farm-seeds: the broker dropped out mid-job: <what it did>; N of M shards were
  in. Finishing the other K on the main box …`, then `all M shards in`. A run never ends
  with shards missing, and none of its lines has "error" in it, which ends an item's
  `wait_for` (`fail` defaults to failure lines, `error:` among them). A main-box slot that stops unexpectedly (its why in
  `main.log`) is finished the same way.
- **Shard outputs travel as files on the main box**: a main-box slot leaves its output
  in the job's folder and posts its path (`result` with `path`, loopback only, a file inside
  that job's folder); the broker moves it into `shards/` if it wins. Browsers still send theirs
  in the request, up to `broker.MAX_BODY` (256 MB).
- `farm-seeds` calls the broker every 2 s while its job runs; a job not heard from in
  `fresh_seconds` is no longer served (a killed item's job never starves the next) and is
  dropped after `lease_seconds` (60 s when unset).
