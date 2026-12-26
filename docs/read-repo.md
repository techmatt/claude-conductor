# `read` `repo`: a code repo's files

The planner's read-only view of a project's code repos, through the MCP `read` tool
(`mcp.md`, *read*): `read(what="repo", name="<repo>/<path>", section?, part?, fields?,
records?, match?)` (`planner_read.repo_file`; JSON in `planner_json.py`).

## Text files

A tracked text file, paged (~8 KB a part) and `section`ed like the control files. A markdown
file with `## ` sections that fits one part comes whole; a longer one as its section list with
sizes, then its text from the top as far as the part holds, saying where it stopped
(`planner_read._top`; `section`, or `"all"`, for the rest). A `section` that matches no
heading of such a page returns it whole when 4 KB or less (`SMALL_DOC`), else its outline, not a
refusal, so a guess costs no extra call. `match` on a text file reads one bullet, table row or paragraph, as on
any file (`mcp.md`); held by 2 or 3 (`FEW`), each comes whole under its place, within one part,
rather than a refusal listing them; in a long one, the block around it (`read-items.md`, *`match` in
prose*). `<repo>` or a folder (`<repo>/<dir>/`) lists its tracked names.

## Search

`read(what="repo", name="<repo>/<folder or file>", section="search", match="<phrase>")`
(`planner_search.search`): every line of the tracked text files there holding the phrase, case
and spacing free, as `path:line: text`, a long line cut to 160 characters around its hit;
headed with the hit, file and searched counts. Past 40 hits (`HITS`): the count and the files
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

`read(what="data")` lists the names, `name="save"` a folder's files (newest first) or the file,
`name="save/progress.json"` one under it, with `section`, `match`, `fields` and `records` as here
(`planner_items.data_read`). Read only, text up to 2 MB; a path that climbs or links out of
the declared folder is refused, as is anything undeclared.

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
