# The planner's MCP server

`conductor mcp` (`src/conductor/planner_mcp.py`, reads in `planner_read.py`, `edit_state`'s
text work in `planner_edit.py`) is a stdio MCP
server named `conductor` that a claude.ai planner chat linked to this machine calls through
the Claude desktop app (as `mcp__remote-devices__conductor__<tool>`). It replaces the file
bridge's stage / commit / receipt round with typed calls that return their result (136,
138, 140). The bridge (`planner-bridge.md`) is the exception: images, or a note saying why.

## The rule for every write

A tool that changes something writes the very file the planner wrote over the bridge (a
signal, request, queue or proposed item, amendment, answer file, parked line, backlog item),
`by: planner`, as `.tmp` then renamed, LF endings, local-time stamps; then waits up to 30s
(`RECEIPT_SECONDS`) for its receipt (`receipts.md`) and returns it, lean: `accepted: <result>`
(and `WARNING: …`), `pending (<write>): <what holds it>` or `REFUSED: <reason>` (ending with
the accepted form), then up to four event lines (once accepted, each cut at 120 characters:
the planner wrote that text, 154). A rewritable file (queue, proposed, parked,
backlog) waits for a receipt whose `written_ms` is at least the write's. No receipt in time:
it says so and names `read(what="receipt")` for later. The daemon tells its writes apart
(*Attribution*). `read(what="receipt", name=…)` takes the path as the unnamed listing
prints it (`requests/<stamp>`), the receipt's own path or a failed request's `.failed`
folder; with no receipt it says `failed: <reason>` for a request the daemon refused, or
`written, no receipt yet` for a mark not taken (167). A request whose handling raised still
gets its receipt.

## Attribution

Before each write lands the server writes a mark, `receipts/.mcp/<the write's path, / as ~>`
(`daemon_receipts.mark`; for a signal or amendment, just before its rename). The daemon's
`EventLog.before_append` hook adds `via: mcp` to every event of a marked write: one whose
paths hold it, every event of a marked signal file or request (`_receipt` context), and an
item renumbered from the marked name. The write's receipt says `via: "mcp"` and takes the
mark away; a mark no receipt took is pruned with the receipts (3 days). Proposed, parked
and backlog writes, which log no event of their own, log `planner_write` (`what`, the path)
when marked, so they show too. A bridge write is one without `via`; `conductor stats`
counts both per session (`stats.md`).

**A daemon that takes no writes** (no `daemon.json` process, or a stale heartbeat:
`state.daemon_info`) refuses every project write before anything is written:
`<project>'s daemon is DOWN: it is stopped. Start it: … Nothing was written.` Reads and
`status` still answer.

## The tools

| tool | writes / reads | returns |
|---|---|---|
| `status(project?)` | `state.scan`, `daemon.json`, `events.db` | the planner writes since the newest session start (count; lines only for the bridge's, the newest 4: *Two chats*); per repo the running item (elapsed, kill time, the newest progress line *with a note*, the outline), staged, queue (six names, why the head waits), red hold; proposed; open questions; `unreviewed reports: N (ids)` (146); ≤1.5 KB. No project: a line each |
| `start_session(project, label?)` | signal `session: <label>` | `planner.md` whole, the project's *Planner habits* (154), `=====`, then `session.md` (paged) once its header names the signal |
| `read(project?, what, name?, section?, part?, weeks?, fields?, records?, match?)` | see below | the text, ≤8 KB a part (`CAP`), cut at a line, `[part 1 of 3; next: read(…, part=2)]` |
| `queue_item(project, repo, name, body, meta?, held?)` | `queue/<repo>/NNN_name.md` or `proposed/` | the receipt: `queued as <id>; <start>`, or a rewrite's `rewritten: … (what changed)` |
| `amend(project, item, text)` | `queue/<repo>/NNN_name.amend[.N].md` (`actions.amend`) | the receipt |
| `signal(project, lines)` | `signals/planner-<stamp>-<n>.signal` (`actions.write_signal`) | the receipt |
| `edit_state(project, file, edits? \| sections? \| bullets? \| append? (+ section?) \| content? (+ shrink?), message?)` | `requests/<YYYYMMDD-HHMM>-mcp<SS><n>/` | the receipt (`committed <sha>`) |
| `answer(project, question, text)` | `questions/<id>.answer.md` | the receipt |
| `park(project, repo, line?, op?, match?)` | add: a line appended to `parked/<repo>.md`; remove / replace: a `park:` signal (144) | the receipt, with what waits |
| `memory_note(project, repo, note, op, body?, description?, edits?)` | `memory-edits/<stamp>-<n>.md`, applied by the daemon (`memory-notes.md`); op `read` writes nothing | the receipt; `read`: the note |
| `note(kind, …)` | below | the receipt, or what was written |

**`queue_item`**: `name` is a slug (`fix_menu`: numbered as the repo's next item,
`nightshift.queue_name`, unless one queued or proposed item already ends in that slug, which
is then rewritten) or `NNN_slug` (written as given; an existing one is rewritten; a taken
number is renumbered by the daemon, its receipt saying so). `meta` is the front-matter
beside `repo`. An item queued while the same name is proposed (or the reverse) is refused.
`warn` (143) adds a `WARNING` for a body asking an executor to write under `~/.claude`
(`memory_note` instead; `amend` too) or a `readonly` one naming `farm-seeds` or remote
workers without `remote: true`.

**`edit_state`**: `file` is a tracked control file, or `state.md`, `paged.md`, `habits.md`
before they are tracked, or with `content` a new top-level `.md` (170: helium-hustle's
`balance-study.md` took a section appended to `paged.md` and moved out); a folder's new file
is refused, and any other kind's refusal names `content` as the way to create one. `edits` (old/new) are first applied to the file on disk: `old`
as whole lines when those occur once, else any piece of the text that occurs once, widened
to the lines around it (`widen`, 143: state.md lines run to 2 KB, and a few words cost the
line typed twice). A piece's `new` replaces it alone (the receipt says so); an empty one
for less than whole lines is refused, showing the line (144: fractals' left a line's tail). None or several writes nothing and returns the error plus the
file's lines around the best match for the missed edit's first old line (`near`, numbered),
so a retry needs no read. The request carries edit blocks (applied by the daemon against
the live copy); text holding a conflict marker, or `content`, goes as a whole file written
before `request.md`. An edit that changes nothing writes nothing.

`sections` (140) moves text without retyping it: in order, `{op, section, to?, body?}` on
`file`'s `## ` sections (`section`: the heading, else the one heading it starts, case,
`*` and a leading `## ` free, 142), `delete`, `replace` (the heading kept, `body` under it) or `move` (appended to
`to`, a tracked file or a new `.md`, created). One request carries it all: the source as
edit blocks (whole when they wouldn't apply the same way), a move's destination whole; the
default message names each op (`state: move *Paged* to paged.md`). A section not found, or
several, refuses with the file's section list, nothing written.

`bullets` (163) drops or rewrites one entry without retyping it: in order, `{op, match,
section?, body?}`, `op` `delete` or `replace` (`body` the new bullet), `match` a phrase in
the first line of one top-level bullet (a column-0 `- `, `* `, `+ ` or `1. ` line; case and
spacing free), `section` a `## ` heading to look under. The bullet goes with every indented
line under it (`planner_read.bullets`). None or several refuses, listing each candidate's
line number and first line. Before it, dropping an entry meant sending it back exactly
(3.2 KB once in helium session 21), so `state.md` only grew inside a session.

`append` (165) adds text after the file's last line, or with `section` (a `## ` heading)
after that section's, with no anchor typed (helium session 22 read 5k tokens of paged.md to
find one): a bullet straight under a bullet, anything else after a blank line
(`planner_edit.append_edits`; the edit's old side is the last lines, widened until unique).
`section` without `append` is refused.

`content` (166) to `state.md`, `paged.md` or `habits.md` that would leave it under half its
size in bytes is refused, naming both sizes and the accepted form, unless `shrink: true`
(`planner_edit.shrink_guard`; helium session 23 sent paged.md a placeholder string as its whole
content, which only the client's own check stopped). `sections` and `bullets` trims are unaffected.

**`read`** `what`:
- control files: `state`, `paged`, `habits` (an unsplit project's `state.md` section when the
  file doesn't exist), `inbox`, `review`, `session`, `remote-diag`; `section` picks a `## `
  (else `### `) heading by its start, case-free. `inbox` comes brief first (163,
  `brief_inbox`: helium session 21 read it whole eight times in one review, 3-4k tokens
  each): title, generated time and top event id, then only *Questions*, *Staging
  questions*, *Red*, *Warnings* and *Unreviewed reports* (bar their standing how-to lines),
  the other sections by name and line count; `section="all"` is the whole file;
- `match` (163), on any read of a file: the one top-level bullet holding the phrase, with
  its sub-bullets, headed `(<file> › <section>, line N)`; with `section`, only there. Held
  by several, the one whose first line has it; else refused, listing them. No bullet holds
  it: the table row(s) that do, under their table's header (165, `table_read`: one vocab row
  cost the whole table, 6k tokens), rows whose first cell has it first, at most 3;
- `report` (`name`: `NNN`, `NNN_name`, `repo/NNN_name`): first its header lines (bar
  `model:` and those saying `none`), title, the sections asking Matt or saying what blocks
  whole (*For Matt*, decisions, defaults, staging questions, blocks, partial: `planner_read.brief`, 154) and the
  rest by name and size; `section` reads one, `"all"` the whole bar a diff review's found /
  fixed / rejected lists and the `Report written to` line (`compact`), `"full"` the file
  as written; `audit`: its notes. A report with no `## ` sections comes as `"all"` at once
  (163: 197's brief said *(none)* over 7 KB). A
  resume's prompt (`.api2.md`) never makes a name ambiguous; a missing report says why
  (`missing; red: <reasons>`, 143);
- `question` (an id or suffix), `picks` (a picker's saved choices, pretty-printed, with
  `repo` and each row's chosen image beside its key, `file` or a many row's `files`, repo-relative: 166),
  `receipt` (a write's path; none: the server's writes of the last 2 h, 142), `stats` (`weeks`, default 4: `conductor stats`' text, `stats.md`);
- `repo` (`name`: `<repo>/<path>`): a tracked text file of a project's code repo, read-only,
  paged and `section`ed like the rest; a markdown file with `## ` sections comes header-first
  as a report does (141; `section`, or `"all"`, for the text), unless it is 4 KB or less
  (`SMALL_DOC`): then whole. A `section` that matches no heading of such a page returns it
  whole when small, else its outline, not a refusal, so a guess costs no extra call (163); `<repo>` or a folder lists its tracked names.
  `fields` (157: `"style, score, status, level, rank"`) reads a JSON file's records instead,
  a header row then one ` | `-joined row each, a missing field `-`; `records` is the dotted
  path to them (`modes`), else the file itself if it is a list, else its one top-level list
  of objects (several: refused, naming the keys). An object of objects reads as keyed rows; a
  field may be dotted (`show.0.keep`). fractal-wallpapers' catalog: 31 parts whole, 2.6 KB
  for those five fields. Refused
  with the reason: a repo not the project's, a path outside it (`..`, `.git`), untracked,
  git-ignored, binary, not UTF-8, or an image (`.png`, `.jpg`, … `.svg`, `.pdf`: the
  planner looks at those itself, over the bridge);
- conductor's own: `planner`, `vocab`, `bridge` (`planner-bridge.md`), `new-project`,
  `planner-notes`, `planner-ideas`, `ledger` (its last 12 lines and what waits in
  `prompts/inbox`), `doc` (`name`: a `docs/` topic; none names them all), `conductor-report`
  (`name`: `139`, a name or its start: header and sections first, as `report`; none: what is
  past the planner's *Last report reviewed* mark, the line every such read ends with).

**`note`** kinds: `backlog` (`backlog/<repo>/<name>.md`, receipt) and, in conductor's own
folder (no receipt): `conductor_prompt` (`prompts/inbox/<YYYYMMDD-HHMMSS>-<project>-<name>.md`;
`project` is the real name, its other characters `_` in the file name: `helium-hustle` →
`helium_hustle`, 163),
`prompt_support` (`prompts/support/<name>`), `planner_note` (a line under *For HANDOFF Open*
in `planner-notes.md`), `reviewed_mark` (its *Last report reviewed* line), `planner_idea` (a
line under *Waiting on evidence* in `planner-ideas.md`).

**Reach.** Projects are the `--control` folders, else the app's remembered list (QSettings
`conductor/conductor-app`, key `controls`), else `*-control` folders beside this repo. Paths
are built from names checked against the project (repos, item names, tracked files); in a
code repo only tracked files are read (`read` `repo`), and nothing is written.

## Registration

The Claude desktop app (`%LOCALAPPDATA%\AnthropicClaude`) reads local MCP servers from
`%APPDATA%\Claude\claude_desktop_config.json`, `mcpServers`, at start:

```json
"conductor": {"command": "C:\\Code\\claude-conductor\\.venv\\Scripts\\python.exe",
              "args": ["-m", "conductor", "mcp"]}
```

The venv's python, not `uv run`: the app's PATH may lack `uv`. The other route, a desktop
extension (`.mcpb`), was not taken.

## The launcher

How the desktop app starts the server, calls sent together, time limits and the traffic log: `mcp-launcher.md`.

## Testing

`tests/mcp_client.py --planner <tool> '<json>' [--control <folder>]` calls a tool as the app
would (through the launcher); `--status [project]` for `status`. `tests/test_planner_mcp.py`
drives each tool against a test control folder, ticking the daemon while the call waits for
its receipt.

`conductor mcp --selftest [--control <folder>]`, after any prompt that touches the server,
calls every tool through the launcher against the sandbox (`conductor-sandbox-control`
beside this checkout), one `ok` / `FAIL` line each, exit 1 on a failure. Its writes stay
harmless: a held probe item (`selftest_probe`) then a `cancel:` of it, a session start; the
other writes check the refusal that names what is there. Then calls sent together:
`reads-at-once` (three reads) and `write+read` (the probe again beside `status`, cancelled
after), each failing if any goes unanswered. The sandbox daemon must be up.
`tests/test_mcp_launcher.py` sends five calls at once, a batch, and calls to a worker that
dies or never answers.
