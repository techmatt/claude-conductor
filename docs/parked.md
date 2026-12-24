# Parked edits

Small edits the planner parks for a repo (a rename, a wording fix, a stale line) wait in
the control folder, and conductor hands them to the next item that can safely carry
them. Code: `parked.py`.

**Files.** `parked/<repo>.md` is the planner's, written over the bridge like a queue item:
one edit per line starting `- `. `[rules]` first marks an edit that changes play. Any
other line is ignored, so a heading or a note is fine. `parked/` is runtime and ignores
itself (its `.gitignore` is `*`, written at daemon start), so no request is needed.
Each write gets a receipt, `receipts/parked/<repo>.md`, saying how many edits wait
(`receipts.md`).
`parked/<repo>.done.md` is conductor's: each edit handed out, as
`- <edit> — <item name> (<launch time>)`.

**Withdraw or replace**. A waiting line can be taken back or changed by a piece of
it found in exactly one waiting line (any case): the signal `park: <repo> remove <piece>`
or `park: <repo> replace <piece> => <new line>` (`park: <repo> <line>` adds one), or MCP
`park` with `op: remove | replace` and `match`, which writes that signal. The daemon makes
the change (`parked.apply`), logs `parked_edit` (`op`, `was`, `line`, `waiting`), and the
receipt names what changed and lists every line that waits after (`P1. … | P2. …`) and who
carries them, each line by its first 60 characters (`parked.gist`). A piece in no line or several is refused, naming them; one already handed
out names its item from the done file (only a `tell:` reaches it now, or a parked undo).
Every park receipt (an add over the bridge too) lists what waits.

**Who carries them.** At launch (`_start_exec`, the prompt's second half) a **serial**
item, meaning not `alongside`, not `readonly`, not a template and not a `resume:` item,
takes every line, `[rules]` ones too. A `[rules]` edit writes the repo's
`docs/rulings.md` like any other edit; a template (a cleanup that must keep identical
results) still never carries one. Taken lines move out of `parked/<repo>.md`
into the done file at once, and the run record keeps them (`parked: [{n, text}]`, so a
restart never takes them twice). The `start` event lists them (`parked`).

A cleanup, general cleanup or bug hunt is shown them without taking them, as already
settled (`templates.md`, *Already ruled or deferred*).

**In the prompt.** After the body (and in a staged item's resume message), a section
`## Parked edits (also do these)` lists them as `P1.`, `P2.`, …, asking the executor to
do each unless it conflicts or is unsafe, and to answer each in its report as `parked
P<n>: done` or `parked P<n>: skipped (why)`. They are in scope whatever the prompt's own
file limits say; only a declared `paths:` binds them. It adds that an edit changing play may turn a sim or loadout check red: patch the check
when the red is the edit's intended effect (an expected value moving), else leave it red and
report it, the `parked P<n>:` line saying which.

**"Accumulate" is `park`**. "Accumulate these" or "hold these for a batch"
means park them, nothing more: never a batch list kept in `state.md`.

**At finish.** Before the `finish` event (`_settle_parked`, once per item, saved before it
acts): if the item's work landed (not red), the edits its report answered `done` stay
done, and every other one, whether skipped or unanswered, goes back to the top of
`parked/<repo>.md`. A red item lands nothing, so all of them go back. The finish carries
`parked_done` and `parked_back`, and the inbox line says `parked edits: N done, M back`.

**Visibility.** The inbox's *Now* line per repo shows `N parked edit(s) waiting (K
`[rules]`)`, and the digest's *Maintenance facts* has `parked edits waiting: N`. A queue
receipt names what the item will carry as the queue stands (`carries 2 parked edit(s)
as things stand: …`, after its start estimate). While edits wait it always says:
one behind an earlier serial item reads `carries none of the N parked edit(s) waiting:
<item> ahead of it takes them`, one not serial `…: not a serial item`. It is an estimate:
a line added before the launch rides too. The park receipt names the queued item that
will carry them, by the same rule; when a launch took them before the receipt was written it
names that item instead (`handed to 469_x, now running: P1. …`).
