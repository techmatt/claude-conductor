# Emergency response

Before an item-level red holds its repo's queue, conductor tries to resolve it (169: helium-hustle
271 finished at 1:41am, its status line read `done; committed b3fe2e0 on …`, and 272 sat held
until the planner landed 271 at 6:18am). Code: `daemon_emergency.py`; the template:
`src/conductor/templates/emergency.md`.

## When

A `red` with `after_red: stop` (the default) gets one emergency response, queued in `_conclude`
just before its `red` event: an unreadable report, a red status, a tamper, a kill at the time
limit, a rebase conflict, a paths violation, uncommitted work. Not:

- machine-level reds: an API outage (`api_only`), a launch failure, a run cut off by a restart
  (`interrupted`), anything naming memory, or with memory at `critical`;
- a watch's or an emergency response's own red, or an `after_red: continue` item;
- a merge that waits on a dirty main checkout (`checkout_dirty`): that is a wait, retried each
  tick, not a red hold, and the main checkout is no emergency response's to touch. `run_failed`
  (a run target) holds no queue either.

`[defaults] emergency_response = false` in conductor.toml turns it off; `emergency_minutes`
(45) is its time cap.

## The item

`queue/<repo>/E<n>_emergency.md`: `template: emergency`, `readonly: true`, `max_hours` from
`emergency_minutes`, `after_red: continue`, `stage: false`. `E<n>` is its own series, like a
watch's `W<n>` (`items.EMERGENCY_RE`); an `E<n>_` name without the template is invalid. It is a
**looker** (`items.LOOKERS`, with `watch`): it starts at once beside anything, past a pause, a
hold, a barrier or `quiet`, never stages and skips setup. It gets the watch preamble, its role
named, and no API retries or restart resume.

Its body is what conductor saw: the **mode**, the red's reasons (and the rest of its status
line), the paths of the item's prompt (`done/<repo>/<name>.md`), report, `.steps.md` and run
log, and its kept branch and worktree. Its own worktree is a checkout of main it may not change
(the readonly check); the red item's kept worktree is where it may fix and commit. Its hook is
not readonly, so `git commit` there is allowed.

- **Cautious** (nothing queued behind the red): diagnose and record; land only an obvious
  bookkeeping failure.
- **Active** (items queued behind it): resolve so the queue moves, releasing the hold when the
  red is real but the items behind don't depend on it.

May: read, run the build and tests, fix a small breakage on the branch and re-run that piece,
give a verdict. May not: re-run the item, change rulings or design, touch conductor's code or
the control folder (the tamper guard still applies).

## While it runs

The red's queue **waits** (`state._hold`: `emergency response E1 is on red …; the queue moves on
its verdict`): no `hold` event and no toast. `state.View.emergency` maps a repo to its pending
response: queued and not finished or cancelled, or `landing` while its landing record lasts.
Neither the red's finish nor the response's own finish toasts.

## The verdict

A header line in its report: `resolve: land | release | hold — <why>` (`report_header`'s
`resolve`). Conductor acts on it when the response concludes, and logs an `emergency` event:

| verdict | conductor | `emergency` state | toast |
|---|---|---|---|
| `land` | `land:` the red's kept branch (its own merge rules); the hold clears when it lands | `landing`, then `landed` | `emergency response landed <item>` |
| `release` | a `clear` of the repo `by: conductor`; the item stays red and unreviewed | `released` | `emergency response released the queue past <item> (still red)` |
| `hold`, no verdict, a red or killed response, a refused `land` or `release`, a failed landing | nothing: the red hold stands | `held`, with `diagnosis` | `held: <item>` |

`release` is refused (held) with nothing queued behind the red, or when a queued item
`depends_on` it. A held red's `hold` reason carries `; emergency response: <diagnosis>`, and that
`hold` event raises no toast of its own. If the red was cleared or landed meanwhile, the verdict
is `moot`. One attempt per red: the run record keeps `emergency`, so a restart never queues a
second.

The response's report is an ordinary finished report: the inbox's *Finished* and the digest's
*Unreviewed reports* list it.
