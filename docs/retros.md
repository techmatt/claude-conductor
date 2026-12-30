# Workflow retros

A workflow retro is a self-audit (`template: self_audit` on a resume item, `templates.md`,
`resume.md`) of one finished item: its own session, forked, looks back over its run into
notes for the repo's next cleanup. Conductor queues one itself when one is due
(`daemon_retros.py`).

## When one is due

`session.retros` counts the repo's non-template, non-resume items finished since the newest
self-audit was queued (its `retro` or `enqueue` event; its finish when it has neither, so
what finishes while one runs counts toward the next). One is due when any of them:

- went `partial` or `red`, unless every reason of its red is an API error or a failed
  launch (`api-retry.md`: such an item is never the one picked either), or a `partial`
  that Matt or the planner told to stop (a `tell` with "stop", not conductor's own;
  `session.told_to_stop`), or a
  `partial` that only waits on Matt (`session.waits_on_matt`): every part of its
  report's `partial:` line is led by `matt:` (`reports.md`), each names what it waits on,
  and no `quiet`, `eta` or `blocked` watch flag stalled it. Conductor checks the naming, not
  the label (`session.matt_on`, at the finish as its `matt_on`): a part must name a
  question the item raised (`questions/<id>`, the id, or `question <n>`) or a choice the
  report lists for Matt (a top-level bullet under a heading naming Matt, `## For Matt`,
  matched by its bold lead or what precedes its first `:`). A bare `matt:` label is a plain
  part. Such an item still triggers by overrunning (below); a `partial` with no `partial:`
  line, one plain part, or a finish without `matt_on`, triggers. Friction alone
  never triggers it either: repeated friction is already tracked over the last five reports
  (`SLOW_WINDOW`, the digest's *repeated* line). Conductor says so once, right after the
  finish, as a `retro_skip` event (with `auto_retros` on): the inbox shows `no workflow
  retro for <X>: its partial only waits on Matt (<part> (on <questions/id or choice: name>); …)`; or
- ran past 1.5× its first ETA and 10 minutes over (`RETRO_OVERRUN`, measured from its
  `start` to the first `progress` with an `eta` or outline), or
- at 12 of them with none of the above (`RETRO_FLOOR`).

It names the item with the most friction among those that triggered it (at the floor, all
of them): its `friction:` parts, watch tells to it, questions that timed out to their
default, watch `eta` flags, and red (counts double); ties go to the latest. Never an item a
self-audit (queued, running or finished, conductor's or Matt's) already covers, nor one
with no session to fork (no `session_id`, a `launch failed` red, or a transcript gone from
Claude Code's projects folder: `resume.md`). Template items
(watches included) and resume items (**ask X**, self-audits) are never counted.

## Queued by conductor

Each tick after a `finish`, `pause`, `resume` or `retro` event, for each repo:

- skipped while the repo is paused (`pause: <repo>`) or a reorder of it is being finished,
  or while a self-audit is already queued or running there (one at a time per repo);
- otherwise the due one is written to `queue/<repo>/<NNN>_post_audit_<X's number>.md`,
  numbered like any item (`nightshift.queue_name`), front-matter `resume: <repo>/<X>`,
  `template: self_audit`, `remote: true` when X ran with the farm (a template has none by
  default; `session.farmed`), no body, and logged as a `retro` event (`of`, `why`,
  `by: conductor`). It fixes the obvious in place and lands like any serial item (`resume.md`), so a red's retro waits behind its hold until `clear:`.
- **A cancel sticks**: `cancel:` of a retro conductor queued records `retro_of` on
  its `cancel` event, its item counts as covered and the cancel as a marker, so it is never
  queued again and nothing that finished before it brings one back; a later trigger still
  gets its own. A new item never takes a number in use either (`items.md`).

The time of day does not gate it.
`[defaults] auto_retros = false` in `conductor.toml` turns it off; then the digest marks
it **due** and the planner queues **post-audit X** itself at session start, unless something
running would be held up by it: then it is the first line the planner raises (Matt's ruling,
Dec 21: one sat due through two sessions). Either way, a planner
reviewing a report may queue **post-audit X** at once, unasked, when a retro clearly makes
sense (Matt's standing call: `planner.md` *Maintenance*). **post-audit X** stays for
retros Matt asks for by hand (`planner-vocab.md`).

## In the digest

`session.md`'s *Maintenance facts* end each repo with a **workflow retro** line: the last
self-audit that ran (item, time), then `queued: <item>` or `running: <item>`, then the
count since. A due one reads `next: post-audit <X> (why)` with when it queues: `queued once
<item> ends`, `queued when <repo> resumes`, or `conductor queues it` (the tick before the
digest had not yet run). With `auto_retros = false` it reads `**due**: post-audit <X>
(why): queue it now (`queue_item`, `meta` `resume: <repo>/<X>`, `template: self_audit` (and `remote: true` when X farmed), body
empty); if it would hold up something running, raise it first instead`: no vocab read.
The inbox shows the `retro` event as `workflow retro <item> queued: post-audit of <X> (why)`.

## For the planner

Process a retro's report as any self-audit's: each **About conductor** point to
`planner-notes.md` by `note(kind="planner_note")` in the turn it is read (nothing else carries
them: helium-hustle 473's were read and never noted), project findings to `state.md`, then the planner itself prunes the habits by `edit_state` (never the retro item; `habits.md`, or an
unsplit `state.md`'s *Planner habits*) to 15 or fewer; past that the digest marks
`**due** trim habits`. Never offer **post-audit** for
a retro conductor queues. A retro or `friction:` line showing a failure the rule ledger
(`preamble-rules.md`) lists as dropped brings that rule back, preferably as a hook: a conductor prompt.
