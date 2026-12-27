# The daemon's shared state

`Daemon` (`daemon.py`) is one class over 22 mixins, one `daemon_*.py` each. Its state is
plain attributes on `self`: 50 set in `Daemon.__init__`, 40 more in the mixins' own
`_init_*` methods. Any mixin may read or write any of them; this page says who does, so a
change to one field finds every hand on it. The tick (`Daemon.tick`) is a fixed sequence
of 27 steps; a field written early in it is fresh for every later step of the same tick.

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
| messages | `amend_waiting`, `awaiting_reply`, `delivered_seen`, `progress_seen`, `q_seen`, `_progress_sizes`, `blocked` (rebuilt whole each tick; core's in-place recovery empties it) |
| memory | `mem_level`, `_mem_at`, `_mem_clear_since`, `_load_*` (3); `mem_told`, `load_told`, `budget_told`, `_writes` (dropped by `_forget_run`: core's `finish` calls it for the item, `_recover_in_place` for every item `recover` did not adopt) |
| hung | `_hung_at`, `_open_waits` |
| crash | `_crashed`, `_optional_failed`, `_prev_end` |
| toasts | `toasts` |
| signals | `stop_requested`, `report_stats`, `_by` (the signal being applied; read by api, messages, reorder, watch) |
| reorder | `_reorder_stuck` |
| merge | `regen_jobs`, `landings` (read by api, core, emergency, reap) |
| queue | `enqueued`, `invalid_seen` (only what is still queued or a stray folder still there), `queued_hashes`, `queued_texts`, `starts`, `_waits_due`; `_forget` (a cancel or reorder) and `_requeue` (a launch undone by a rewrite, `_launch_raced`) are its methods |
| core | `holds` (`_hold`, below); `_inbox_at`, `_inbox_key`; the collaborators `log`, `cfg`, `runner`, `tools`, `picker`, `on_pick`, `opener`, `notifier`, `echo` (set once, never reassigned) |

## Written by more than one

| Field | Writers | Read by | Can they disagree? |
|---|---|---|---|
| `runs` | core (launch, recover, finish), setup, api (a retry's run), merge | 10 mixins | No: each writer adds or removes its own item |
| `stages` | core, setup | memory, reap, restart, signals, templates | No |
| `no_stage` | core, setup, queue (`_forget`) | — | No |
| `snapshot` | core (startup, a request applied), guard | push | No: each retake follows a `_guard_check` |
| `_lock`, `_died` | core (acquire/release), crash | — | No: lifecycle, never in a tick |

**`holds`** is a dedupe map, item → the reason last logged, so a repeated `hold` is not
logged each tick. Its one owner is `Daemon._hold(item, why)`, which says whether to log;
`schedule` (set-asides and holds) and `_merge_hold` call it. A hold lifts on the item's
`start`, `stage`, `merge`, `land`, `finish` or `cancel` event (`HOLD_LIFTS`, in `_on_event`),
and on a reorder (`_forget`), so the `next (held)` toast (`daemon_toasts.py`) shows only a live
hold and the same reason after a lift is logged again. `__init__` and `_recover_in_place`
rebuild it from the log the same way (`_live_holds`): a hold no later lift passed.

## Core

The tick's own state is `runs`, `stages`, `landings`, `snapshot` and `stop_requested`:
every concern reads `runs`; recovery (`recover`, `_recover_in_place`) rebuilds `runs`,
`stages`, `no_stage`, `blocked`, `enqueued` and `holds` from disk and the log and leaves the rest standing.
