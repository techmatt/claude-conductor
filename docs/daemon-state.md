# The daemon's shared state

`Daemon` (`daemon.py`) is one class over 21 mixins, one `daemon_*.py` each. Its state is
plain attributes on `self`: 49 set in `Daemon.__init__`, 40 more in the mixins' own
`_init_*` methods. Any mixin may read or write any of them; this page says who does, so a
change to one field finds every hand on it. The tick (`Daemon.tick`) is a fixed sequence
of 26 steps; a field written early in it is fresh for every later step of the same tick.

To rebuild the tables: walk the `daemon*.py` ASTs for `self.<field>` stores, subscript
stores and mutating calls (`add`, `pop`, `discard`, `clear`, `update`, `setdefault`),
outside `__init__`/`_init_*`, and treat every other use as a read.

## Owned by one mixin

Each of these is written by its owner only (core may declare it in `__init__`, or pop a
finished item's entry); others at most read it.

| Owner | Fields |
|---|---|
| receipts | `_capturing`, `_capturing_rel`, `_noted`, `_pending`, `_pruned_at`, `_woke_for`, `parked_seen`, `proposed_seen` |
| restart | `_code_at`, `_code_refused`, `_refusal_warned`, `_restart_*` (4), `code_head`, `code_version`, the probes |
| watch | `_night_error`, `_stuck_at`, `_unwatched`, `_watch_at`, `_watch_seen`, `watch_keys` |
| push | `closeout_push`, `control_dirty`, `control_pushed_at`, `push_failing`, `push_wanted`, `pushes` |
| messages | `amend_refused`, `amend_waiting`, `awaiting_reply`, `delivered_seen`, `progress_seen`, `q_seen`, `_progress_sizes`, `blocked` (rebuilt whole each tick; core's in-place recovery empties it) |
| memory | `mem_level`, `_mem_at`, `_mem_clear_since`, `_load_*` (3); `mem_told`, `load_told`, `_writes` (core's `finish` pops the item) |
| hung | `_hung_at`, `_open_waits` |
| crash | `_crashed`, `_optional_failed`, `_prev_end` |
| toasts | `toasts` |
| signals | `stop_requested`, `report_stats`, `_by` (the signal being applied; read by api, messages, reorder, watch) |
| reorder | `_reorder_stuck` |
| merge | `regen_jobs`, `landings` (read by api, core, emergency, reap) |
| core | `_inbox_at`, `_inbox_key`; the collaborators `log`, `cfg`, `runner`, `tools`, `picker`, `on_pick`, `opener`, `notifier`, `echo` (set once, never reassigned) |

## Written by more than one

| Field | Writers | Read by | Can they disagree? |
|---|---|---|---|
| `holds` | core (`schedule`: set-asides and holds; `_forget`), merge (`_merge_hold`; `_end_landing` pops) | toasts | Yes: see below |
| `runs` | core (launch, recover, finish), setup, api (a retry's run), merge | 10 mixins | No: each writer adds or removes its own item |
| `stages` | core, setup | memory, reap, restart, signals, templates | No |
| `no_stage` | core, setup | — | No |
| `enqueued`, `invalid_seen`, `queued_hashes`, `queued_texts` | queue (`_scan_queue`), core (`_forget`, a launch undone by a rewrite) | retros | No: core's writes are removals or a re-seed |
| `snapshot` | core (startup, a request applied), guard | push | No: each retake follows a `_guard_check` |
| `_lock`, `_died` | core (acquire/release), crash | — | No: lifecycle, never in a tick |

**`holds`** is a dedupe map, item → the reason last logged, so a repeated `hold` is not
logged each tick. Three paths set it; none clears it when the hold lifts. Only a cancel
or reorder (`_forget`) and the end of a `land:` remove an entry, and `__init__` rebuilds
it from every `hold` event ever logged. So an item once held stays "held" (the
`next (held)` toast, `daemon_toasts.py`), and the same reason recurring after a lift is
never logged again (`daemon.py` `schedule`, `daemon_merge.py` `_merge_hold`). The fix is
one owner: a `_hold(item, why)` that says whether to log, and a lift on launch, stage,
landing and finish, with `__init__` keeping only holds no later `start`/`finish` passed.

## Core

The tick's own state is `runs`, `stages`, `landings`, `snapshot` and `stop_requested`:
every concern reads `runs`; recovery (`recover`, `_recover_in_place`) rebuilds `runs`,
`stages`, `no_stage`, `blocked` and `enqueued` from disk and leaves the rest standing.
