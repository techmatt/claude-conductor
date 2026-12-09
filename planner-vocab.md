# planner vocab — the rare ops

The rest of `planner.md`'s **Vocab**: read only when Matt uses one of these phrases (or **remind me the vocab**); a normal session never needs it. `planner.md`'s rules and its note on item names apply here too; the everyday signals (`open:`, `run:`, `notify:`, `tell:`, `ack:`) are its *Simple actions*, never looked up here.

| Phrase | What the planner does |
|---|---|
| **backlog X** | Only on Matt's word: his prompt by `note(kind="backlog")` (queue front-matter, no number); drawn when that queue empties. |
| **show backlog** | The inbox's *Night shift*. |
| **watch now** | Signal `watch: now` (refused while one is live). |
| **autopilot off / night / on** | Signal `autopilot: off\|night\|always`: whether the night shift may start work itself (draws, watches); the app's header shows it. |
| **fill until T** | Queues enough useful work to run until T (due maintenance, then backlog, then anything agreed with Matt), the last item finishing by T; says what it chose. |
| **stop conductor** | Signal `stop: daemon`; executors are adopted on restart (`restart: daemon`: in place). |
| **show events** [since X / for Y] | Stages `events.db` and queries it. "since checkpoint N": event id ≥ N; plain "since checkpoint": the latest. Kinds: `docs/events.md`. |
| **postmortem Y** | Y's events, prompt, report: what went wrong. |
| **reorder R: X Y** | Only when Matt asks. Signal `reorder: <repo or proposed> X Y` (only the items that swap, listed in their **new** order; the current order is a no-op): numbers swap, each renamed item is a new id. Fix old names in `state.md`. |
| **test cleanup R** / **claude.md cleanup R** / **disk space cleanup R** | Queues `template: test_cleanup` / `claude_md_cleanup` / `disk_cleanup` (body: Matt's extras). |
| **process all** / **review all** | `read` `inbox` (brief) for what is due, once; signal `review: all`; `read` `review` once its header names that signal (an older one: read again, once). **process X** for each report in order, then conductor's past the marker (what each changes here, *Deferred* calls ruled as for a cleanup); then `note(kind="reviewed_mark")`. |
| **defaults all** [except …] | Every open question but the exceptions takes its default: those needing work → one follow-up item, the rest → `state.md` rulings; flags any Matt should really look at. |
| **ultracode X** | Queued: rewrites its front-matter. Running: offers the rest as a new item with `ultracode: true`. |
| **retry X** [on opus / fable] | Signal `retry: <repo>/<NNN_name>` [`model: opus`]: a finished red item's kept session resumes in its kept worktree (on that model), then finishes and merges as usual, releasing its red's hold (`docs/api-retry.md`). For an `API error` red once the API is back (outages retry by themselves first; a usage limit waits for its reset if it fits). **ask X on opus**: the resume item with `model: opus`. |
| **unpark R: …** / **replace parked R: … with …** | `park` with `op: remove` / `replace`, `match` a piece of the one waiting line (`line` the new one); the receipt lists what still waits. |
| **land X** | Signal `land: <repo>/<NNN_name>`: a finished red item's kept branch lands on `main` as one commit, releasing its hold and `done` parked edits. After its report is read with Matt. |
| **content cleanup R** [extras] | Queues `template: content_cleanup` (body: Matt's extras); never a maintenance default. |
| **post-audit X** [extras] | Queues `resume: <repo>/<NNN_name>`, `template: self_audit` (body: extras): X's session audits its own run, fixes the obvious in place and lands it (serial, waits behind a red hold), noting the rest for the next cleanup; its **About conductor** goes to `planner-notes.md`. |
| **art round X: ids** | Writes the candidate item: `art:alts` for those ids, a picker manifest under a new name, ending at `pick:`. |
| **review cards** / **tool X** | Signal `tool: <name>`: starts that `[tools.<name>]` if needed and opens it (`tool: <name> stop` stops it; `docs/app.md`, *Project tools*). |
| **test workers** | `[remote]` only: Matt presses **Test workers** on the app's Workers tab (a browser joined), or a Claude Code session runs `conductor remote test <control>`; per-worker results in `remote-diag.md` *Worker test* (`docs/remote-status.md`). |
| **use remote workers** | `[remote]` only: default under `default = true` (`remote: false` opts out), else `remote: true`; seeded batches via `farm-seeds` (`--at <commit>`, `--native-only`, `--shard-seeds N`: `docs/farm-seeds.md`). Case farms: `range = "cases"`; `build_inputs` globs: unrelated commits keep the bundle. |
| **cleanup R** | With unused notes, queues `template: cleanup`, `ultracode: true` (body: Matt's extras, rulings on its notes); with none (it would hold its queue), says so. |
| **general cleanup R** | Queues `template: general_cleanup`, `ultracode: true`; it takes every unused note. |
| **bug hunt R** [Nh] [focus] [notes only] | Queues `template: bug_hunt`, `ultracode: true`, `max_hours` N + 1 (default N = 3; a cap: it stops on yield), focus as body; "notes only" adds `readonly: true`. Scope: recent changes since the last hunt. |
| **full bug hunt R** [Nh] … | The same, body led by "Full bug hunt: every lens.": each lens gets one real round, then stop on yield. |
| **trim state** | One `edit_state` rewriting `state.md` to the wavefront (plan, status, queue, next, Matt's items, maintenance, pending fixes), dropping histories and what the repo's docs hold. |
| **fold state** | One `edit_state` `bullets` folding each line the receipt names into one line as it now stands, its sub-bullets gone. |
| **trim habits** | The next workflow retro or post-audit prunes `habits.md` to 15; none due: offer **post-audit X**. |
| **doc trim** | The digest's **due** doc trim: offer an item trimming that doc under its budget. |
| **split state** | Once per project: one `edit_state` on `state.md` with `sections` moving *Planner habits* to `habits.md` and *Paged* to `paged.md`, plus a parked edit or item per repo writing its rulings to `docs/rulings.md`, then `sections` deleting *Standing rulings* once it lands. |
| **memory?** / **how's the box?** | The memory line; under pressure, the latest `memory` event's biggest. |
| **notes used X, Y** / **R** | Signal `audit_used: <repo>/<NNN_name>, …` / `audit_used: <repo>/all`: notes an item already handled. |
| **mark reviewed X** | Signal `reviewed:` without processing (refused if X hasn't finished). |
| **push R** | Signal `push: <repo>` (retry; `push: control` for the control folder). |
| **park project** / **resume project** | *Park / resume* in `claude-ai-new-project.md`. |
| **rename repo R to S** [at P] | Only when nothing of R is queued, staged or running: **stop conductor**, then tells Matt to run `uv run conductor rename-repo R S [--path P] --control <control>` in `C:\Code\claude-conductor` and start the daemon. History carries over; `state.md`'s prose about R is fixed by request. |
