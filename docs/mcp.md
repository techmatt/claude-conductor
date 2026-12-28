# The planner's MCP server

`conductor mcp` (`src/conductor/planner_mcp.py`, reads in `planner_read.py`, `edit_state`'s
text work in `planner_edit.py`) is a stdio MCP
server named `conductor` that a claude.ai planner chat linked to this machine calls through
the Claude desktop app (as `mcp__remote-devices__conductor__<tool>`). It replaces the file
bridge's stage / commit / receipt round with typed calls that return their result. The bridge (`planner-bridge.md`) is the exception: images, or a note saying why.

## The rule for every write

A tool that changes something writes the very file the planner wrote over the bridge (a
signal, request, queue or proposed item, amendment, answer file, parked line),
`by: planner`, as `.tmp` then renamed, LF endings, local-time stamps; then waits up to 30s
(`RECEIPT_SECONDS`) for its receipt (`receipts.md`) and returns it, lean: `accepted: <result>`
(and `WARNING: …`), `pending (<write>): <what holds it>` or `REFUSED: <reason>` (ending with
the accepted form), then up to four event lines (once accepted, each cut at 120 characters:
the planner wrote that text). A rewritable file (queue, proposed, parked) waits for a receipt whose `written_ms` is at least the write's. No receipt in time:
it says so and names `read(what="receipt")` for later. The daemon tells its writes apart
(*Attribution*). `read(what="receipt", name=…)` takes the path as the unnamed listing
prints it (`requests/<stamp>`), the receipt's own path or a failed request's `.failed`
folder; with no receipt it says `failed: <reason>` for a request the daemon refused, or
`written, no receipt yet` for a mark not taken. A request whose handling raised still
gets its receipt.

Every write tool but `start_session` and `note` takes `session`, the chat's own session
number; a closed or superseded session's write is refused (`stale-sessions.md`).

## Attribution

Before each write lands the server writes a mark, `receipts/.mcp/<the write's path, / as ~>`
(`daemon_receipts.mark`; for a signal or amendment, just before its rename). The daemon's
`EventLog.before_append` hook adds `via: mcp` to every event of a marked write: one whose
paths hold it, every event of a marked signal file or request (`_receipt` context), and an
item renumbered from the marked name. The write's receipt says `via: "mcp"` and takes the
mark away; a mark no receipt took is pruned with the receipts (3 days). Proposed and
parked writes, which log no event of their own, log `planner_write` (`what`, the path)
when marked, so they show too. A bridge write is one without `via`; `conductor stats`
counts both per session (`stats.md`).

**A daemon that takes no writes** (no `daemon.json` process, or a stale heartbeat:
`state.daemon_info`) refuses every project write before anything is written:
`<project>'s daemon is DOWN: it is stopped. Start it: … Nothing was written.` Reads and
`status` still answer.

## The tools

| tool | writes / reads | returns |
|---|---|---|
| `status(project?)` | `state.scan`, `daemon.json`, `events.db` | the planner writes since the newest session start (count; lines only for the bridge's, the newest 4: *Two chats*); per repo the running item (elapsed, kill time, the newest progress line *with a note*, the outline), staged, queue (six names, why the head waits), red hold; proposed; open questions; `unreviewed reports: N (ids)`; ≤1.5 KB. No project: a line each |
| `start_session(project, label?, override?)` | signal `session: <label>`; refused over an open session (`stale-sessions.md`) | `planner.md` whole, the project's *Planner habits*, `=====`, then `session.md` (paged) once its header names the signal. `project="conductor"` (a chat on conductor itself): no signal; `planner.md`, the conductor reports past the mark, the ledger, `planner-notes.md`, HANDOFF *Open* |
| `read(project?, what, name?, section?, part?, weeks?, fields?, records?, match?)` | see below | the text, ≤8 KB a part (`CAP`), cut at a line, `[part 1 of 3; next: read(…, part=2)]`; past the last, the count |
| `queue_item(project, repo, name, body?, meta?, held?)` | `queue/<repo>/NNN_name.md` or `proposed/` | the receipt: `queued as <id>; <start>`, or a rewrite's `rewritten: … (what changed)`; `meta.images` naming a picture not in `images/` is refused (`images.md`) |
| `amend(project, item, text, answers?, images?, needs_pick?)` | `queue/<repo>/NNN_name.amend[.N].md` (`actions.amend`) | the receipt; `images` as `queue_item`'s; `needs_pick`: `picks-after.md` |
| `signal(project, lines)` | `signals/planner-<stamp>-<n>.signal` (`actions.write_signal`) | the receipt; for a `review:` line, `review.md` (part 1) after it |
| `edit_state(project, file, sections? + bullets? + edits? + append? (+ section?) \| content? (+ shrink?) \| delete?, message?)` | `requests/<YYYYMMDD-HHMM>-mcp<SS><n>/` | the receipt (`committed <sha>`) |
| `answer(project, question, text)` | `questions/<id>.answer.md` | the receipt |
| `park(project, repo, line?, op?, match?)` | add: a line appended to `parked/<repo>.md`; remove / replace: a `park:` signal | the receipt, with what waits |
| `memory_note(project, repo, note, op, body?, description?, edits?)` | `memory-edits/<stamp>-<n>.md`, applied by the daemon (`memory-notes.md`); op `read` writes nothing | the receipt; `read`: the note |
| `note(kind, …)` | below | the receipt, or what was written |

**`queue_item`**: `name` is a slug (`fix_menu`: numbered as the repo's next item,
`nightshift.queue_name`, unless one queued or proposed item already ends in that slug, which
is then rewritten) or `NNN_slug` (written as given; an existing one is rewritten; a taken
number is renumbered by the daemon, its receipt saying so). `meta` is the front-matter
beside `repo`. Without `body` (or an empty one), only `meta`'s keys
change (null drops), on a waiting item; a refused one writes nothing (`items.md`). No name is both queued and held.
`warn` adds a `WARNING` for a body asking an executor to write under `~/.claude`
(`memory_note` instead; `amend` too) or one with `remote: false` naming
`farm-seeds` or remote workers.

**`edit_state`** (several kinds in one call: `edit-state-mixed.md`): `file` is a tracked control file, or `state.md`, `paged.md`, `habits.md`
before they are tracked, or with `content` a new top-level `.md`; a folder's new file
is refused, and any other kind's refusal names `content` as the way to create one. `edits` (old/new) are first applied to the file on disk: `old`
as whole lines when those occur once, else a piece found once, widened to its lines (`widen`). A piece's `new` replaces it alone (the receipt says so); an empty one
for less than whole lines is refused, showing the line, unless the edit has `cut: true`. None or several writes nothing and returns the error plus the
file's lines around the best match for the missed edit's first old line (`near`, numbered),
so a retry needs no read. The request carries edit blocks (applied by the daemon against
the live copy); text holding a conflict marker, or `content`, goes as a whole file written
before `request.md`. An edit that changes nothing writes nothing.

`sections` moves text without retyping it: in order, `{op, section, to?, body?}` on
`file`'s `## ` sections (`section`: the heading, else the one heading it starts, case,
`*` and a leading `## ` free), `delete`, `replace` (the heading kept, `body` under it) or `move` (appended to
`to`, a tracked file or a new `.md`, created). One request carries it all: the source as
edit blocks (whole when they wouldn't apply the same way), a move's destination whole; the
default message names each op (`state: move *Paged* to paged.md`). A section not found, or
several, refuses with the file's section list, nothing written.

`bullets` drops or rewrites one entry without retyping it: in order, `{op, match,
section?, body?}`, `op` `delete` or `replace` (`body` the new bullet), `match` a phrase in
the first line of one top-level bullet (a column-0 `- `, `* `, `+ ` or `1. ` line; case and
spacing free), `section` a `## ` heading to look under. The bullet goes with every indented
line under it (`planner_read.bullets`). Of several, the one whose bold lead (`- **…**`, its
closing punctuation dropped) equals the phrase, failing that the one whose lead starts with
it (`by_lead`). None or several still left refuses, listing each candidate's
line number and first line.

`append` adds text after the file's last line, or with `section` (a `## ` heading)
after that section's, with no anchor typed: a bullet straight under a bullet, anything else after a blank line
(`planner_edit.append_edits`; the edit's old side is the last lines, widened until unique).
`section` without `append` is refused.

`content` to `state.md`, `paged.md` or `habits.md` that would leave it under half its
size in bytes is refused, naming both sizes and the accepted form, unless `shrink: true`
(`planner_edit.shrink_guard`). `sections` and `bullets` trims are unaffected.

`delete: true` removes a tracked top-level `.md` (a request with `delete:`, `requests.md`,
*Deletes*); `state.md`, `paged.md`, `habits.md` and `conductor.toml` are refused.

**`read`** `what`:
- control files: `state`, `paged`, `habits` (an unsplit project's `state.md` section when the
  file doesn't exist), `inbox`, `review`, `session`, `remote-diag`; `section` picks a `## `
  (else `### `) heading by its start, case-free. `inbox` comes brief first
  (`brief_inbox`): title, generated time and top event id, then only *Questions*, *Staging
  questions*, *Held items*, *Red*, *Warnings* and *Unreviewed reports* (no how-to lines),
  the others by name and line count; `section="all"` is the whole file;
- `match`, on any read of a file: the one top-level bullet holding the phrase, with
  its sub-bullets, headed `(<file> › <section>, line N)`; with `section`, only there. Held
  by several, the one whose bold lead is it (or, failing that, starts with it: `by_lead`, as
  `bullets`), then the one whose first line has it; else all whole if 3 or fewer (`several`), else refused, listing them. No bullet holds
  it: the table row(s) that do, under their table's header (`table_read`), rows whose first cell has it first, at most 3; no row
  either: its paragraph, or the block around the match in a long one (`read-items.md`), else `'<phrase>' is nowhere in <file>`;
- `progress` (an item's last 10 notes whole), `item` (an item's front-matter, prompt,
  amendments and staging questions), `file` (a tracked control file): `read-items.md`;
- `data` (a `[data]` file or folder outside git): `read-repo.md`, *Declared data*;
- `report` (`name`: `NNN`, `NNN_name`, `repo/NNN_name`): first its header lines (bar
  `model:` and those saying `none`), its `cost:` line (`reports.md`), title, the sections asking Matt or saying what blocks
  whole (*For Matt*, decisions, defaults, questions, deferred, blocks, partial, red, *About conductor*: `planner_read.brief`; `review: all`
  gives a long report so; `review` parts are 24 KB) and the
  rest by name and size; `section` reads one, `"all"` the whole bar a diff review's found /
  fixed / rejected lists and the `Report written to` line (`compact`), `"full"` the file
  as written; `audit`: its notes. A report with no `## ` sections comes as `"all"` at once. A
  resume's prompt (`.api2.md`) never makes a name ambiguous; a missing report says why
  (`missing; red: <reasons>`);
- `question` (an id or suffix), `picks` (a picker's saved choices, a line a row, with its
  `on_pick` output; `fields="files"`, `section="json"`) and `kept` (an item's kept files): `read-picks.md`,
  `receipt` (a write's path; none: the server's writes of the last 2 h), `stats` (`weeks`, default 4: `conductor stats`' text, `stats.md`);
- `repo` (`name`: `<repo>/<path>`): a code repo's tracked text file; read bare past 4 KB: its outline;
  a folder lists its names; `section="search"` + `match`: every line holding it, `path:line`;
  JSON by `fields`, `match`, `records` (`read-repo.md`);
- conductor's own: `planner`, `vocab`, `bridge` (`planner-bridge.md`), `new-project`,
  `planner-notes`, `planner-ideas`, `ledger` (its tail, what waits in
  `prompts/inbox`), `doc` (`name`: a `docs/` topic, outlined as `repo`; none: a list), `conductor-report`
  (`name`: `139`, a name or its start: header and sections first, as `report`; none: what is
  past the planner's *Last report reviewed* mark, the line every such read ends with),
  `handoff` (conductor's `HANDOFF.md`: *Open*; `section` a heading, `all` its outline).

**`note`** kinds, all in conductor's own folder (no receipt): `conductor_prompt` (`prompts/inbox/<YYYYMMDD-HHMMSS>-<project>-<name>.md`;
`project` is the real name, its other characters `_` in the file name: `helium-hustle` →
`helium_hustle`),
`prompt_support` (`prompts/support/<name>`), `planner_note` (a line under *For HANDOFF Open*
in `planner-notes.md`), `reviewed_mark` (its *Last report reviewed* line), `planner_idea` (a
line under *Waiting on evidence* in `planner-ideas.md`).

**Reach.** Projects are the `--control` folders, else the app's remembered list (QSettings
`conductor/conductor-app`, key `controls`), else `*-control` folders beside this repo. Paths
are built from names checked against the project (repos, item names, tracked files); in a
code repo only tracked files are read (`read` `repo`), outside git only `[data]`, and nothing is written.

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
