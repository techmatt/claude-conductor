# The night shift

When Matt isn't watching (overnight above all), conductor notices stalls and drift, has a
watch look at them, and kills an item a watch found stuck that stays silent. It never starts
work of its own and never takes a decision that is Matt's. Code: `daemon_watch.py` (the
daemon's side), `nightshift.py` (the facts the inbox shares), `templates/watch.md`.

## The check (no tokens)

Every `watch_check_minutes` (default 5, 10 before 165; 0 turns the check off, and the watch with it) the
daemon flags:

| flag | when | key (one event per key) |
|---|---|---|
| `quiet` | an executing item has posted no progress line for `watch_quiet_minutes` (15; 20 before 165, when helium-hustle 202 idled 20 minutes unseen and the watch came 33 minutes after its last line), since its last line or its start; not while it waits on a blocking question, nor while a process of its own is still writing (`memory.md`, *Writes*: found live, it fired twice on aicomplete 009 as its experiment log advanced; sampling off, it fires as before), nor while its outline's next row or latest `eta` is still ahead, plus 5 minutes (`QUIET_GRACE`; 048 was flagged at 3:43am with a row due 3:50am). A far-off `eta` holds it that long; the routine watch still looks in | item + its last progress event |
| `eta` | it is past its newest ETA: a progress `eta` or its outline's last row, whichever is newer; a clock time (`5:40pm`, `17:40`; on the day it was posted, the next day if that is over an hour before the posting) or a duration from the posting (`25m`, `1h30m`) | item + the progress event that posted it |
| `question` | a question open 10 minutes (`QUESTION_FLAG_MINUTES`; the check interval when that is longer) | question id |
| `blocked` | a blocking question unanswered for `watch_blocked_minutes` (15): its item does nothing meanwhile | `blocked:` + question id |
| `memory` | the memory level is not `ok` | the `memory` event that set it |
| `run_failed` | a run target (not a tool) failed since the last check | that event |

Each flag is a `watch_flag` event (flag, key, text; item where there is one). The keys are
remembered from the log, so a restart flags nothing twice. Watch items are never flagged,
nor a paused repo's items or questions.

A flag only informs; a watch's tell reaches an executor after its next tool call, so it can't
reach one stuck inside a call. An executor stuck in a `wait`/`wait_for` for 30 min is the
daemon's to end, every minute: interrupted, then killed red (`hung_wait`, `executors.md`,
*A hung wait*; fractals 124 and 125). An item a watch called stuck is the stuck
escalation's (below).

## The watch item

A short readonly run of `template: watch`. Conductor writes it into a repo's queue under a
series of its own (`queue/<repo>/W<n>_watch.md`, n one past the repo's last watch), so it never
takes or moves a queue number; older `NNN_watch` items keep their names, and a `W<n>_` name on
anything but a watch is invalid. It is `readonly`, `max_hours` = `watch_max_hours` (0.5),
`after_red: continue`, `stage: false`; its body is why it was launched. Conductor logs a
`watch` event (item, reason, flags, file, by). It is launched:

- when a check raises a new `quiet`, `eta` or `blocked` flag (the stall's repo); the other
  flags are logged only, and the next watch sees them;
- only if `watch_every_minutes` is set (0, the default since 185: watches run on flags
  only), routinely while any item executes: that long after the later of the last watch and
  the earliest start among those running (a paused item doesn't count);
- by the `watch: now` signal (**watch now**; `signals.md`).

Never two at once (one queued or running refuses another), nor during a reorder of its repo.
Never while a planner session is active: a planner signal (`by: planner`) or any request
within `watch_planner_minutes` (30) skips it, and the stall's `watch_flag` says `watch:
skipped: …`; the checks still run and log, and a skipped stall is tried again at each check
until a watch takes it or it ends. Not under memory pressure either. `watch: now` skips
those two rules. A watch never asks (its text says so); one blocked on a question anyway is
still stopped at its `max_hours`, unlike other items.

A watch starts at once beside anything, whatever runs: past an exclusive template, a red
hold or a `needs_planner` hold, in any repo, in its own worktree (a fresh checkout of main:
no running item's work in progress) with no setup. At launch conductor
inlines (`{{usage}}`) each executing item's prompt (quoted, first 6000 characters), outline,
last 12 progress lines and recent events, the open questions and the last six hours of
flags. It judges each item: a real stall or busy, still aimed at its prompt's goal or
drifting. Its report (short: **Items**, **Recommend**, **Actions**) never waits for review:
`View.reviewed` counts it reviewed, and the inbox's *Night shift* lists it.

**What it may do on its own**: its report's `## Actions` lines, carried out when it finishes
(not when red), at most six, attributed `by: watch` (`none` and the closing `Report written
to …` line, which sits under `## Actions` as the last heading, are not actions):
- `tell: <repo>/<NNN_name> <line>`: a `tell` (`progress.md`, *Messages*; it never answers a
  question: `questions.md`). **Scope** (159): time, commits, stalls and process only, never
  design, sizing or content (helium-hustle 177, #5275: a watch read Matt's design answer and
  told the item to "shrink the binding costs until a typical seed finishes", an unchecked
  design call that shipped a capstone cheaper than a minor project). A possible conflict
  between an answer and a result goes to the planner as a `notify:` and the report's
  **Recommend**, never to the item. Conductor can't judge a tell's subject; the template
  forbids it. A tell on time quotes the item's own spare-time or time line, never pushes it
  to stop early or hold time for its tail (184: helium-hustle 378's watch said "hold time for
  the fresh confirm" and ~1 h of 4 went idle). **Round cap** (122): the watch's view lists every tell each item
  got; the template forbids repeating one, however worded, and after two on one issue asks
  for `notify:` instead. Conductor can't judge "the same issue", so its backstop counts: an
  item that already had `WATCH_TELLS` (2) watch tells gets none more, and the line becomes a
  `notify` (`held_tell: true`, naming the earlier tells' ids) for Matt;
- `stuck: <repo>/<NNN_name> <line>`: a tell for an item the watch judged really stuck,
  marked `stuck: true` on its `tell` event; it arms the stuck escalation (below). The round
  cap never holds it (it is the step before a kill, not another nudge), though it counts
  toward the cap for later tells. The template asks for it only on a real stall, `tell:` when
  unsure;
- `answer: <question id> <answer> (source: <where>)`: answers an open question **only** with
  an answer Matt or the planner already gave (a message, a ruling in the item's prompt or
  an amendment), naming it; the answer file says so, and `watch_answer` (question, text,
  source, watch) logs it. Refused without `(source: …)`, or for a question not open or
  already answered. Conductor can't check the source: the template forbids anything new;
- `notify: <line>`: a line for Matt in the panel (`notify` event), no toast; `notify!: <line>`
  is the urgent form (`urgent: true`), the only watch notify that toasts: red or stuck, a
  decision blocking work, a check past its cap (179, `toasts.md`). A held tell is urgent too.

Anything else there (cancel, kill, amend; `draw:` since 185) is never carried out: a
`warning` says so. It recommends those, and any answer nobody has given yet, in its report.

## Stuck: killed red (185)

An item a watch sent a `stuck:` tell to, that posts no progress line in the
`watch_stuck_minutes` (15; 0: never) after it, is killed: its process tree ends, a
`stuck_kill` event (item, tell, minutes, note) and a `kill` are logged, and it finishes red
with `killed: stuck: …` among its reasons, its branch and worktree kept. Its finish queues
the emergency response as for any item-level red (`emergency.md`: land, retry or hold).
The daemon looks every 30 seconds (`STUCK_EVERY`). The clock runs from the first `stuck:`
tell since the item's last progress line (a later one doesn't restart it; a progress line
disarms it), and from a pause's `resume` or an API resume when later. Never on a flag alone,
and not while: a process of the item's own is still writing (`memory.md`, *Writes*), it
waits on a blocking question, it is paused, or it waits on the API. A watch is never killed
this way. A `stuck:` reaches an executor only after its next tool call, so an item stuck
inside one call never hears it: that is the case this is for.

## Pause

`pause: <repo>` (**pause R**; the app's **Pause**) is for when Matt needs the box (playing
the game, say). The daemon logs `pause` (repo, items, by), stamps each item executing or
setting up there (watches aside) `paused_at` in its run record, and sends each conductor's
pause text as a tell (`pause: true`; an item waiting on a question gets it when its `ask` hands back, `questions.md`):
commit, stop every browser, test worker and server it started, then call `wait`
(`mcp__conductor__wait`, which returns when a message waits for it or after up to 20
minutes) again and again, never asking a question. Nothing in the repo launches or stages
until `resume:` (the head's decision is a `wait`, `paused …`, never a toasted `hold`; no
early start either), and no watch starts for it. A paused item is never killed at
its deadline, never flagged and never counted toward the routine look.

`resume: <repo>` (**resume R**) logs `resume` (items, paused_seconds), moves each paused
item's deadline later by its pause (`paused_seconds` in its run record), and sends the
resume text (`resume: true`): the new stop time, and to move its own end times (a bug
hunt's) by as much. A pause outlives sessions and restarts (`View.paused`: the last
`pause` with no `resume` after it): the inbox's *Now* line says `**PAUSED** since …` and
the app's header shows it, until resumed. Pausing a paused repo, or resuming one that
isn't, is refused.

## Where it shows

The inbox and the session digest have a **Night shift** section: since the read mark the
flags, the watch's tells and answers, stuck kills, and one count line for routine watches
(launches and `done` reports; any other report is listed): `inbox.md`.

The backlog, its draws and nightly budget, and autopilot are gone (185: nobody used them).
An old `backlog/` folder is left alone and unread; old `backlog_draw`, `backlog_sleep` and
`autopilot` events stay in the log (`stats` still counts a drawn item as conductor's own);
`backlog_night_hours` in `[defaults]` is ignored.

## Settings

`[defaults]` in `conductor.toml`: `watch_check_minutes` 5, `watch_quiet_minutes` 15,
`watch_every_minutes` 0, `watch_planner_minutes` 30, `watch_blocked_minutes` 15, `watch_max_hours` 0.5,
`watch_stuck_minutes` 15, `night_start_hour` 18, `night_end_hour` 8 (the night window the
API retry's last wait and the design grace read).
