# Reports

How an executor's report is read: the header it starts with and the outcome that follows.

## Report header

The report starts with:

```
status: done | partial | red
blocks: <what this blocks, or none>
carry: <what state.md should change, or none>
slow: none | <component> ~<time>, <why>, <what would fix it>[; <another>]
friction: none | <what cost the item time or tokens> ~<N> min[; <another>]
warnings: none | <kind>: <what tripped>[; <kind>: <another>]
partial: <each unmet bar and why>[; <another>]      # optional: only when partial; `matt: ` leads a bar only his call is left on
bars: <N> of <M> unmet — <the worst or first, its number vs its bar>   # optional: only a done with a soft bar unmet
pick: <manifest path relative to the repo root>     # optional: only after writing a picker manifest
numbers_only: <repo doc>                            # optional: *Numbers only* below
findings: <N> found, <M> fixed                     # bug hunts and cleanups (`stats.md`, *Yield*)
```

(Bare lines or inside a `---` block; `**status**:` is tolerated.) The header is a block,
read in any order: the leading run of one-word `key: value` lines
(`report_header.header_block`), ending at the first line that is not one (a blank line, a `---`,
a heading, prose). The first of each key counts; other keys (`model:`, `conductor:`) are
passed over; `pick:` only with a one-word value; so a body that opens with "Status: …" or
"Pick: went with …" after the blank line stays body. Conductor's stamps go just after the
block (`report_header.header_end`). A `status:` value that starts with done, partial or red (any
case, then `;` `,` `:` `.` a dash, a space or the end) is that word, the rest kept as the
finish's `status_note`. No `status:`, or one that still can't be read, is a red (and gets an emergency
response, `emergency.md`); a valid
status with `blocks` or `carry` missing is judged on its status and adds a `header:` part
to the finish's `warnings` (*Warnings* in the inbox and its brief form). Backticks around a pick are dropped, `\`
becomes `/`, and `pick: none` is no pick. The `finish` event carries it as
`pick: <repo>/<path>`, the ref the `pick:` signal takes. Several `pick:` lines (up to
`executor.MAX_PICKS`, 12) are one picker each: `pick` stays the first and `picks` lists
them all (`picks.refs` reads either), so each is pending, listed and opened on its own.

`slow:` is where the executor's time went, the one thing an audit can't reconstruct
later: a component listed only if it took over ~15 minutes or about twice what was
expected, with a coarse time, the cause and a fix when one is visible (a test-lane
split, a fact missing from README or CLAUDE.md, a slow build step, a tool that kept
failing, too much searching). `none` is the normal answer. The preamble asks for it from
every item, template items included. A report without it still parses (`slow` is null:
no red, no warning). The `finish` event carries it as written; the inbox's *Unreviewed
reports* line, `conductor events`, the app's Activity line and the Repos tab's note
(whole in its tooltip) show it unless it is `none` or absent. The planner reads these
lines as a maintenance trigger (`planner.md`, *Maintenance*).

`friction:` is a free signal on every report: one or two things in the prompt, the
repo's docs, its tools or conductor that cost the item time or tokens (`none` is fine).
It is carried, shown and counted like `slow:`, and it feeds the digest's workflow-retro
line (`inbox.md`, *Maintenance facts*). Each part carries what it cost (`~20 min`,
`~1.5 h`), and the line stays `none` when the loss is under 15 minutes or under 10% of the
item's time. Conductor
applies the same bar at the finish (`report_header.judge_friction`, the item's time from its
start, plus its stage's run when it was staged): it records `friction_min` (the parts' minutes summed) and `friction_over` when the
sum passes the bar; when every part carries minutes and the sum is under it, `friction`
reads `none` and the line is kept as `friction_was`. A line with no minutes (older reports)
reads as written. `stats` shows the share over the bar (`stats.md`).

`warnings:` is what the repo's warning checks tripped and any other warning the
executor noticed, each part led by a kind: `design: capstone has a cheap source; perf:
40s turns`. It never changes the status. It leads the inbox, `session.md` and
`review.md` under *Warnings*, counted per kind, one unchanged since the last reviewed report folded into a *standing* line, one unchanged from main into the repeat line (no toast): `warnings.md`. Parked edits an item carries are answered just
after the header as `parked P<n>: done | skipped (why)` (`parked.md`).

`partial:` says why each unmet bar of a `partial` is unmet, `;`-separated. A part led
by `matt:` is a bar whose work is done and that waits only on a play, design or price call
of Matt's (asked or defaulted), and names it: its question (`questions/<id>`) or a choice the
report lists as a top-level bullet under a `## For Matt` heading (conductor checks, and a
bare label counts as plain). Anything else (missed on the work, skipped, out of time) is
plain. Every part `matt:` and no stall queues no workflow retro (`retros.md`). The `finish`
event carries it, with `matt_on` (what each part names, or null), and the inbox's finish line adds ` · partial: …`. A `partial:` for time ("out of time", "ran out", "timebox", …: `daemon_merge.OUT_OF_TIME`) whose executor exited 30 min or more before its cap (`early_partial`) adds ` · **it stopped for time with N min left before its cap**: would the unmet part have fit in that?`. Only the full preamble
asks for it, and a report without it is treated as
all plain: its `partial` queues a retro.

`bars:` is a `done`'s soft bars not all met: `bars: 2 of 6 unmet — d0 88.5 vs ≥90` (the worst or
first, its number against its bar). No bars stated, or all met: no line. A soft-bar miss never
makes an item anything but `done`; the line only tracks it. The `finish` event carries it as
`bars`, and a `done`'s inbox finish line (so `session.md`) adds ` · bars: …`, as for `partial:`.
Only the full preamble asks for it (the light and watch ones are at their caps).

## Cost line

What the item cost, where the planner reads its report: conductor's own line, from the event
log, never in the report file (`spend.cost_line`):

`cost: 6 min, $1.07 (out 15%, cache read 20%, cache write 65%; subagents 0%)`

After the header in `read` `report` (not in `section="full"` or a named section), under the
title in `read` `item` of a finished item, and in each item's section of `review.md`. Minutes are the
executor's running time, its stage's included; waits (staged, an API or usage limit, a red before its
`retry:`) are not, nor the merge (the finish's `exited`; an older finish has none, so its merge
counts). Dollars and shares are the finish's `cost_usd` and `spend` (`stats.md`, *Tokens*); a run that
resumed its stage's session already holds the stage's, and a discarded stage's are added. Input shows from 1%, `unpriced` when
a model has no prices, and the shares not at all on a finish without `spend`. No cost recorded: no line.

## Numbers only

A change the repo's own docs define as numbers only (values in existing rows, nothing new) gets no diff review, and its
whole report may be `status: done`, `numbers_only: <the doc that says so>`, any other header line
that isn't `none`, a few lines of what changed from what to what, and a line per amendment. Both preambles say so
(`numbers_only`, `numbers_only_light`), to writable items without a template. With that line on a `done`
(`report_header.numbers_only`), missing `blocks` and `carry` read as `none` and prompt parts need no lines;
an amendment still does. A `partial` or `red` gets no such pass.

## Parts

A report accounts for every numbered part of its prompt and every amendment, one line each: `<n>: done | partly | not done — <why>`,
`A<id>: …` for an amendment. Both preambles ask for it. Read too: `Part 2:`, `amendment #<id>`, `A#<id>`, a title in
brackets before the colon, and a heading naming it. A line that starts with the id answers it whatever follows
(`A7: built as asked`); only a plain `2.` item or a table cell needs the status word, as any list has those. The executor is told of
each one with no status line as it writes the report (`talk.parts_note`, again only when the list changes).

The parts (`parts.prompt_parts`) are the body's numbered headings, `## 1.` or `## Part 1:`, and no list under them; with none,
its lines `1.` / `2)` at column 0. Code fences don't count, there must be two or more from 1, and a list under *Done when* is
bars unless it is the only one. At the finish each part or `amended` event with no line (`parts.missing`; template items
skipped) adds to `warnings`: "parts: report has no line for prompt part 2 (one each: done / partly / not done + why)".
It shows like any kind (`warnings.md`) and never changes the status.

## For the planner

How a planner reads the header (`planner.md`, *Reading a report*, points here):

- `blocks:` what the item blocks; `carry:` what `state.md` should change, folded in by request.
- `partial` is a real shortfall: planned work skipped or not
  delivered, or a hard bar missed, even within ~1 SE (a locked ruling, a required check, a feature that
  doesn't work); nothing broken. A `partial` Matt told to stop, or whose `partial:` parts all wait on Matt, queues no retro (`retros.md`); bring the `matt:` calls to him. A soft-band or measurement miss that the done-when table
  reports is `done`, so it queues no retro. `red`: something broken or unsafe; with `after_red: stop` the repo's
  queue holds until **clear R**.
- A `conductor:` line under the header overrides `status:`: `NOT on main` (red after a
  `done` report; branch kept) or `landed on main … despite …` (conductor's own red; no
  hold). Kept work Matt wants lands with **land X**.
- `model: <id>`, stamped by conductor after the whole header at the finish: the model
  the item ran on (`executors.md`, *Model*). None on older runs.
- `farm: <N> remote, <M> local shards (<jobs>…)`, stamped the same way when the item
  farmed: where its shards ran (`remote-placement.md`, *Remote first*). Local shards beside a
  joined worker while the box was loaded are worth a line.
- A non-`none` `slow:` or `friction:`: mention it in a line only if it points at a fix; it
  counts toward *Maintenance*.
- `warnings:`: raise it to Matt first, kind by kind, with the item's own judgement of
  each (from the report body); a kind repeating across reports is worth a fix prompt.
- `pick:` (one per picker, its manifest path): tell Matt the picker is ready (**pick X**).

## Outcome

The item's final status is the report's status unless something makes it
red: no report, no readable `status:`, no `result` line in the log, `is_error` in the result,
killed at `max_hours` (or `backstop_hours` with none set), in a hung wait or as
stuck after a watch's `stuck:`, interrupted (restart rule), control-folder tamper, a readonly
item that changed its repo, a launch failure (worktree or setup included), a
`paths` violation, uncommitted changes left in the worktree, or a rebase conflict
(including a prose conflict its merge executor failed to resolve).
The reasons are listed in the `finish` and `red` events.

## Reviewing

The signals that mark a report read (`signals.md` has the file format and *Tidy-ups*):

- **reviewed** — `reviewed: <repo>/<NNN_name>` (or `NNN_name`, `NNN`; a name without a
  repo is looked up across every repo, and one found in two is ambiguous: refused), or a
  comma list of them (`reviewed: 182, 183, wordwarriors/184`), each checked as one
  alone; a ref refused refuses the line, and none of it is marked.
  It marks each finished item's report as reviewed and logs `reviewed` (item, `finish`:
  the finish event's id, `status`, `by`: the file's `by:` or `unknown`). Refused for an
  item that has not finished (queued, staged or running) or is unknown. An item already
  reviewed is a no-op said only in the receipt's `result`,
  naming the earlier `reviewed` event (`signals.md`, *Tidy-ups*). Reviewed state is derived from the event log (an item is reviewed once a
  `reviewed` event names it), so it survives restarts, and it is independent of the
  read mark: reading the inbox never marks anything reviewed, and `needs_planner` still
  waits on the read mark. Several `reviewed:` lines may share a file. The event keeps
  `hashes` of the report and its `.audit.md`: when either changes later, the daemon's
  scan (and its first, at start) logs `report_changed` and the item is unreviewed again
  until the next `reviewed:`, which is then accepted (`inbox.md`, *Reviewed reports
  that change*). A report reviewed before hashes were kept is never checked.
- **session_opened** — `session_opened: <item>` (resolved as for `reviewed:`), written by
  the app's **Terminal** and `conductor open`, logs `session_opened` (`session_id`, `by`)
  for a later `report_changed` to name.
- **review** — `review: all`, `review: next` or `review: <ref>` (one token; the ref resolves as for
  `reviewed:`, so `code/2` works) rewrites `review.md` whole: the unreviewed reports'
  briefs (*Briefs*; a red whole), the oldest one due (in a file with `reviewed:` lines before it, the one after those), or that one finished item's report whole, reviewed or not, plus conductor's own past
  the planner's marker for `all` (layout: `inbox.md`, *Review bundle*), and logs `review`.
  It marks nothing reviewed. A queued or running item, an unknown or ambiguous ref, or
  a non-repo prefix is refused (`review: code/003_x has not finished; only a finished
  item's report can be reviewed`, `review: no finished item '009'`); a multi-word
  value fails the syntax check.

## Briefs

A report's first read, and a long one's part of `review: all` / `next` (`planner_read.brief`):
its header lines (bar `model:` and those saying `none`), its title, its **opening** (all that
stands before the first `## ` section), and whole, the sections whose heading matches:

- `DECIDES`: *For Matt*, decision, default, question, deferred, block, partial, red, *About
  conductor*;
- `ACTS` (217): "still off", "off target", "design doc": what missed or comes next, and the
  design doc lines the planner edits in the same turn.

The rest is listed by name and size. A bundle past one part (`REVIEW_CAP`, 24 KB) leaves
openings out, the newest report's first and the oldest's last, until it fits; each is then
listed with its size as `left out for room`. The report's own `read` always has it.

`review: next` gives a report of up to 6 KB (`review.NEXT`, measured without the diff-review
lists) whole, under the line `- the report is whole below …: don't read it again`. If that
takes the bundle past `REVIEW_CAP`, it gives the brief instead, for a red too.
