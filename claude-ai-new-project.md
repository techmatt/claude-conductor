# claude-ai-new-project — starting, parking and resuming a project

**Read `planner.md` first** (its *Start* is a session's start). It is the method for every session and the vocab (rare ops: `planner-vocab.md`). This file adds what only a new, parked or resumed project needs, plus detail on memory, run targets and picks beyond what `planner.md` needs to act. How conductor itself works is in its `README.md` and `docs/`.

## Layout (per project)

Three sibling folders: `C:\Code\<project>-control\` (git; the planner's world, reached by conductor's tools (*Files* in `planner-bridge.md` without them), every path in conductor's `docs/control-folder.md`), the code repos `C:\Code\<repo>\` where executors work, and `C:\Code\<project>-worktrees\`, one git worktree per running item.

## Storage

`C:\Code\gdrive-sync` is a Google Drive sync folder. Every project file has exactly **one home**:

- **git:** source, data, small chosen outputs, and anything hand-made (recordings).
- **Drive:** `C:\Code\gdrive-sync\<project>\<folder>`, for files that are expensive, irreplaceable or private but don't belong in git: full-res generated originals, reference photos, slow or fragile generated media.
- **Nowhere:** anything a command rebuilds cheaply.

A Drive-homed folder appears in the repo's main checkout as a directory junction to its Drive folder, git-ignored in the repo. The repo's `shared` setting in `conductor.toml` links it into every worktree, so there is one copy, not two; Drive's own version history is the backup. The planner asks for access to it only when a task needs it.

A new Drive-homed folder starts with the queue item that creates it. That item also makes the main-checkout junction, its prompt saying so, since the preamble otherwise forbids touching the main checkout. Its `shared` entry goes in that item's `config:`, never sooner (conductor would make an empty real folder there first).

## Starting a new project

1. Matt names the project and its code repos. Nothing is authored before every name is fixed. Recommend naming the main code repo after the project (`C:\Code\<project>`): session start's access request guesses it. Otherwise init prints a `start access:` line: Matt adds it to his saved start preference, or each start costs a refused request and a fallback.
2. The planner gives Matt the one command that creates the control folder, and Matt runs it in `C:\Code\claude-conductor`:
   `uv run conductor init C:\Code\<project>-control --project <project> --repo <name>=C:\Code\<repo> …`
   It writes and commits the control folder (refusing one with files in it), makes a missing code repo with no remote, and prints what it did (`docs/control-folder.md`). Until a repo has a remote, `session.md` says `<repo> has no remote: create its GitHub repo`, and likewise for the control folder (with its `gh repo create … --private` line); relay both. A repo already on GitHub is cloned first, over HTTPS (`gh auth git-credential`; SSH isn't set up), then init. A project starting from another's code: init makes an empty repo, its first item imports the tracked files (`git archive`). Never copy the folder: its junctions point at the old project's Drive.
3. Matt starts conductor before the planner writes anything: only a running daemon handles a write, so an earlier one gets no receipt. The app's **Start daemon** (`conductor app <control>` opens the app on it), `uv run conductor run --detach C:\Code\<project>-control`, or plain `run` in a terminal. Never plain `run` as a Claude Code background command (`docs/restart.md`).
4. Conductor's tools reach the new project once it is in the app (`conductor app <control>`, or the app's Add project…; restart the Claude desktop app if `status` doesn't list it). Repo text files read by `read` `repo`; images go over the bridge: folder access to each repo (and `C:\Code\gdrive-sync` if the project will home files on Drive: *Storage*).
5. The planner's first writes (`edit_state`, one call a file; `queue_item` for each contract item) fill in the stub `state.md` (split from the start: `paged.md`, `habits.md`; rulings go in each repo's `docs/rulings.md`, made by its contract item) and `conductor.toml`, and queue the contract items. **Day one:**
   - `locks`, `max_hours`, `ask_default_minutes`; `open_roots` (the project's Drive folder, for **open X**; also named writable in every preamble unless `write_roots` lists others, `[]` none); `[links]` (name = URL: design doc, boards; first in every `session.md`); `display_name` where the repo name reads badly in a chat title; `[data]` (name = a file or folder outside git the planner reads, a save file on Drive: `read` `data`).
   - Per repo: `shared` untracked folders and `setup` commands its worktrees need (`docs/executors.md`, *Setup*): a folder setup makes is shared only once it exists in the main checkout, and setup must then tolerate a folder or link there; `worktrees` / `stage`. **Cue for `worktrees = false`:** for an existing repo, one names-only listing of its root decides it: a `.venv`, build outputs, per-checkout config or sibling paths mean `worktrees = false` and `stage = false`, and its contract item reports what a worktree would need; switching later is a request. A new repo starts with worktrees on.
   - Each code repo's `CLAUDE.md` standing contract, as a first queued prompt for that repo (below). The item that makes what later ones need (`shared`, `setup`, a run target) carries it as `config:` (`planner.md`), so the queue runs on.

   **Later**, as needed: a `[run.<name>]` target (*Run targets*; a port from the project's block); `[tools.<name>]` (`docs/app.md`, *Project tools*); `prose` globs (`docs/items.md`); `append_only` logs; `regenerate` for generated files items conflict on (`docs/merge-conflicts.md`); `worktree_skip` globs for bulky tracked files (`docs/worktrees.md`); `search_skip` (`docs/read-repo.md`); `background` globs (`docs/progress.md`).

   The contract holds:
   - the report: path and header from conductor's preamble, a ~60-line soft target, findings, decisions and surprises only, tests mentioned only for an unfixed red, and the `Report written to <path>` sign-off;
   - "commit to the branch you are on";
   - a `docs/rulings.md` (the project's standing rulings, the planner's; the preamble names it);
   - local 12-hour clock times;
   - steps over ~30 seconds backgrounded, with a completion waiter on the real process, never on a launcher wrapper;
   - LF line endings (`.gitattributes` `* text=auto eol=lf`);
   - operational facts learned while working promoted into the repo's README, never left only in a report;
   - optionally, a short *What failure looks like* section: what breaking looks like in this repo, paths a review skips, a cap on nits; every full item's diff review reads it (`docs/preambles.md`);
   - a *Warning checks* section: offer Matt checks for the project's domain (a game: balance, game length, dominant picks; data: row counts, drift; a web app: perf, accessibility; any: docs gone stale, security), each tripping as a `<kind>: <text>` part of the report's `warnings:` line; a check with a script also goes in the repo's `warning_checks` (`docs/warnings.md`). Warnings are surfaced, never gated.

   From then on, work flows through the queue; each session starts with **start a new <project> session**.

## Park / resume a project

Parking puts a project away whole (to free the box, or to move its folders), with nothing left running or half-done.

1. Nothing is in flight. No item is running, staged or merging, and no question is open. Cancel or let finish what's queued; anything still queued stays queued and runs on resume.
2. **Closeout** (its `message` starts `closeout:`) **while the daemon still runs**: only it applies requests. It also pushes the control folder and every `push = true` repo; wait for `closeout_push` in the inbox (`section="all"`) before step 4.
3. `run: <target> stop` for every run target that is up.
4. `stop: daemon` (**stop conductor**).
5. Matt clears what's left in `C:\Code\<project>-worktrees\`. A worktree's git link is an absolute path, so a worktree can't move with the folders. A kept red worktree gives its branch `conductor/<NNN_name>` to the repo, so deleting the folder loses no commit. A leftover that conductor couldn't remove (a dev server held it) goes too. Delete the folder, then run `git worktree prune` in the repo (`docs/worktrees.md`).
6. In the app, **Remove project**. This only forgets the folder; nothing on disk changes.

The control folder and the code repos may then move, as a set, keeping their relative layout: `conductor.toml` names the repos and `worktree_root` by relative path. To resume: move them back (or keep the same layout elsewhere), start the daemon (`uv run conductor run <control folder>` in `C:\Code\claude-conductor`, or the app's Start), **Add project…** in the app, then **start a new <project> session**.

A repo that changes name or folder alone (not the set) is one command with the daemon stopped and nothing of it queued or running: `uv run conductor rename-repo <old> <new> [--path <new folder>] --control <control folder>` (**rename repo**, `planner-vocab.md`; `docs/rename-repo.md`).

**park project** runs steps 1–4 itself, then tells Matt which worktree folders are left to clear and to use **Remove project**. **resume project** tells Matt to start the daemon and **Add project…**, then does **start a new <project> session**.

## Memory

The memory line (*Now*'s first line, the app header, `conductor status`) reads `memory 29.4 of 36.6 GiB committed (80%), 10.9 GiB free · biggest <repo>/<NNN> 2.1 GiB · ok`; "committed" (RAM plus page file) is what runs out on Windows. Thresholds are `conductor.toml` `[defaults]` keys and change by request; what each level does, `reaped` and `daemon_died` are in `docs/memory.md`. Item budgets: `memory_budget_gb`.

## Run targets

A project's runnable thing (a dev server, the game) is a `[run.<name>]` table in `conductor.toml` (`docs/run-targets.md`), set by request with the command and URL the repo's README gives. A target whose URL is on another host (a deploy to its site), or that has no `url` (a one-shot command), is a **job**: Run runs the command once and opens the URL, if any, only when it succeeds, a failure is `run_failed`. **Ports:** every port a target, tool or `[remote]` names lies in the project's block of 20 from `conductor init` (`docs/control-folder.md`, *Port blocks*). `run: X stop` is also how to free files a dev server holds before an item that moves them. Matt has the app's **Run X** / **Stop X** buttons and never types the commands. A local tool Matt looks at (a card viewer) is a `[tools.<name>]` table instead (`docs/app.md`, *Project tools*): an entry in the app header's **Tools** menu, signal `tool: X`, stopped with the daemon.

## Picks

When work produces candidates (art variants, layouts), Matt picks in his browser, one row per thing, nothing chosen at first (or, in a `kind: many` row, keeps or drops each option), then **Save**. A project making picker images gets a `shared` folder for them in `conductor.toml` before its first picker prompt, so they are never committed build output. A prompt saying picker, candidates or alternatives brings the manifest schema in the preamble: never repeat it. A later round is named `<name>_r<N>`: once it is saved, conductor retires the earlier round (never an executor): its picked images stay in place, the rest moves to the repo's `_to_delete/` and is deleted after 7 days. An item built on the choices takes `needs_pick: <name>` (or a list, `[a, b]`, for several rounds, a retired one included: the later round's row wins): it waits for every save and its prompt gets them, in that order. The inbox's **Picks** lists every picker still waiting for Matt; Matt can also open one from the app's **Pick…**. A refused manifest (`invalid`, `pick_failed`) gets reported with its reason. Mechanics: `docs/picks.md`.
