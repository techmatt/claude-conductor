# Memory

Code: `memory.py`, with the Windows parts (`GetPerformanceInfo`, the launcher) in
`procs.py`. Found live, 2026-10-20 (`reports/20_memory_pressure_report.md`): at 2:16am
a Claude Code session judged the box low on memory and reaped its background commands.
One of them was the app; the app had started the daemon, and the daemon the executor,
so the tree kill took all three and nothing was logged until 7:01am. Windows itself
never logged a low-memory event.

**Samples.** Every `memory_sample_seconds` the daemon reads the box's commit charge
against its limit (RAM plus page file: what runs out on Windows) and free physical
memory, and walks each live item's process tree (the executor, a stage, a merge
executor, and everything under them) by kind: `claude` (the executor with its
in-process subagents and workflows), `chromium`, `vite`, `playwright`, `node`,
`python`, `shell`, `other`, with count and private bytes (RSS off Windows). One
compact JSON line per sample goes to `.conductor/memory.jsonl` (GiB, kinds in MiB,
items biggest first). Past 4 MB the file keeps only the last `memory_keep_hours`.
Each sample also rewrites the heartbeat (`beat` in `daemon.json`). No event is logged
per sample.

**Load** (61; `load.py`). Each sample also scans the box's processes (~0.3s at 270
processes) for CPU: busy percent, and the top four consumers since the last sample, as a
percent of the whole box. A process in an item's tree counts toward that item; one in
another project's item's tree toward that item, tagged with its project; conductor's own
(any `-m conductor…`, `conductor.exe` or `uv run conductor` command line: daemons, app,
broker, ask servers) as `conductor`; any other under its process name, as outside (103,
aicomplete 170: conductor's steady 3-4% and fractal-engine.exe read as outside). Other
projects' items come from their daemons: each writes its items' pids to
`.conductor/load-items.json` at every sample, and a sampler finds the other daemons by their
command lines (`-m conductor run <control>`); a command line is read once per process. It
is stored as `load` in the sample (`{cpu, top: [{who, cpu, item, of?}]}`, `of` the project or
`conductor`; none on the first sample, which has no rate), shown on the inbox's *Now* and
in `conductor status` while the sample is fresh (`load CPU 63%: aicomplete/034 41%,
fractals/012 9% (fractals), conductor 3%, MsMpEng.exe 2% (outside)`), and carried by the `memory` and
`memory_critical` events. Found live: aicomplete 030's benchmark lost its timings to a
`pytest -m ""` from another session, and 034 made the box lag, neither visible anywhere.

**Load warning** (68; awareness, not a limit, since 80). Under `load_warn_free_threads`
(2; busy percent of all threads) for 3 samples in a row (`LOAD_SAMPLES`) and
`load_warn_seconds` (180), the daemon logs `load_high` (inbox only, no toast since 70), again
every `load_tell_minutes` (15) while the stretch lasts. Only a running item whose own tree is
a real share of the load (`load.own_share`: since 130, 40% of the busy CPU) is messaged
once per stretch and never twice inside `load_tell_minutes` (130: under 80's rule, a quarter
of the box or 3 threads every 15 minutes, aicomplete 249 got eight tells while most of the
load was outside, and none changed what it did), and since 82 as information: let the unit in
flight finish and start the next one with fewer threads, never kill and relaunch running work
for load alone (fractals 022, 026 and 028 each restarted renders three or more times on "cut
their threads", minutes lost each time; both preambles' load lines say the same). Memory
pressure keeps its own messages; load from outside the items
is logged with `causes: []` and no item told. Found live: aicomplete 121 was told to cut at
3.8 free under 68's rule (4 free for ~90s), the load mostly Defender, ServiceShell and Chrome.
The caution that a rate or timing read now is inflated (aicomplete 068: such reads inflated a
budget) rides the event, the sample (`load.high: {since, free}` in `memory.jsonl`), *Now*'s
load line (`· **high** since 9:12am: timing reads inflated`) and, once per stretch, the next
`progress` or `wait_for` return (`memory.load_high`), so an item timing something checks one
call rather than being messaged. The budget the preamble sets (`load.run_threads()` threads, children counted; 143) is
unchanged. Memory sampling off means no warning.

**Writes.** Each tree also sums the bytes its tools have written (`Tree.writes`, Windows
I/O counters, so pipes count), leaving out the executor, shells, browsers and conductor's
own server and hooks, which tick over while idle. `still_writing` says whether that moved
in the last 90s (or 3 samples), which holds back a watch's `quiet` flag.

**Jobs.** On Windows, `procs.spawn` starts each executor (and stage, merge executor,
setup runner) suspended, puts it in a job object named for its pid and creation time,
then lets it run. Everything it starts is in the job, an orphan whose parent has exited
included, so the samples, the tells, `others` ("outside conductor's items"), a kill and
the reaper all see the item's real size. Found live, 2026-10-24 (Word Warriors 142, 144):
16–19 GB of an item's `chrome.exe`/`node.exe` (leftover Playwright runs) counted as
outside, a third to a half of its footprint. The job allows no breakaway (libuv's
detached spawns don't ask for it). A job's name lasts only while a handle is open: the
daemon holds one until the item is reaped (`release_job`), and plants a copy in the
executor, so a restarted daemon finds the job while the executor lives. Off Windows, or
after both a daemon restart and the executor's exit, the descendants walk plus `strays`
is all there is.

**Levels.** `ok`, `pressure`, `critical`: commit at or over `memory_*_percent` of its
limit, or free RAM at or under `memory_*_free_gb` (0 turns a threshold off). A level is
left only when it is clear by 3 points or 0.5 GiB, and has stayed clear for
`memory_calm_seconds` (300); a rise counts at once. Between samples every daemon tick
(`poll_seconds`, 2s) reads the box alone (`GetPerformanceInfo`, microseconds), and a
level that rises samples at once: found live 2026-10-24, commit went from 84% to 95%
inside one 30s interval, so ok jumped straight to critical with no pressure tell first. So a box hovering at a threshold
doesn't flap: found live, Alienware's `OCControl.Service` on this box grew its private
memory by ~3 GiB a minute and was recycled near 9–10 GiB, swinging free RAM by gigabytes
every few minutes. Free RAM is the main signal: with an auto-managed page file Windows grows
the commit limit on demand, so commit sat at 87% through an ordinary test run on this
box (limit 36.6 GiB idle, 40.6 under load), which is why the commit defaults are high. On each change the daemon logs `memory` (into or out of pressure; panel only since 115) or
`memory_critical` (red, toasted). Each names the commit, limit, percent and free GiB,
the five biggest item × kind rows, the three biggest process names outside conductor's
items (a full scan, so only on a change), the load, and what conductor does now.

**Guard.** While the level is not `ok`, nothing new starts: no launch, resume or
stage (the queue keeps its order, and the inbox's *Now* line and `conductor status`
say *launches and stages paused*). Each running item is sent a `tell` (`by:
conductor`, `MEMORY_TELLS` in `daemon_memory.py`) when the level changes: at pressure, cut
parallelism (one browser and one test worker, close idle servers, no new parallel
subagents or workflows); at critical, one process at a time and commit work so far;
back at ok, it may return to normal. A running executor is **never** killed for
memory. A critical level also says, in its event and toast, to close what Matt can.

**Leftovers.** When an item's executor exits (any outcome), and when a stage is
discarded, conductor kills what it left running in its worktree (`reaped`, with each
process and the MiB freed). A leftover is an **orphan** (its parent is gone: it
outlived the executor or the shell that started it) started while the item ran (5s
before its start, up to now) whose working folder is the worktree or under it, or a
tool (`chromium`, `vite`, `playwright`, `node`, `python`, `shell`) whose command line
names the worktree, or anything still in the executor's job (*Jobs*). It is killed with
everything under it. A terminal or editor Matt
opened on the worktree has a live parent, so it is never matched. Never reaped: a run
target's process tree, another item's or a stage's, or the daemon and its parents. The
scan reads creation times and psutil's parent map first (a working folder costs ~10ms
per process), about 0.15s on a box of 400 processes. Items run in the main checkout (`worktrees = false`)
are never reaped. A leftover worktree's removal retry (`leftovers.json`) reaps first,
with the window from the item's `start` event to its `finish`: found live, 030's Vite
preview and twenty waiter loops (`tail`, `grep`, `bash`) held its worktree for a day.

**Death made visible.** A clean stop removes `daemon.json`, so one left by a process
that is gone means the daemon died. The next start logs `daemon_died` (red, toasted)
with the dead pid, its last heartbeat, how long nothing ran, the last memory sample,
and what was in `running/`. The app's header and `conductor status` say **died** (with
the last heartbeat) instead of *not running*, and **not answering** for a live daemon
whose heartbeat is more than three samples (at least 90s) old.

**The app toasts it at once** (139, `app/heartbeat.py`): `daemon_died` waits for the next
start, so fractals' death (Nov 18 5:45pm) went unseen 14h41m. Each app refresh checks every
project's daemon. One that **died** or that lives but has **not beaten for
`STUCK_SECONDS` (180)** raises one error toast naming the project (`fractals: the daemon
died`, with the pid, last heartbeat and how long ago), and the header's daemon button
becomes **Restart daemon** (died: a plain start, which adopts the running items) or
**Restart daemon…** (hung: asks, kills the daemon's own process, never its executors, then
starts one; `actions.restart_daemon`). One toast per daemon (its pid and start time): the
keys toasted are kept in the app's settings (`daemon_toasted`), so neither another tick
nor an app restart repeats it. A death must stand `GRACE_SECONDS` (10) first, so a
self-restart's handover is not one. A daemon stopped on purpose (a `stop: daemon` signal
from the app or a planner, Ctrl+C, a restart) removes `daemon.json` and stays quiet.
`toasts = false` puts it in the app's status bar instead.

**The app restarts a dead daemon** (149). Nov 23 6:15pm the power button shut the PC down
(Fast Startup: Winlogon's sign-out, event 7002, then a hibernate logged as sleep): every
process of the session ended, five daemons, their executors and the app among them, with no
event of their own. Nothing came back until Matt relaunched the app at 6:53pm, which
toasted; helium-hustle 075 lost 80 minutes. Now a death whose daemon had lived at least
`MIN_LIFE_SECONDS` (120) is restarted by the app at once (a plain start: running items are
adopted, a cut session resumes in place) and toasts `<project>: the daemon died;
restarted`, naming Windows' reason and what it adopts, about 12 s after the kill (measured
in the sandbox). A younger death (a crash loop) and a hang only toast, as before. Both
`daemon_died` and the app's toast name the reason from the System log (`winupdate.why_down`:
sign-out 7002, shut-down asked 1074, unexpected stop 6008, power loss 41, within 5 minutes
of the last heartbeat). The app dies with a sign-out too: `conductor autostart on` puts
`conductor-app.cmd` in the Startup folder, so the app starts at logon on its remembered
projects and restarts each dead daemon (`off` removes it, `status` says which).

**A crash is a death too** (162, `daemon_crash.py`). helium-hustle, Dec 1 5:13am: an
AttributeError in the hung-wait check (`runlog.open_wait` met a `permission_denied` line whose
`message` is a string) ended the daemon, and `run_forever`'s `finally` removed `daemon.json`
as a clean stop does. The app saw a stopped daemon (no toast, no restart), the 6:49am start
logged no `daemon_died`, and a 9-hour run went 90 minutes unguarded. Now an uncaught exception
keeps `daemon.json`, adding `error` (the traceback's last line), `error_where` (innermost
frame) and `error_at`, so the app toasts and restarts it like any death, naming the error.
The next start's `daemon_start` carries `previous_end` and `previous_error`, `daemon_died`
carries `error` and `where` (a death with none recorded takes the traceback that ends
`daemon.out.log`, if one does), and the new lock keeps them as `previous`: `conductor status`,
the planner's status line and the session digest say `the previous daemon run ended
abnormally at <time>: <error>` while that daemon lives. Every stream-json reader goes through
`runlog.message_content`, which takes any line shape.

**Optional checks never end a tick.** The hung-wait check, memory and load sampling, the disk
sweep, the update-restart check, the remote broker's keep-alive, retros, the inbox write and
toasts run through `_optional`: an exception other than OSError is one `warning` (check,
error, where) per check and exception type, and the tick goes on. An OSError still takes the
recover-in-place path. Signals, requests, launching, judging, merging, pushes, the night shift
and the scheduler keep their handling: a bug there should stop the daemon loudly.

**Staging is cheap already.** A staged item holds no process while it waits for its
lock: the stage session ends with its plan, and the resume is a new
`claude --resume`.
