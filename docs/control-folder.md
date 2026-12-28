# The control folder

## Control folder layout

```
conductor.toml                 tracked — project, repos, locks, defaults
state.md, other docs           tracked — changed only through requests; a split project
                               also has paged.md and habits.md (the digest reads
                               habits.md, else state.md's *Planner habits*)
.gitignore, .gitattributes     tracked — must ignore every runtime path below
queue/<repo>/NNN_name.md       approved work, run in NNN order
queue/<repo>/NNN_name.amend.md an amendment to that item (`.amend.<anything>.md` too); never an item
proposed/NNN_name.md           awaiting approval (shown in status/inbox, never run)
running/<repo>/NNN_name.md     the item while it runs or waits to merge, plus NNN_name.run.json
running/<repo>/NNN_name.stage.json   a staged queue head (the item itself stays in queue/)
done/<repo>/NNN_name.md        finished items, plus their .run.json
reports/<repo>__NNN_name.md    the executor's report
reports/<repo>__NNN_name.log   raw executor output (stream-json; .log.gz once finished, as are
                               .stage.log and .merge.log, logs.md); also .stderr.log, .prompt.md,
                               .mcp.json, .settings.json, .setup.log, and .stage / .merge
                               .log, .prompt.md, .stderr.log for a stage or merge executor;
                               .audit.md (audit notes); .original.md (resume.md);
                               .amend.md (each amendment delivered, with times); .steps.md
                               (logs.md); .regen.log (merge-conflicts.md); the prompts of a
                               resume: .apiN.md, .retryN.md (api-retry.md), .continueN.md (restart.md)
requests/<stamp>/              planner → conductor: request.md (+ replacement files, or edits)
signals/                       planner/app → conductor: the verbs in signals.md
receipts/                      conductor → planner: what became of each write (see receipts.md)
memory-edits/<stamp>.md        planner → daemon: executor memory-note requests (memory-notes.md); ignores itself
parked/<repo>[.done].md        parked edits for the next serial item (parked.md); ignores itself
questions/                     executor asks: <id>.md, .answer.md, .result.json, .away
picks/                         Matt's saved picker choices: <name>.choices.json (see picks.md);
                               <name>.on_pick.txt (read-picks.md)
images/                        Matt's pictures for prompts (images.md); ignores itself
inbox.md                       generated digest since the read mark
session.md                     the start digest the last `session:` wrote (see inbox.md)
review.md                      the review bundle the last `review:` wrote (see inbox.md)
remote-diag.md                 remote workers' diagnostics, with `[remote]` (remote-diag.md)
events.db                      append-only event log (SQLite, WAL)
.conductor/                    the daemon's own state: lock, heartbeat, journals (see runtime.md)
```

A run record's `phase` is `setup`, `exec`, `merge` or `concluding`. Run and stage
records carry `setup` (state `running | ok | failed | killed`, commands, spec, result,
log, pid, create_time, started, finished, error); a stage record stays `phase: staging`
with `pid: null` until its staging executor spawns. A run record from a staged resume
carries `resume` (old, new, landed).

Conductor creates the runtime folders on start and logs a `warning` event if any of
them is not git-ignored (`not git-ignored in the control folder: ['review.md']`) until
a request adds it. `conductor init` (below) writes all of this. A suitable `.gitignore`:

```
queue/
proposed/
running/
done/
reports/
questions/
picks/
requests/
signals/
receipts/
inbox.md
session.md
review.md
remote-diag.md
events.db*
.conductor/
```

## conductor.toml

```toml
project = "sandbox"
display_name = "Sandbox"      # session.md's "<display name> session N" (inbox.md); default: project capitalised
locks = ["shared"]            # named locks items may take; must not clash with repo names
worktree_root = "../conductor-sandbox-worktrees"   # default ../<project>-worktrees
open_roots = ["C:/Code/gdrive-sync/sandbox"]  # more folders `open:` may act in (see open.md)
write_roots = ["C:/Code/gdrive-sync/sandbox"] # folders outside the repos items may write, named in every
                              # non-readonly preamble (preambles.md); default: open_roots; [] names none
ports = "5200-5219"           # this project's port block (Port blocks, below); init writes the next free one

[defaults]
max_hours = 2                 # night-shift size of an item setting none
backstop_hours = 8            # kill of an item with no max_hours
poll_seconds = 2              # daemon loop interval
ask_default_minutes = 10      # an unanswered non-blocking ask returns its default after this
design_grace_minutes = 10     # an item with an open design question holds its finish this long for the answer; 0 = off (questions.md)
planner_active_minutes = 5    # ... only if the planner read or wrote within this
stage_minutes = 30            # a stage running longer is killed and discarded
setup_minutes = 10            # per setup command
merge_minutes = 10            # a merge executor resolving prose is killed after this
foreground_seconds = 60       # a foreground shell call is backgrounded after this; 0 = off (progress.md)
toasts = true                 # Windows desktop notifications (inbox.md, Toasts)
doc_budget_kb = 15            # a repo doc past this is **due** in session.md (inbox.md)
state_budget_kb = 15          # state.md past this: request receipt warning, **due** trim or split state (receipts.md)
paged_budget_kb = 15          # paged.md past this: receipt warning, **due** trim paged (receipts.md)
habits_budget_kb = 6          # habits.md past this: receipt warning, **due** trim habits (receipts.md)
auto_retros = true            # queue a due workflow retro unasked (retros.md)
emergency_response = true     # an item-level red first gets an emergency response (emergency.md)
emergency_minutes = 45        # its time cap
to_delete_days = 7            # a retired picker's moved files in _to_delete/<date>/ are purged past this (picks-after.md)
api_retry_minutes = [2, 10, 30]  # an API failure resumes the session after each wait; [] = red at once (api-retry.md)
api_retry_night_minutes = 90     # the last of them at least this long in the night shift's hours
memory_sample_seconds = 30    # memory sample and heartbeat interval; 0 = off (memory.md)
memory_keep_hours = 24        # samples kept in .conductor/memory.jsonl
memory_pressure_percent = 90  # pressure: commit at or over this % of its limit (0 = off) ...
memory_pressure_free_gb = 3   # ... or free RAM at or under this (0 = off)
memory_critical_percent = 95  # critical: the same, further on
memory_critical_free_gb = 1.5
memory_calm_seconds = 300     # a level falls only once the box is clear this long (rises at once)
memory_budget_gb = 0          # each item's memory budget (front-matter `memory_gb` overrides); 0 = none (memory.md, *Budget*)
load_warn_free_threads = 2    # load_high: under this many hardware threads free ...
load_warn_seconds = 180       # ... for this long (see memory.md)
load_tell_minutes = 15        # how often a stretch logs again; an item causing it is messaged once a stretch, never twice in this
# night shift keys: night-shift.md; [run.<name>]: run-targets.md; [tools.<name>]: app.md; [remote]: remote-workers.md
# an unknown [defaults] key, a non-number where a number goes, or a non-boolean flag
# (`toasts = "false"`) is a ConfigError naming it, as in every other table

[links]                       # name = URL; session.md lists them first, above everything else
"design doc" = "https://claude.ai/artifact/…"

[data]                        # name = a file or folder outside git the planner may read (read-repo.md)
save = "C:/Code/gdrive-sync/sandbox/save"

[repos]                       # name = path; relative paths resolve from the control folder
sandbox = "../conductor-sandbox"

[repos.app]                   # or a table, for anything beyond the defaults
path = "../app"
worktrees = true              # false: run in the main checkout, one item at a time (phase 1)
stage = true                  # stage the queue head while the repo is busy (needs worktrees)
main = "main"                 # the branch items are cut from and merged into
push = true                   # the default: push main to the remote after each merge; false: digests flag it (push.md)
shared = ["data", ".venv"]    # untracked folders linked into every worktree (junctions)
setup = ["uv sync"]           # shell commands run in a new worktree before launch
prose = ["CLAUDE.md", "README.md", "docs/**/*.md"]   # the default: exempt from `paths`, merged textually
append_only = ["experiments/history.md"]            # logs only appended to: merged by union on landing (default none; worktrees.md)
background = ["npm test*", "*playwright test*"]       # shell commands executors always background (default none; progress.md)
doc_budget_exempt = ["docs/cards.md"]                 # docs never listed as trim due (inbox.md)
warning_checks = ["uv run python tools/design_check.py"]  # commands every executor runs for its `warnings:` line (warnings.md)
worktree_skip = ["experiments/results/**/*.png"]  # tracked files new worktrees leave out (sparse; default none; worktrees.md)
search_skip = ["content/prose*.md"]  # generated copies `read` `repo`'s folder search leaves out (default none; read-repo.md)
regenerate = { files = ["src/tests/golden.rs"], command = "python scripts/set_golden.py", test = "cargo test" }
                              # generated files: a rebase conflicting only there regenerates and lands (minutes = 30; worktrees.md)
rebuildable = ["target", "node_modules"]  # the default: ignored folders a reviewed kept worktree loses ([] off; retention.md)
results = "experiments/results"  # the default: committed working papers; under out/ or git-ignored: out/keep/<item>/ (preambles.md)
images = "references/feedback"   # the default: where an item's `images:` land in its worktree (images.md)

[executor]                    # optional
command = ["claude"]          # the executable (resolved on PATH)
args = []                     # extra arguments, e.g. ["--model", "opus"]
```

Repo names may not contain `__` or slashes (report names are `<repo>__<item>.md`).
`worktree_root` must lie outside the control folder and every repo; worktrees live at
`<worktree_root>/<repo>/<NNN_name>`. Unknown keys in a repo table are an error.
A request that changes `conductor.toml` is loaded before it applies (`config.parse`): one
that would not load fails (`request_failed`, "the new conductor.toml would not load: …;
nothing was applied") and nothing is committed. One that loads is applied and reloaded.

## Port blocks

Each control folder owns a block of 20 local ports, `ports = "5260-5279"` (blocks from 5200
up, aligned: 5200-5219, 5220-5239, …), and every port the project names lies in it: run
targets' and tools' `url`/`ready` ports on this machine, a command's `--port N`, and
`[remote] port` (its default 8770 when left out, so a `[remote]` sets one). Convention: the
block's first ports for run targets and tools, its last for `[remote]`. A script with a fixed
port gets its block's one from the command (`npm run cards -- --port 5260 --strictPort`).

One registry on the machine, `~/.conductor/ports.json` (`portblocks.py`), records which
control folder holds which block; every load of a `conductor.toml` checks against it and
records its own. An entry counts only while that folder's `conductor.toml` still declares the
block, so a deleted project or a moved block frees it with nothing to clean up. Refused, with
the error naming both sides: a port outside the block ("tools.cards names port 5180, outside
this project's block 5320-5339"), a port in another project's block ("… in aicomplete's block
5260-5279 (C:/Code/aicomplete-control)"), a block another project holds, and a port with no
block set (the error gives the next free one). `$CONDUCTOR_PORTS` names another registry file;
`off` turns the check off (the test suite does, `conftest.py`).

Blocks: sandbox 5200, corelight 5220, wordwarriors 5240, aicomplete 5260, fractals
5280, workbench 5300, helium-hustle 5320. Executors' `CONDUCTOR_PORT` comes from the OS's
ephemeral range (49152 up on Windows), above every block.

## conductor init

```
conductor init C:\Code\<project>-control --project <project> --repo app=C:\Code\app [--repo …]
```

creates the folder: `conductor.toml` (the project; `ports`, the next free port block,
claimed in the registry and named in a printed line; per repo a `[repos.<name>]` table, its
path (relative, `../app`, beside it), `push = true`; `max_hours = 2`,
`ask_default_minutes = 10`), a stub `state.md` (every section `planner.md` expects, in
order; *Maintenance* `never` per template and repo; already split: no *Paged* or
*Planner habits*), `paged.md` and `habits.md` (a title line each), `.gitignore`,
`.gitattributes`, the runtime and queue folders; then `git init -b main` and a first
commit. A non-empty folder is refused (an empty one, made to grant access, is fine).

Each repo first (`scaffold.prepare_repo`, printed): missing or not a repo of its own:
`git init -b main`, an empty commit, no remote; no commits: one on `main`; on another
branch, no `main`: `main = "<branch>"`. Until a repo has a remote, `session.md` (under
`Repos:`) and the app's repo header say `<repo> has no remote: create its GitHub repo`.
Init, and `session.md` until it has one, name the control folder's own missing
remote with the command for a private one (`git.CONTROL_NO_REMOTE`).
When the repos aren't just `C:\Code\<project>`, init's last line is `start access: …`, the
line Matt's saved start preference needs for `planner.md` *Start* step 2 (also
`rename-repo`).

## Control-folder guard

Snapshot, drift, tamper, index races: `guard.md`.

## Requests

The only way a tracked control file changes: the planner's `requests/<stamp>/` folders, how
they apply, wait, fail and are ordered, and edit blocks are in `requests.md`.
