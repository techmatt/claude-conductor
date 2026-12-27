# Reading an item, its notes, a control file; `match` in prose

Three `read` kinds (`planner_items.py`) and `match`'s last fallback (`planner_match.py`).
The rest of `read` is in `mcp.md`; a code repo's files are in `read-repo.md`.

## `match` in prose

When no top-level bullet or table row holds the phrase, `match` returns the paragraph that
does, under its nearest heading: `(<file> › <heading>, line N)` (`paragraph_read`). A paragraph is a
run of lines between blank lines. A heading starts a new one, and so does a `**bold lead**`
line after a line that ends a sentence. A heading alone takes the paragraph after it. With several hits, each is listed by
line, heading and first words. With none: `'<phrase>' is nowhere in <file>` (within
`section` when one is named). Bullets and rows are found as in `mcp.md`.

**A bold lead** (`lead_paragraph`): when the phrase is one paragraph's bold lead (`Tech level` for
`**Tech level** …`), that paragraph comes back where a bullet's passing mention would have; when it
is, or starts, one and the read would have been refused as held by too many, likewise. The other
lines holding it follow, by number.

**A long paragraph** (over 3,000 bytes, `LONG`: a source file's data array, say) comes as what is
around the match, never from its top (`_around`): the innermost block holding the matched line
that fits a read, found by indentation, with the line that opens it and the one that closes it (a
block under 5 lines gives way to the one around it when that is not long too); failing that
the paragraph if it fits, else up to 12 lines each side, and a huge single line cut around the
phrase. Headed `(<file>, lines 84-161 of 474, the match on line 85; wider: `part=1` without
`match` or `section`)`, that part of the file being the one holding the match. Up to 3 places
come back together if they fit; more are refused, each matched line listed by number.

## `progress`

`read(what="progress", name=<item>)`: the item's last 10 progress notes, oldest first, each
whole (the server keeps 500 characters a note), with its reply tag (`(reply to #12)`) and
figures. An outline-only update shows as its outline line. `status` shows only the newest
note.

## `item`

`read(what="item", name=<NNN | NNN_name | repo/NNN_name>)`: a queued, staged, running,
merging, finished or proposed item, as conductor holds it in `queue/`, `running/`, `done/` or
`proposed/`. It gives the item's state and file (finished: its `cost:` line, `reports.md`), then *Front-matter* and *Prompt*, then
*Amendments* (each `amended` event: id, time, by, state, text) and *Staging questions* (its
last `staged` event's, with their defaults). A long one comes header-first; `section` and
`match` work as elsewhere.

## `file`

`read(what="file", name=<control-folder path>)`: any tracked text file of the control folder,
which is what `edit_state` can write (helium-hustle's `balance-study.md` and
`design-doc-updates.md`). A page past one part comes as its section list, then its top (`planner_read._top`). An untracked file is refused,
naming the tracked `.md` and `.toml` files.
