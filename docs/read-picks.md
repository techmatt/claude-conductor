# Reading picks and kept files; `on_pick`

Three things the planner reads after a picker or an item ends:
the saved choices, compact; a command's output run on them; and an item's kept text files.
Pickers themselves: `picks.md`. Other reads: `mcp.md`, `read-items.md`, `read-repo.md`.

## `read` `picks`

`read(what="picks", name=<picker>)` gives a saved picker a line a row:

```
target_palette_sweep_r1: "Target palettes: …" · saved 7:45am · 15 picks in 12 of 21 rows, 12 changed, 0 notes
manifest fractal-wallpapers/artifacts/pickers/target_palette_sweep_r1/manifest.json
(each pick's file: fields="files"; the saved file: section="json")

tri_mosaic: tri_mosaic__025, tri_mosaic__063
logo: current (default) · Matt's note, whole
trim: none (default dropped)
nothing picked (9): lit_petals, flame_veil_violet, …
```

- A row's keys in option order, then its note whole (a multi-line note indented below).
- `(keeps current)`: he chose a one row's first option. `not answered`: he chose nothing there, not even
  to keep it; with a note the row has its own line, the rest share one, `not answered (3): …`.
- `(default)`: the row was left as it started (a many row on its `default`, or a one row of an older
  save on its first option), so picked and changed differ; `(default dropped)`: a many row emptied of
  its default. Rows with nothing picked, unchanged and no note share the last line.
- `fields="files"`: each key followed by its image's repo-relative file, to quote, never guess.
- `section="json"` (or `all`): the saved `.choices.json` whole with each row's file. The file itself and what `needs_pick` carries are unchanged.
- Then `## on_pick` and the command's output file, when the manifest has one (below).

## `on_pick`: a command run when a picker is saved

A manifest may name one shell command, `"on_pick": "<command>"`. After each save the daemon
runs it in the repo's **main checkout**, through Git Bash as an executor's Bash tool does
(`on_pick.py`):

- `{choices}` in the command is the choices file's absolute path (`/` separators; quoted
  only if it holds a space); `CONDUCTOR_CHOICES` holds it too. The command must only read:
  conductor doesn't check, and its writes are nobody's.
- Its output (stdout and stderr, the first 6,000 bytes) goes to `picks/<name>.on_pick.txt`
  (git-ignored, beside the choices), headed by the command, when it ran, `exit N` (`(FAILED)`
  when not 0), `TIMED OUT after 120s (killed)` or `could not start`, and seconds taken.
- 120 s cap, then its process tree is killed. Nothing about it delays or loses the picks:
  they are saved before it starts.
- **A busy repo**: it never runs beside what it could disturb. While an item runs in the
  main checkout (`worktrees = false`) or a merge or `land:` holds it, the command waits, its
  output file saying `waiting since …: <why>`; while it runs, no merge starts in that repo.
  Items in worktrees go on beside it. One runs per repo at a time.
- A re-save runs it again and replaces the output; a save during a run queues one more.
- A finished run logs `pick_command` (`events.md`); the inbox's event line names it, and the
  *Picks* line of a saved picker adds `on_pick ran|FAILED|TIMED OUT|waiting|running: with
  the picks in read picks`.
- Pending runs live in the daemon: a restart drops one not yet started (the picks stand;
  re-save to run it).

The executor's picker section of the preamble says when to add one: the result is a script
run on Matt's choices (`style keep-rates <choices> <key file>`, say).

## `read` `kept`

An item's kept files: `.conductor/kept/<repo>/<item>/` (its worktree's `out/keep/`, moved
there when the worktree went, `worktrees.md`) and the main checkout's git-ignored
`out/keep/<item>/`. Reports point at small files there (REDRAW.md, table.txt, a key file).

- No `name`: every item with kept files, and where.
- `name` = an item (`NNN`, `NNN_name`, `repo/NNN_name`): its files in both places, with sizes.
- `name` = `<item>/<path>`: that file, read as `repo` reads one (a long Markdown page
  header-first; `section`, `match`, `part`). Text only: images, binaries, non-UTF-8 and
  files over 2 MB are refused; so is a path climbing out of the item's folder.

Nothing else git-ignored reads: `repo` and `file` still take tracked files only; `repo` on
an `out/keep/<item>/…` path says to use `kept`.
