# Queue items

## Queue items

`queue/<repo>/NNN_name.md`: YAML front-matter, then the prompt body. A name shaped like
an amendment (`NNN_name.amend[.<tag>].md`) is never an item: it is invalid if parsed as one.

```
---
repo: sandbox            # required; must match the queue folder
locks: [shared]          # named locks beyond the repo's own implicit lock; `quiet` holds the whole box (scheduling.md, *Quiet*)
depends_on: [001_hello]  # 001_hello, 001, other-repo/001_x; each must have finished `done`
after_red: stop          # stop (default) | continue
needs_planner: false     # true: the repo's next item waits until the read mark passes this finish (nothing else)
readonly: false          # true: conductor checks the repo is unchanged afterwards
max_hours: 1             # time budget (a target) and kill; none: no limit, killed only at backstop_hours
alongside: the recorder's save path only   # one line: may start beside running items (below)
paths: ['src/ui/**']     # legacy: globs the item may change (see `paths:`)
stage: false             # override the repo's `stage` setting for this item
ultracode: true          # launch with Claude Code's ultracode on (see ultracode.md)
audit: true              # keep audit notes beside the report (see templates.md)
template: cleanup        # a conductor-owned prompt (templates.md): cleanup, general_cleanup, test_cleanup, …
resume: sandbox/001_x    # ask a finished item's own session, forked; readonly unless `template: self_audit` (resume.md)
model: opus              # a resume item only: its fork runs on this model, not its source's (resume.md)
rules: true              # it bumps the rules revision (the preamble's calibration line; `[rules]` parked edits ride any serial item)
needs_pick: card_fonts   # a picker's name, or a list [a, b]: waits for every one's saved choices, then carries them in order (picks-after.md)
remote: true             # `farm-seeds` on its PATH, in a project with `[remote]` (remote-workers.md); holds without; unset: `[remote] default`
external_data: true      # changes data outside git: told to commit before each step; a red one offers `land:` (restart.md)
images: [021_1.png]      # Matt's pictures in the control folder's images/: copied into the worktree, cited in the prompt (images.md)
memory_gb: 16            # its memory budget, stated in the prompt and held at each sample; 0: none (memory.md, *Budget*)
config: {setup: [npm ci]}   # conductor.toml values set as it lands (*Config on landing*)
waits_for: other-project/repo/045_x   # a held item only: announced as ready to approve once that one finishes (held-items.md)
---
Prompt body.
```

A body's numbered parts (its numbered headings, `## 1.`; with none, `1.`, `2.` at column 0) are each owed a line in the report,
done / partly / not done with why, as is each amendment; one missing is a `parts:` warning
(`reports.md`, *Parts*).

Unknown fields, a mismatched `repo`, bad values or an empty body (allowed with
`template:`, whose text is the prompt) make the item **invalid**: logged once (and again whenever the file changes) and its queue holds
until the file is fixed — an item not yet started may be rewritten freely.

**Rewriting a queued item.** Conductor parses `queue/` afresh every tick, so a rewrite
of an item that has not launched takes effect: the launch reads the file as it is then.
Each change to a queued file's bytes logs an `edited` event (an Activity event, so the
planner and the Events tab see that the rewrite landed) whose `changes` say what conductor
now holds (`daemon_queue.changes`): each front-matter field added, removed or changed
(`needs_pick: art_alts_183 added`, `max_hours: 2 → 3`), then `body +A −R line(s)`, or
`whitespace only`; the receipt repeats them, so a planner checks there that its edit
arrived. `queue_item` checks a rewrite as the daemon will (`items.parse`, `state.check_items`)
before writing it, so a refused one leaves the file as it was; a write over the file bridge is
checked only once it is there. The scan judges the version it parsed
(`Item.read`); one landing mid-tick is the next tick's. A rewrite adding or changing `needs_pick` whose picker
is already saved carries those choices at launch (`choices`; the receipt says so). A write
of identical bytes (a newer mtime, nothing else) logs `edited` with `identical: true` and a
receipt saying nothing changed, with a warning to resend or amend. A stage belongs to the text it
read, so a rewrite of a staging or staged item discards the stage (a staging executor is
killed) and stages it again from the new text when it still waits (`warning` *stage
discarded … it starts again from the new text*; `worktrees.md`, *Staging*). Except:
a rewrite changing only front-matter the stage never reads (`audit`, `after_red`,
`depends_on`, `locks`, `needs_planner`, `alongside`, `waits_for`: `items.STAGE_FREE`) keeps the stage,
and the launch reads the new flags; `edited` carries `stage_kept: true` (`staged: false`),
the receipt says `its stage is kept (only front-matter the stage doesn't read changed)`.
The stage record's `stage_hash` is the file's hash less those keys. Amendments
already sent stand: the new stage's prompt shows them, its resume message carries
them, and the receipt, warning and `edited` (`amendments`) name each. A rewrite
that lands mid-launch, between the tick's scan and the move into `running/`, undoes that
launch (its worktree or stage discarded, `edited` with `launching: true`) and the next
tick launches the new text. Once the item has moved to `running/`, a write to its queue
file can't reach it: it is set aside as `NNN_name.md.bad` with an `invalid` event, never
left to hold the queue (the same for a queue file named like an item in `done/`). A stage
found changed after a restart logs `edited` too. To add to a plan that still stands,
keeping a stage, or to change a running item, amend it instead (`progress.md`, *Amendments*).
Its receipt: `receipts/queue/<repo>/NNN_name.md` (`receipts.md`).

An unquoted `depends_on: 001` is the YAML integer 1; conductor matches bare numbers
numerically, so it still resolves. A number two items share (`receipts.md`)
names neither: a `depends_on` on it holds.

**A new item never takes a number in use**: a queue file whose number an item of its
repo already has (queued and enqueued, running or done; cancelled ones aside) is renamed
to the repo's next number (`nightshift.queue_name`) before it is enqueued; its `enqueue`
carries `renumbered_from` and `number_taken_by`, and its receipt stays at the name written
(`receipts/queue/<repo>/<old name>.md`), saying `renumbered from <old>: its number was
already <id>'s`. Of two new files with one number in a tick, the later in name order moves.

A `depends_on` that can never be met in order is flagged when the item is queued or
rewritten, not only as a hold once it is the head: the receipt stays `accepted` and gains
a `warning` naming each such dependency and why (later in the same queue; already ended
`partial`, `red` or the like; cancelled, which holds only this item: `scheduling.md`), and
the `enqueue` event carries it too (`state.dependency_warning`). A dependency not written
yet is not flagged. Through the MCP `queue_item`, a `depends_on` naming an item later
in the same repo's queue is refused before anything is written (`state.later_in_queue`):
the refusal says to queue it after that item (and drop `depends_on`) or `reorder:` first.

**Config on landing.** `config:` carries the `conductor.toml` values the items after this one
need, so a new repo's queue runs on without a planner turn (`repo_config.py`, `daemon_config.py`):

```
config:
  shared: [art/raw]            # its own repo's `shared` and `setup`
  setup: [npm ci]
  run: {dev: {command: npm run dev, url: "http://localhost:5260"}}    # `[run.<name>]` in its repo
```

Nothing else is taken (`run` tables: `command`, `url`, `ready`, `ready_seconds`), so an item can
loosen no guard; the front-matter is the planner's, never the executor's report. A key already in
`conductor.toml` with another value is refused, as is a value that would not load: the item is
invalid before it runs. Its prompt says what will be set. When it lands (a merge or `land:`, not
a red) the daemon writes the file, comments kept, commits it, reloads (`config_reload`) and only
then logs the finish, so the next item's worktree has it. What can't be set by then is a
`warning`; the item landed all the same. A `readonly` item may not carry one.

**Scheduling** (order, holds, readonly, `alongside` and exclusive items): `scheduling.md`.

**Preamble size** follows from the item, with no field for it: a short plain item gets the
light preamble, anything else the full one (`preambles.md`). To give a
short item the full ceremony, set `max_hours`.

Items move `queue → running → done` by atomic rename.

**max_hours** is enforced by the daemon; an item with none is killed only at the backstop
(`backstop_hours`, 8: ends a hung run; the preamble says it has no time limit), and the
kill reason says which (`daemon.kill_what`). Past the deadline (stored in `.run.json`, so
it survives restarts) the executor's whole process tree is killed (`kill` event). Time
blocked on a question does not count: no kill while a blocking ask is open, and when it
resolves the deadline moves later by the time it was open (`deadline` in the `answer`
event; `blocked_seconds` in `.run.json`). Time waiting on a defaulted ask does count.

**readonly** items: conductor records the HEAD and tracked-file status of the item's
worktree (or repo) before and compares after; any difference is red. Commits made by
any item are logged as `commit` events (`scope` = the repo, `branch` when in a
worktree) when it exits; the merge then lands them on `main` rebased, under new shas.

## `paths:` concurrency

Legacy: still honoured, but no longer offered to planners; `alongside` replaces it. An item may declare `paths:` — globs relative to the repo root, `/`-separated. `*`, `?`
and `[...]` match within a segment, `**` any number of segments, and a glob also covers
everything under a folder it matches (`docs` = `docs/**`); case is ignored.

- **Running together.** A queue head may start while other items of its repo run (or
  wait to merge) only if the repo uses worktrees, both items declare `paths`, every
  pair of their globs is disjoint, and they share no named lock. Otherwise the repo
  lock is exclusive, except that a readonly item never takes it (`scheduling.md`, *Readonly items*). Disjointness is conservative: two globs count as disjoint only
  when, segment by segment, two literal segments differ or a literal fails a wildcard;
  two wildcard segments, a `**`, or one glob being a prefix of the other count as
  overlapping.
- **Enforcement.** After the run, every file the branch changed (`git diff` from the
  cut point) must match a declared glob. Anything else is a `paths_violation` event
  and the item ends red, unmerged. Enforced in `worktrees = false` repos too.
- **Prose files.** Each repo's `prose` globs (default `["CLAUDE.md", "README.md",
  "docs/**/*.md"]`; `prose = []` turns it off) name the shared prose nearly every item
  touches. Changes to them never count against `paths`: an item may edit them without
  declaring them, and two items that both edit `README.md` still run together when
  their code paths are disjoint. A declared glob that names only prose (a prose glob
  itself, or a literal path one covers, like `README.md` or `docs/a/b.md`) is left out
  of the disjointness check, so an item whose `paths` are all prose shares with
  anything that declared `paths`. A wildcard like `*.md` or a folder like `docs` is
  not prose-only and still counts. At merge, prose merges textually through the
  rebase; a real conflict there goes to a merge executor (`merge-conflicts.md`,
  *Prose conflict*). The preamble tells a `paths` item its prose files are exempt.
