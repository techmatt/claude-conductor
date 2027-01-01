# `read` `repo`: a code repo's files

The planner's read-only view of a project's code repos, through the MCP `read` tool
(`mcp.md`, *read*): `read(what="repo", name="<repo>/<path>", section?, part?, fields?,
records?, match?)` (`planner_read.repo_file`; JSON in `planner_json.py`).

## Text files

A tracked text file, paged (~8 KB a part) and `section`ed like the control files. One of 4 KB or
less (`SMALL_DOC`) comes whole. A longer one read bare (no `section`, `match`, `part`, `fields` or
`records`) comes as its **outline** (`planner_match.page_outline`; `read` `doc` too): size, `## ` headings with
sizes, the bold leads of a section holding over half the page (of the page, without headings; its
bullets' when no paragraph has one), its first ~600 bytes, and how to read on. A lead is a `match`
for its paragraph; `section="all"` or `part=1` gives the text. A source or JSON file has only the
opening. Why: a bare read gave the first 8 KB where the planner needed a paragraph, 25,000 to
30,000 tokens in helium-hustle session 58. A `section` that matches no
heading of a markdown page returns it whole when 4 KB or less, else its section list, not a
refusal, so a guess costs no extra call. `match` on a text file reads one bullet, table row or paragraph, as on
any file (`mcp.md`); held by 2 or 3 (`FEW`), each comes whole under its place, within one part,
rather than a refusal listing them; in a long one, the block around it (`read-items.md`, *`match` in
prose*). `<repo>` or a folder (`<repo>/<dir>/`) lists its tracked names.

## Search

`read(what="repo", name="<repo>/<folder or file>", section="search", match="<phrase>")`
(`planner_search.search`): every line of the tracked text files there holding the phrase, case
and spacing free, as `path:line: text`, a long line cut to 160 characters around its hit;
headed with the hit, file and searched counts. A repo's `search_skip` globs (`conductor.toml`; generated copies of text
searched already) stay out of a wider search, which counts them: ``Left out by `search_skip`: 38 lines in
content/prose.md (24), …``; a `name` a glob covers is searched. Past 40 hits (`HITS`): the count and the files
the rest are in. Images, binaries, non-UTF-8 and files over 2 MB are passed over; untracked
and ignored files are never seen (`git ls-files`). Why: finding where a rule lives took about
ten guessed-file `match` reads in helium-hustle session 46; now one search, then one `match`.

Refused with the reason: a repo not the project's, a path outside it (`..`, `.git`),
untracked, git-ignored, binary, not UTF-8, or an image (`.png`, `.jpg`, … `.svg`, `.pdf`:
the planner looks at those itself, over the bridge).

## Declared data

A project's files outside git (a save file on Drive) read only when `conductor.toml` declares them:

```toml
[data]                                               # name = a file or folder
save = "C:/Code/gdrive-sync/wordwarriors/save"
```

`read(what="data")` lists the names, `name="save"` a folder's 10 newest names and the total (all by
`part`, those holding a phrase by `match`) or the file, `name="save/newest"` the folder's last changed file,
`name="save/progress.json"` one under it, with `section`, `match`, `fields` and `records` as here
(`planner_items.data_read`). Read only, text up to 20 MB (a page past one part: its section list, then its top, `_top`); a path that climbs or links out of
the declared folder is refused, as is anything undeclared.

**The newest file**: `<folder>/newest` takes the files directly in that folder (a file really named
`newest` wins). The first line names the one chosen, with its size and time, and the footer's next call
names that file, not `newest`, so a later part stays in it. `section="search"` and `match` work on it too.
What Matt has just seen in play: `read(what="data", name="playlogs/newest", part=-1)`.

**Search in one** (`planner_search.line_search`): `section="search"` with `match` lists every line of
the file holding the phrase, case and spacing free, as `<line number>: text`, 40 shown (`HITS`) under
the full count, a line over 300 characters (`DATA_CHARS`) cut around its hit. One file at a time, not a folder. For JSON
lines (a play log), `fields="tick, run, gains.credits"` prints only those keys, a ` | `-joined row a
line after its number: dotted for nested ones, blank where a line lacks one, a key none of them has
named above the rows with the keys they do have; a line that is no JSON object keeps its text. A `match` without
`section` that is refused though lines hold it names this search. The phrase is matched as the file
writes it: `"kind":"retirement"` does not find `"kind": "retirement"`. Why: about 20 calls, half of
them refused, to follow a few events through a 1 MB log in helium-hustle session 67.

**`where`: JSON lines by their fields** (`planner_search.conditions`), with or without `match` (with both, both
must hold). Conditions joined by commas, all of which must hold, on the same dotted paths as `fields`:

- `field=value`: equal. A number equals the same number however written (`run=4` is not 10 or 40); text is exact,
  case included; `true`, `false`, and `null` as JSON writes them.
- `field=low..high`: a number in the range, both ends included; `860..` and `..5150` leave one end open.
- A value holding a comma or `..` goes in double quotes (`name="a, b"`); a quoted value is text, never a range.

A line that lacks the field, or is no JSON object, doesn't pass. When nothing passes, the answer says how many lines
each condition left, in order: `kind=snapshot leaves 1513, then run=9 leaves none`, with the keys there when no line has the field.

**`spread=true`: rows over the whole file.** When more lines are found than one part shows (40, or fewer if they
are long), it shows as many as fit, evenly spaced by position among the lines found, the first and last always
included, and says so: `515 of 2034 lines … (40 shown, evenly spread, about 1 in 13.2, the first and last included)`.
Without it the first 40 show. Both options work with `section="search"` on a `[data]` file only. A run from first day to last:

    read(what="data", name="playlogs/newest", section="search", where="kind=snapshot, run=4", spread=true,
         fields="day, boredom, ranks.humanist, buildings.meditation_garden")

Why: "why did this run last 14 years?" took helium-hustle session 74 about two dozen reads of one log.

## From the end

`part=-1` is the last part of any read that comes in parts, `-2` the one before it
(`planner_paging.paged`); the footer then names the part before. A last part under half a part's size
is filled up with the end of the one before it, and says so. A part that starts inside a line (one
longer than a part) opens with `(starts inside line 412)`. Why: helium-hustle session 70 took four
reads, one a guess at the last part's number, for a play log's last few lines.

## JSON records

**`records` alone** (`json_value`; no `fields`, no `match`) returns the value at that dotted path
and nothing else: a list a record a line, an object a `key: value` line per key (nested values
as JSON), a scalar as itself. A path that isn't there is refused with the keys (up to 40) at
the level that lacks it, whichever way `records` is used.

**Finding them.** `records` is the dotted path to the list of records (`modes`), or to an
object of objects, read as keyed rows. Without it: the file itself if it is a list, else its
one top-level list of objects (several: refused, naming the keys), else, with none and the
file an object of objects, the file as keyed rows.

**`fields`** (`"style, score, status, level, rank"`) reads chosen fields of every record:
a header row (`key` first when keyed), then one ` | `-joined row each, a missing field `-`; a
field may be dotted (`show.0.keep`). A field no record has is named before the rows, with the fields
the records do have: `no record has cost; their fields: id, score, tier`; when no field named
exists, that line comes alone, without rows.

**`match`** on a `.json` file (`json_match`) returns the records holding the phrase
(case and spacing free, in any key or value, or a keyed record's key): one compact JSON line
each (`<key>: ` first when keyed), or with `fields` only those fields, as rows. A record whose
`id` (else `key`, `name`, else its key) is the phrase comes first. Past 5 (`MATCH_RECORDS`):
the first 5 and the count. A miss names the record count and up to 8 ids.
