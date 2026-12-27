# Checkpoints, the session digest, the review bundle and the inbox

## Checkpoints

A checkpoint is a session boundary, so each planner session starts with a clean view.
`checkpoint: <label>` (the planner's `session:` below writes one; the app's **New
checkpoint…**; `conductor checkpoint [label]`, `by: cli`) logs a
`checkpoint` event (label, by). **Its number is its event id**: nobody keeps a counter.
Only the latest checkpoint matters to the views.

- **Hidden:** a finished item whose `finish` event and first `reviewed` event both come
  before the latest checkpoint, unless its red still holds its queue (`clear:` not yet
  sent). Such an item is *settled*.
- **Carried forward, whatever their age:** unreviewed reports, an item reviewed only
  after the checkpoint (until the next one), red holds, open questions, and anything
  queued, staged, running or proposed. None of these is a finished-and-reviewed item,
  so none is ever hidden.
- **Warning:** at the checkpoint, every report still unreviewed gets a `warning` naming
  it (item, `checkpoint`, `finish`, `note`), so the new session raises it first.

Nothing is deleted or moved: reports, `done/` and `events.db` stay as they are, and
`conductor events`, a postmortem, the app's trail and `conductor open` reach any item.
What changes is only the default views:
- `inbox.md` names the current checkpoint (number, label, time, by) under its header
  and how many settled items it hides; an unreviewed report older than the checkpoint
  is tagged *carried from before checkpoint #N*.
- The app's Repos tab lists only current finished items, with the settled ones in a
  collapsed *earlier checkpoints* group per repo. The Events tab starts at the latest
  checkpoint (*since checkpoint #N*, on by default; off shows the whole log).
- `conductor events --since checkpoint` (or `checkpoint N`) starts at a checkpoint;
  `conductor status` names the latest one.

## Session start digest

`session: <label>` (planner, `session: start` with `by: planner`; `conductor session
[label]`, `by: cli`, label default `start`) opens a planner session in one signal, so
the planner reads one file instead of round-tripping a checkpoint, a re-stage and a
`read:`. In order (`session.py`):

1. a checkpoint with that label, as above, its event carrying `session: session.md`
   and `number`: the project's session number, one more than its earlier `session:`
   checkpoints in `events.db` (a bare `checkpoint:` doesn't count), so it continues
   from history (the unreviewed-report warnings included);
2. `session.md` in the control folder (runtime, git-ignored), overwritten: its title is
   `# <display name> session N` (`AIcomplete session 12`; the display name is
   `conductor.toml`'s `display_name`, else `project` capitalised: `control-folder.md`),
   which the planner's first line copies so claude.ai titles the chat by it; its header
   names the signal file it answers and the checkpoint (number, label, time), so a
   planner that staged it too early sees it is the previous one and stages again, then
   `Repos:`, each repo's path, copied only when *Start*'s guessed `C:\Code\<project>`
   was refused or a repo is ungranted, then any no-remote line (`control-folder.md`). Under
   the title, `conductor.toml`'s `[links]` (`## Links`, `- name: URL`) when it has any
   (`control-folder.md`). The body is the inbox exactly as it stood after the checkpoint (questions, unreviewed
   reports with conductor's own among them, picks, every unsettled event since the
   previous read mark, *Now*), then:
   - **From state.md**: the control folder's `state.md` lines a start raises, copied as
     written, so the planner need not stage it: *Waiting on Matt* and *Open questions*
     whole, and *Pending fixes, due*: each top-level bullet (with
     its indented lines) saying `due`, any case. Sections match
     by `## ` heading, ignoring a `(…)` after it; a missing one says so, as does a
     missing `state.md`;
   - **Planner habits**: one line, `*Planner habits*: N in `habits.md`, returned with
     planner.md` (else `state.md`'s section); left out when there are none. The
     habits themselves (`session.planner_habits`: under their own heading with a note
     naming the file) come in `start_session`'s return after planner.md;
   - **Maintenance facts**: first, under "From `state.md`:", its *Maintenance* bullets saying `due`,
     less the clauses that only record a template's last run (`session.maintenance_due`); then `**due** trim state` when the control `state.md` is
     past `state_budget_kb` (15 KB; `[defaults]`), with its growth and `fold:` lines (`receipts.md`);
     `**due** split state` instead while `state.md` still holds *Planner habits*, *Paged*
     or *Standing rulings* with content (`session.unsplit`), one line naming each and
     where it goes (`habits.md`, `paged.md`, the code repo's `docs/rulings.md`); then
     `**due** trim habits` when the planner habits hold more than 15 top-level bullets
     (`session.HABITS_CAP`), naming the file and count, for the next retro to prune;
     `**due** trim paged` / `**due** trim habits` when `paged.md` / `habits.md` is past
     `paged_budget_kb` (15 KB) / `habits_budget_kb` (6 KB), with its growth; then per repo, with no judgement: for each template (bug hunt,
     general cleanup, cleanup, test cleanup, claude.md cleanup, disk space cleanup; an item run under an old name, `general_audit`, `test_perf` or `disk_audit`, counts as the new one) the
     last finished item that ran it, when and its status, or *never*, the number of
     non-template items finished since (or in all), and any in flight; the repo's
     `CLAUDE.md` size (KB and lines, from the main checkout); while `state.md` still has a
     rulings section, `docs/rulings.md`: exists | missing; a `**due** doc trim` line per
     tracked doc (`.md` at the root or under `docs/`, any `README.md` or `CLAUDE.md`; not
     results reports, nor a generated one: "generated by/from" or "do not edit" in its first
     1 KB, `session.is_generated`, or matching the repo's `doc_budget_exempt`) over `doc_budget_kb` (15 KB; `[defaults]`) with its growth since the last
     digest (sizes kept in `.conductor/doc_sizes.json`), nothing for one under; its unused audit notes;
     and each `slow:` component (the words before ` ~` or the first comma) named in two
     or more of its last five finished reports, with their numbers, and the same for
     `friction:`, and each `warnings:` kind (`warnings.md`). Then the **workflow retro** line: the last self-audit, the one queued or
     running, the non-template items finished since, and the next due (`retros.md`: when,
     and what it reads with `auto_retros` off). Last comes `parked edits waiting: N` (`parked.md`);
3. a `read` event through the last event the digest shows (detail `session`: the
   checkpoint's id), so the next inbox and the next digest start after it.

## Review bundle

`review: all`, `review: next` or `review: <ref>` (`signals.md`) writes `review.md` (runtime,
git-ignored, rewritten whole; `review.py`), which the MCP `signal` returns after its receipt. It
marks nothing reviewed. Layout:

1. `# Review — <project>`, then ``Written for `signals/<file>` at <clock>: `review: all`.``
   (or `next`, the ref): an older signal is the previous bundle. Then `status`'s lines per
   repo, and `## Questions` when any is open.
2. `## Warnings` when any of those reports raised one, as in the inbox (`warnings.md`); then
   `## Unreviewed reports` (`## Report` for one item, `## Next report due`): the inbox's one-line
   summaries (`inbox.unreviewed_lines`), or `- none`.
3. Per report, oldest first: `## <repo>/<NNN_name> — **<status>**, finished <clock>
   (#<id>)` (plus ` · reviewed #N` if it already is), ``- report: `reports/…md` ``, its
   `- cost:` (`reports.md`), a red's `- red: <reasons>`, then `- amendments:`, `- audit notes:` and `- setup
   log:` paths when those files exist, then the report: for
   `review: <ref>` or a red whole; else (`all`; `next`, the oldest due) whole up to 5 KB
   (`SHORT`; the only one due, 8: `ALONE`), in `all` while under 16 KB of them are (`ALL_WHOLE`), past that its brief
   (`planner_read.brief`, as `read` `report` first gives it, naming the rest). Its `# `
   title goes bold and its headings one level down. A missing report is one line (`- the report file is missing: …`).
4. `all` only: `## Conductor reports`: the marker line from conductor's `planner-notes.md`
   (or `: none.`), then each of conductor's reports past it (*Conductor reports*, under
   *Inbox*), as `### <name>`, its absolute path and it, whole or brief as above (read by
   `read(what="conductor-report", name=…)`). No notes file or marker line: one line saying so.

## Inbox

`inbox.md` is regenerated whenever the log or the read mark changes (and every 30s
for the *Now* section), as a whole-file replace through `<file>.<pid>.tmp`, so a reader
sees one render or the next, never a splice; each heading and event line appears once.
Its header names the current checkpoint (see *Checkpoints*).
First **Questions**: every open ask, regardless of the read
mark, a `design` one marked held for Matt; one whose item finished last, marked "item finished: …", until
`reviewed:` of its item closes it on its default (`questions.md`, *Settled by review*). **Staging questions: open rulings**, standing the same way,
each with its default: a staged item's until an amendment answers them, then one that launched on
its defaults until an amendment after launch answers them or its report is reviewed (one
line, unquoted, once it finished; and while it runs once a read mark since the
checkpoint reached its `start`, `inbox.read_since`; a new session's digest quotes them again), each marked when main moved under it (`questions.md`;
also in `review.md`, in its report's section). **Held items**: those ready to approve (`held-items.md`). **Warnings**: each unreviewed report's
`warnings:` line by kind, then per-kind repeats in its repo's last five reports
(`warnings.md`). Then **Unreviewed reports**: every finished item without a `reviewed` event,
oldest first, with its status (a red one's reasons after it), finish time, finish event id, report path and `carry:`
line (and ` · slow: …` unless its report said `slow: none` or nothing, and
` · pick: <ref>` when its report named a picker, then ` · **picks saved <time>**` once its
choices are saved (`picks.saved_at`; `session.md` and `review.md` too, so a planner reads
the choices instead of asking); ` · resume of <orig>` for a resume
item, `resume.md`); after the report path, ` · **commit rests on open design default:
`<id>`**` for a `done`/`partial` item whose `design: true` question is still unanswered,
and ` · **N audit note(s) need a decision**`, the bullets
under its notes' *Needs a decision* heading (`audits.decisions`), ruled on at
review: counted `(in its report)` when a bullet of its deciding sections or an open question carries it
(`audits.uncarried`), else its first sentence plus its default (`decision_gist`); it shows on every inbox, read mark or not, until a `reviewed:`
signal names the item. After them, **conductor's own reports** past the planner's
marker (*Conductor reports* below), one line each: ``- conductor's <name> **<status>** —
`<absolute path>` `` (the value of its `status:` line, or *no status line*), until the
planner moves the marker; no notes file or marker line lists none.

**Conductor reports** (`session.reports_past_marker`): the `reports/<name>_report.md`
files in conductor's own checkout (found from the installed package, `src/conductor/` →
the repo root) past the `Last report reviewed by the planner: <name>` line (a leading
`- ` or `**` is fine) in its git-ignored `planner-notes.md` (the planner's file). A marker
that `prompts/ledger.md` names in a `<time> done <name> → …` line, a prompt or a cleanup
pass, orders by those lines: every report whose `done` comes after it. Any other
numbered marker orders by natural order (12 < 12a < 13); an unnumbered one the ledger
lacks has nothing past it.

**Reviewed reports that change.** A reviewed report, or the `.audit.md` beside it,
edited afterwards (a session resumed by hand through **Terminal** can write to it) is
unreviewed again: `report_changed` (`reports.md`, *Reviewing*) puts it back in
*Unreviewed reports*, `session.md` and `review.md` with
` · **report changed since review <time> (after it was opened by <by>, #<id>)**`
(the files changed since the review; the opened part when a `session_opened` came
after the item finished), until a new `reviewed:`. A file that can't be read (held,
mid-save) is looked at again next scan, never taken as a change. Then **Picks**, also
standing (see `picks-after.md`, *Pending*): each pending picker (a saved one only until its
item's report is reviewed, which processed the save), then any picker saved since the
checkpoint (any time without one) that no pending item names, as the saved line
without the item, then each picker retired in the last day (`` `art_r1` retired 4:52pm:
round `art_r2` saved; 2 files moved to `<shared>/_to_delete/…` ``).

Then **Night shift** (`night-shift.md`): since the mark the flags, the watch's tells and
answers, stuck kills, and its reports (which never wait in *Unreviewed reports*); their events leave *Other*. Routine
watches (a launch and a `done` report) are one count line; any other watch report is listed.

Then every event after the read mark that is not *settled* (`inbox.settled_why`), so
the digest shows what is live. Settled: every `push`; conductor's routine (`inbox.routine`: `reaped`, `delivered`, `queue_empty`, `load_high`, `resolve`, `regenerate`,
`pick_open`, `run_open`, `run_start`, `run_ready`, `run_stop`, old logs' `backlog_sleep`, a `memory` short of critical, conductor's own tells, `daemon_restart`,
`daemon_start`, a `daemon_stop` by signal; a death or a failed run target is a red); a checkpoint's still-unreviewed `warning` (*Unreviewed
reports* lists the item); an event of an item whose report is reviewed (a red
kind aside); anything before the newest request among them that rewrote `state.md` (a
`closeout:` one whatever its targets), reds included, since the planner wrote down what
it made of them, bar an unreviewed `finish` and a hold still in effect; and a rejected
signal (`invalid` of a `signals/` file) once acknowledged (`ack: invalid`) or before the
latest checkpoint (a session start's included), whatever else applies to it. The header
counts each reason. A control commit is folded into the request it
committed: one line, `… · committed <sha> (#<id>)`. A request whose message starts `closeout:`
also logs a `read` event through the newest event (detail `closeout`: the request
folder's name), so the next inbox and digest start after the ended session. The rest are
grouped **Red** (tamper first,
then the rest in event order: `red`, `conflict`, `paths_violation`, `kill`, `request_failed`, `invalid`, `run_failed`,
`pick_failed`, `amend_refused`, `memory_critical`, `daemon_died`, `checkout_dirty`),
showing only what is red now (`reds.py`): a `memory_critical` goes once a later
`memory` event is back under critical, a `request_failed` once a later `request` on one of its
files applied (its `targets`; an older event without them, its `requests/<name>.failed`'s), a
`daemon_died` a day after it (`DEATH_SHOWS`: the daemon that logged it was up again).
Each is counted `reds since cleared` and named on one header line, `Cleared reds: #<id> …,
cleared <time> by #<id> (…)`. **Holds**, **Finished** (status, blocks, carry, pick, report path; for one *Unreviewed
reports* lists, no carry, slow or pick, which that line already prints), **Questions resolved**
(answers, defaults taken, late answers, closes: one line per question, its time, event,
id, item, outcome and the answer's first 80 characters, a late answer as a tail, the full text
by `read(what="question", name=…)`; a reviewed item's are hidden as settled like its other
events), **Requests and commits** (merges
included), **Other** (a message sent as a question's answer, `(as the answer to …)`, cut to
its first 80 characters; none in a digest of only pushes and its own start, `events.own_start`); then **Now**: a load line after the memory line while the sample is fresh (`memory.md`, *Load*), the model line (the machine's model for new sessions, `executors.md`, *Model*; a running item on another says `(on <Model>)`), fresh `.conductor/now/*.line`s, an ETA warning on a running item's line (`progress.md`, *ETA drift*); first the memory line (`memory.line`: commit of
limit, percent, free GiB, the biggest item from the daemon's latest sample, and the
level, bold with *launches and stages paused* when not ok), then per repo, what is running (or merging), staged
(`staging`/`staged`), queued, waiting or held, and *audit pending* if notes are unused
(their items named up to three, else the count and the oldest),
ending ` · next item NNN` (`nightshift.queue_name`: one past every number queued,
running, done or proposed there),
plus proposed items. A hold stays in
the Holds section until the item starts, merges, finishes or is cancelled, or a
reorder renames it (its old id is gone; the renamed item gets its own hold). `enqueue`, `start`,
`stage` and `worktree` events are left out of the inbox (they are in
`conductor events`). `conductor status` prints the daemon (running, **not answering**
with a stale heartbeat, **died**, or not running) and the same memory and load lines, then per repo: running (pid, branch,
`readonly` or `resume of <orig>`, port, kill time), merging (with the reason it waits), staging/staged, queued, and the
*audit pending* line when the repo has unused audit notes; then `unreviewed reports: N (ids)`.
`conductor inbox` prints the same thing without moving the mark.

## Toasts

What toasts, what is panel only, and how they merge: `toasts.md`.
