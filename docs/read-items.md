# Reading an item, its notes, a control file; `match` in prose

Three `read` kinds (172, `planner_items.py`) and `match`'s last fallback (`planner_match.py`).
The rest of `read` is in `mcp.md`; a code repo's files are in `read-repo.md`.

## `match` in prose

When no top-level bullet or table row holds the phrase, `match` returns the paragraph that
does, under its nearest heading: `(<file> › <heading>, line N)` (172, `paragraph_read`:
helium-hustle session 34's six lookups in its prose rule pages all missed). A paragraph is a
run of lines between blank lines. A heading starts a new one, and so does a `**bold lead**`
line after a line that ends a sentence (helium-hustle's rule pages run such paragraphs
together). A heading alone takes the paragraph after it. With several hits, each is listed by
line, heading and first words. With none: `'<phrase>' is nowhere in <file>` (within
`section` when one is named). Bullets and rows are found as before (`mcp.md`).

## `progress`

`read(what="progress", name=<item>)`: the item's last 10 progress notes, oldest first, each
whole (the server keeps 500 characters a note), with its reply tag (`(reply to #12)`) and
figures. An outline-only update shows as its outline line. `status` shows only the newest
note; helium-hustle 296 answered one tell in 4 notes, and the first 3 were unreadable.

## `item`

`read(what="item", name=<NNN | NNN_name | repo/NNN_name>)`: a queued, staged, running,
merging, finished or proposed item, as conductor holds it in `queue/`, `running/`, `done/` or
`proposed/`. It gives the item's state and file, then *Front-matter* and *Prompt*, then
*Amendments* (each `amended` event: id, time, by, state, text) and *Staging questions* (its
last `staged` event's, with their defaults). A long one comes header-first; `section` and
`match` work as elsewhere.

## `file`

`read(what="file", name=<control-folder path>)`: any tracked text file of the control folder,
which is what `edit_state` can write (helium-hustle's `balance-study.md` and
`design-doc-updates.md`). It reads as `repo` reads a page. An untracked file is refused,
naming the tracked `.md` and `.toml` files.
