# Picks: after the save

What happens to a picker once Matt saves (or doesn't): which ones are pending, how a round
retires, and items that wait for choices. The manifest, server, page and choices file:
`picks.md`; reading them: `read-picks.md`.

**Pending.** A finished item whose `finish` carries `pick` is *saved* when a choices file
for that ref was saved after the finish, else *opened* when a `pick_open` for it came
after the finish, else *waiting*. So a later item that reuses a manifest path starts
again at waiting. Every such item in the current view is pending; so is one settled by a
checkpoint while its picker is unsaved and no later finish names the same manifest, so
a picker never drops out unpicked (saving it, even unchanged, lets it settle). The
inbox's *Picks* (`inbox.md`) and the app's **Pick…** buttons both read it; the app keeps an unsaved
one among the current finished rows, however old.

**Retiring.** Executors never delete a picker's files (the preamble says so); conductor does, by retiring it. A picker's
**series** is its name minus a trailing `_r<N>` (`art_alts_r2` → `art_alts`, round 2).
Once a choices file is saved for a round, every live picker of that series with a lower
round is retired: after each `pick_saved` and at daemon start (a save made by `conductor
pick` with no daemon). A name with no round is retired only by the signal `retire:
<name>` (planner or app). Retiring never deletes. It keeps in place every **picked image** (a `file`/`files` any saved choices file of the
repo names, any picker, any round; an older save's found through its manifest), a file git
tracks (moving it would dirty `main`) and an image another live picker still shows (a round's
"current" tile is often the last round's pick); the choices file stays. Everything else, the
manifest included, **moves** to `_to_delete/<YYYY-MM-DD>/<name>/` under its repo-relative
path. `_to_delete/` is one per repo: in the `shared` folder holding the manifest, else the
repo's first `shared` folder, else the main checkout's root (added to the clone's
`info/exclude`). Dated folders older than `[defaults] to_delete_days` (7) are deleted at
daemon start and when a `disk_cleanup` launches (`to_delete_purged`). It logs `pick_retired` (name, manifest, `moved`, `to`, `kept`, and
`later` or `by`), drops the name from the server (its URLs 404) and from *Pending*, and the
inbox's *Picks* lists it for a day. A name is retired once; `retire:` on an
unknown name is refused (on a retired one it is a no-op its receipt names), and so is
`pick:` or `conductor pick` on a manifest with a
retired name (a tracked manifest stays, its images don't), so a new round takes a new name.

**Items that need a pick**. Executors never see the control folder. `needs_pick: <name>` in an item's
front-matter waits until that picker's choices are saved, then appends them to the prompt
at launch, after the body: the title and save time, then a line per row with the chosen
key (a many row's kept keys), its option label, the chosen image as `<repo>/<path>`,
`changed`, and Matt's note. A `not answered` row is no choice: the section says an earlier round's
stands, else to leave it and name it in the report. A retired picker with saved choices is accepted (its picks stay in
place), so a wiring item for a partial redo names both rounds, `needs_pick: [art_r1, art_r2]`:
each section says the later round's row wins where both have one. Each ends with the `carry:`
line and report path of the item that made the picker (the newest finish before the save whose
`pick:` names it; none: nothing), as the item launches before the planner reads that report. The text
is fixed at launch, in the run record; a staged item's stage waits too, since it would
read a prompt without them, and its resume message repeats them. It takes a list too, `needs_pick: [project_art_r1, research_glyphs_r1]`:
it waits for every picker, and appends each one's section in the order given (a repeat counts
once; an empty list is refused). The `edited` event's `choices` and the enqueue's `needs_pick`
are lists.

**An amendment** takes `needs_pick` too (a name or a list; the `amend` tool's argument, or the
amend file's front-matter), for picks made once the item is staged or running: the daemon
appends the same sections (`picks.section`) to its text when it takes it, and `amended` carries
`needs_pick`. It never waits: a picker with no saved choices, or only ones older than a later
finish naming its manifest, is refused (`amend_refused`; the tool refuses before writing).

For an item:

- **Waiting** is a wait, not a hold (the digest's *Picks* already asks Matt): no `hold`
  event or toast. A queue head's wait holds its queue; an `alongside` or readonly item
  waits behind its head without blocking it. The receipt says `waits for Matt's choices
  for picker <name> (`needs_pick`)`; so do `conductor status` and the Repos tab. A save
  older than a later finish that names the same manifest does not count (*Pending*).
- **Refused**: a name retired with no choices saved (a `retire:` before any save), or one
  conductor has never seen (no choices file, no `pick_open`, no finish naming a manifest of
  that name), makes the item invalid: `invalid`, a `refused` receipt, its queue held until
  the file is fixed. So it is queued once a report names the picker, or behind the item that
  makes it: a picker no one has seen yet is accepted when an item running, or queued ahead
  of it in its repo, names it in its prompt as a word (`picks.maker`). It then waits as for
  any unsaved picker, the wait naming its maker (`picker x (once code/303_y makes it)`). If
  the maker finishes and no report named the picker, the item turns invalid as above, the
  reason saying the maker finished without making it. A name not shaped like a picker's is refused
  by the front-matter check, in `proposed/` too.
