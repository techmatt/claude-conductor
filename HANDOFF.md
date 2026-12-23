# HANDOFF — claude-conductor

The one file that starts a claude.ai session for conductor work. Read it, then `planner.md` (how a planner uses conductor) and `README.md` (how conductor works; it indexes `docs/`); `claude-ai-new-project.md` covers starting, parking and resuming a project. Every conductor prompt updates *Status* and *Open* before committing; nothing else in this file changes without a reason.

## How work on conductor flows

- Matt discusses with a claude.ai session linked to the box, which reads and writes this repo over the bridge and writes each prompt to `prompts/inbox/<YYYYMMDD-HHMMSS>-<project>-<slug>.md` (git-ignored, unnumbered: running it numbers it).
- Matt says "run the next prompt" (or names one) in a Claude Code session here; conductor never runs its own queue.
- CC writes `reports/NN_name_report.md` (git-ignored) and ends with `Report written to <path>`. Matt says "report's in", and the session reads it. These reports have no `reviewed` event: the planner keeps `Last report reviewed by the planner: NN_name` in `planner-notes.md` (git-ignored, its own), with lines for *Open* the next prompt or cleanup merges here; it never edits this file. Ideas not yet planned: `planner-ideas.md` (likewise).
- **Cleanup conductor** is a standing maintenance pass (`CLEANUP.md`) Matt runs in a Claude Code session here. A planner recommends it in one line with the reason, never runs it unasked: after ~10 prompts since *Status*'s `Last cleanup:` line, or when a doc breaks its size budget (`uv run python tools/sizes.py`).
- Testing uses the sandbox only: `C:\Code\conductor-sandbox` and `C:\Code\conductor-sandbox-control`.
- Before writing a prompt or saying whether a prompt has started, read `prompts/ledger.md`'s last lines: `start` without `done` is running; never edit its file, give Matt a message to paste into its session.
- Drive is never a relay for this workflow (a project's *Storage* policy is a separate thing).

## Design decisions (settled 2026-10-15)

- **Three roles.** The claude.ai planner works files-only. The conductor daemon owns every process. Executors are headless CC run with `--dangerously-skip-permissions`.
- **One install, one instance per project.** Each project has its own control folder, which is a git repo. The handoff docs live there and never in a code repo.
- **Tracked control files change only through conductor's request/apply step.** The tamper guard reverts anything else that happens during an executor run.
- **The planner never deletes.** It writes `signals/` files (every verb: `docs/signals.md`), and conductor consumes them. The app acts through the same signals, so every change to a queue is a logged event.
- **The ask tool is the executor's judgment.** The executor decides whether a question blocks or falls back to a default after 10 minutes. There are no phone notifications; desktop toasts only.
- **Approval** (revised 2026-10-22, 2026-11-03). The planner writes a prompt only when Matt asks for one (a discussion or a design answer is not asking); it goes straight to `queue/` and Matt stops what he doesn't want. `proposed/` holds only what he says to hold.
- **Staging is a resumable session:** a read-only orient phase first, then the same session resumes when it holds the lock.
- **Concurrency within a repo is declared, not judged.** It uses disjoint `paths:` plus per-item worktrees, with serial merges.

## Status

Last cleanup: 2026-12-17, after prompt 186

Phases 1–4 done; phase 5 (real projects, from `claude-ai-new-project.md` alone) runs live with corelight, wordwarriors, aicomplete, fractals, workbench (92) and helium-hustle (each `C:\Code\<name>-control`). Each report in `reports/` says what it changed; `README.md` and `docs/`, how it works.

Live, by area (the doc named holds the detail):

- **Queue and scheduling**: per-repo queues, worktrees, items landed as one squashed commit with serial merges, `alongside` and readonly items beside others, exclusive templates alone (a readonly item may join a running one that measures nothing, 183), staging, rewrites and amendments, `depends_on` warnings (a cancelled dependency holds only its dependent, 82), `land:` for a kept red branch; a fast-forward stopping part-way is put back and retried (`checkout_dirty`, red, when what is left is not the branch's); a rewrite's receipt names what changed, or that identical bytes changed nothing (128); `worktree_skip` globs leave bulky tracked files out of new worktrees (sparse, 173) (`docs/items.md`, `scheduling.md`, `worktrees.md`).
- **Executors**: a light preamble for a small item, a lean one for a watch, the full one otherwise (`docs/preambles.md`); questions, progress lines, outlines, `tell:`, `audit:`, `pause:` / `resume:`, `resume:` items, run targets (a remote-URL one a job: run once, judged by its exit, Dec 19), conductor-owned templates and audit notes (108; post-audits 113), a hung wait capped, interrupted, then killed (155), a crash a death the app restarts (162), memory sampling with job objects, a launch guard and a leftover reaper (`docs/executors.md`, `progress.md`, `questions.md`, `templates.md`, `memory.md`). 135: one machine-wide model (`opus` / `fable`: app, `model:`) for new sessions; stages, resumes and forks keep theirs (`executors.md`, *Model*). 199: `opus` is `claude-opus-5-6`.
- **Planner loop**: `session: start` makes a checkpoint and `session.md` (`[links]`, the inbox, `state.md`'s due lines, *Planner habits*), numbered per project and titled `<display name> session N` (112); conductor's own reports past the marker list in *Unreviewed reports*; a receipt per planner write; `reviewed:` / `review: all`; `ack: invalid` (`docs/inbox.md`, `receipts.md`, `signals.md`, `open.md`).
- **Pickers** (`docs/picks.md`): one per `pick:` header line, a Pick… menu when several (82); `kind: many` rows (58); a picker retires on a later `_r<N>` round or `retire:` (60, 65; since 168 picks stay, the rest to `_to_delete/`); `needs_pick:` holds an item until its pickers are saved (66; a list since 150); images at a judgeable scale (121).
- **Night shift**: a token-free stall check; `W<n>_watch` items only on its flags (185: no routine watch, `watch_every_minutes` 0); a watch's `stuck:` tell unanswered by progress for 15 min kills the item red, emergency response next; routine watches one digest line. The backlog and autopilot are gone (185) (`docs/night-shift.md`).
- **Requests and messages** (58): requests apply in write order, wait for late targets; edit-block targets (84); a tell never answers a question (`docs/requests.md`, `questions.md`, `receipts.md`).
- **Parked edits and retros** (59): `parked\<repo>.md` lines go to the next serial item (`[rules]` too since 143), skipped ones come back (`docs/parked.md`); reports add `friction:` and `warnings:` (109, `docs/warnings.md`); workflow retros queue themselves (62, 107: `docs/retros.md`).
- **Toasts** (115, `docs/toasts.md`): only what Matt acts on (a finished item, a question with no default or `design`, his pickers, errors, a watch's `notify!:`); toasts within a minute merge.
- **Executor discipline** (61–148): each executor rule's origin and home in `docs/hooks.md`; the preambles' structure in `docs/preambles.md` (123: a fix-loop cap, a diff review before a full item's report). Also: `append_only` union merges, `out/keep/`, `write_roots`, `MAX_AGENTS` (`ultracode.md`).
- **API outages** (111; `docs/api-retry.md`): an API failure waits, clock paused, resuming after 2 / 10 / 30 min, then red; `retry: <item>` resumes a kept red item; an API-only red queues no retro.
- **Machine restarts** (105; `docs/restart.md`): a pending update restart warns; a cut run resumes its session once, else red; `external_data: true` items commit per step.
- **Around it**: `conductor init` (91, 117); `rename-repo` (57); self-restart and "restart all" (68, 71; `docs/restart.md`); auto-push (`docs/push.md`); `open:` / `notify:` (`docs/open.md`); project tools (64, 67); port blocks (119; `control-folder.md`); the app, its Repos tab and live status (77–127) (`docs/app.md`, `app-panels.md`).
- **Remote workers** (87, opt-in; `docs/remote-workers.md`): `[remote]` starts a LAN broker; a farming item's `farm-seeds` shards a seeded job over browser tabs (wasm), a local worker and the main box behind fingerprint gates (89), merged byte-identical. Live on aicomplete (88). The rest: `remote-*.md`, `farm-seeds.md` (114–134).

- **Split state, hunts on yield** (137): `state.md` is the wavefront; `habits.md` and `paged.md` are control files (the digest reads `habits.md`, else the old section); standing rulings live in each repo's `docs/rulings.md`, named in the preamble and diff review when present. Bug hunts default to recent changes and stop after two thin rounds (`templates.md`).
- **Planner MCP tools** (136–142; `docs/mcp.md`): `conductor mcp` in the Claude desktop app is the planner's surface: `start_session`, `status`, `read`, and writes of the bridge's files `by: planner`, `via: mcp`, each returning its receipt. A launcher runs the server fresh per code change; `--selftest`; a traffic log; calls answer in 65 s, a project's writes in order. The bridge is the exception (images).
- **Scoreboard, dead daemons** (139, 149): `conductor stats` / `read(what="stats")` (`docs/stats.md`); the app toasts a dead or hung daemon once, and since 149 restarts a dead one, naming Windows' reason; `autostart` (`memory.md`).
- **143–153**: `memory_note`; API-red stubs; `locks: [quiet]`; `retry: X model:`; usage-limit waits; hourly disk sweep (`retention.md`); farm job options; `needs_pick: [a, b]`; per-repo `results`; *Doc budget*; "accumulate" = `park`.
- **154–195** (each report has the detail): lean reads and receipts, `hung_wait`, hooked control-folder writes, brief `read` `inbox`, `match` (JSON, paragraph), order-free report headers, 8 h backstop, quiet 15 min, `_to_delete/`, outline per step. 169: lax status line; a red gets `E<n>_emergency` (`emergency.md`). 170–172: `MAX_AGENTS` 10; `start` `cwd`; `fail`; `read` `progress`/`item`/`file`; `extend:`. 173: `worktree_skip`. 174: compact picks; `on_pick`; **fold state**, **trim habits**, **doc trim**. 175: `[remote] build_inputs`. 176: `regenerate` (`merge-conflicts.md`). 177: review (ref-busy retries, `[defaults]` validated). 178: amend `answers`. 179: `notify!:` toasts. 180: `stop` ends a job's group; `push` on by default. 181: loaded box farms remote first. 182: design-question grace (`grace.py`); `parts:`. 184: `spare time` rows; render review. 185: watches on flags only; `stuck:` kill; backlog and autopilot removed. 186: `stats` $ by token part and subagents (`spend.py`), safety yield, conductor's own $ (ledger). 187: `friction: … ~N min`, under 15 min or 10% reads `none`; `stats` share over the bar. 188: subagents on Opus, 1-hour cache; long waits in the lead. 189: preambles as text in `src/conductor/templates/preambles/` (`preambles.py`, `{{name}}`, read per launch); incident history out of docs and comments. 190: `review: all` gives report briefs (a red whole); `paged.md`/`habits.md` KB budgets (**trim paged**); executors read Claude Docs themselves. 191: daemon shared-state read (`daemon-state.md`). 192: holds lift (`_hold`); event sync test; `read` `handoff`, `start_session("conductor")`; executor texts in `carried.md`; friction bar counts a stage. 193: a closed or superseded session's writes refused, `exception:` (`stale-sessions.md`); `needs_pick` on a picker a queued item makes; `bars:` header line; the helper patch route. 194: text budgets raised (`planner.md` 20 KB, `docs/events.md` 24, this file 30; preamble word caps 1,100 / 450 / 270), lines squeezed to fit restored, **process all** in `planner.md`. 195: watch cap 300 words, `CLEANUP.md` 11 KB, `CLAUDE.md` 8 KB; the watch preamble's squeezed wording restored. 196: Red shows only what is red now (`reds.py`: a `memory_critical` cleared by the next `memory`, a `request_failed` by a later request on its file; `Cleared reds:` line); a `[run.x]` without `url` is a job; the MCP launcher announces a changed tool list (`tools/list_changed`), a missing-`session` refusal says top-level. 197: Matt's pictures: the planner commits one over the bridge to the control folder's self-ignoring `images/`, an item's or amendment's `images:` copies it into the worktree (`[repos.x] images`, default `references/feedback`) and the prompt cites it (`images.md`); `edit_state` `delete: true` / a request's `delete:` removes a top-level `.md`, never the core files; toasts in a child process (the Dec 19 geodes daemon death was a native access violation in the second it toasted memory critical), `faulthandler` on, `daemon_died` names a native crash (dump or Windows' Application log); `memory_budget_gb` / `memory_gb`: stated in the prompt, a tree past it gets `memory_budget` and a tell (`memory.md`, *Budget*). 198: `read` `repo` `section="search"` + `match`: every line holding it under a folder as `path:line` (`planner_search.py`, `read-repo.md`); a `match` held by 2-3 bullets or paragraphs returns them whole; `later-acts.md` the optional fourth place for Matt's items (`planner.md`); the per-chat folder prompt for saving a picture can't be dropped from conductor's side (`images.md`). 200: `farm-seeds --workers` lists the joined workers, and a missing worker is a `progress` notice, never an `ask` (`farm-seeds.md`); a workflow retro the digest marks due is queued by the planner at start (`retros.md`); image saves request the control folder itself. 201: `amend` `needs_pick` (`picks-after.md`); `match` in a long paragraph gives the block around it (`read-items.md`); idle events routine, a death leaves *Red* after a day (`inbox.md`).

Planner docs: `planner.md` (`start_session` returns it whole), `planner-bridge.md`, `planner-vocab.md` (rare ops, 125), `claude-ai-new-project.md`.

A next prompt should know:
- A behaviour change updates `planner.md` (and `claude-ai-new-project.md` where it covers the topic) and the matching `docs/` file, not README's body.
- Every doc and code file has a size budget (`CLEANUP.md`, *Size budgets*; `uv run python tools/sizes.py`, 1 KB = 1,000 bytes). An addition to `planner.md`, `CLAUDE.md` or this file stays in budget, trimming in the same item if it must (e.g. a rule `docs/` holds folds to a pointer); budgets were raised 2026-12-18 so rules stop being reworded to fit, and the slack is not room for new rules; other splits wait until a prompt would pass budget. `Daemon` is `daemon.py` plus one `daemon_*` mixin per concern; the app's tabs are one `app/*_panel.py` each.
## Open

Accepted gaps nobody plans to fix unless they bite live in `docs/known-limits.md`.

Chores:

- helium-hustle 439 (retro of 430): (1) the post-report hook asked for "the next in-scope step" on a bar already held for Matt by a `default overrides prompt` question: skip a bar with an open question. (2) The preamble's "run seeded batches through farm-seeds" needs "where the command has a farm form" (`generalist`, `trace`, `strategy read` have none). (3) Keep the `ask` refusal without the override line.
- mathwarriors s1 (due from checkpoint #3): (1) a new repo's first item can't set the config its followers need (`shared`, `setup`, `[run]`): 002, 003 idled 11:48pm to 7:26am; let its report or front-matter carry `conductor.toml` values the daemon applies on landing. (2) Don't stage an item whose `depends_on` hasn't merged, or restage when `shared`/`setup` change. (3) Matt wants nothing preselected: `kind: one` rows start empty, "keep current" explicit. (4) `new-project`: a project starting from another's code inits an empty repo and its first item imports the tracked files; never copy the folder (its junctions).
- wordwarriors s16: `read` has no route to a project's Drive data: a `read` of declared data files.
- helium-hustle s48 (#16439): a report's review costs three reads (`inbox`, `status`, `report`): `read(what="next")` = the next due report (whole when short) with the running/queued line and open questions.
- helium-hustle s49 (#16815): `read` of a repo page over the limit gives only its section list: add the first section, or as much as fits.
- Audit rulings (Matt, Dec 17; 393/394 logs): lead keeps the 1-hour cache; no earlier compaction or trimming; diff review as is.
- **188**, unseen live: `stats`' `sub` share under Fable leads should fall.
- helium-hustle, geodes, fractals: drop `watch_every_minutes = 0` from `[defaults]`, now the default (planner, 185).
- **193**, unseen live: a superseded chat telling Matt and stopping on its refusal (not retrying, not self-granting `exception:`); claude.ai sending the required `session` on every write.
- **196**, needs an app quit and restart (the launcher itself changed); then unseen live: whether the desktop app re-lists tools on `notifications/tools/list_changed`. `queue_item` has listed `session` since 193; helium s44's chat (tools listed Dec 18 3:15pm, after 193) still didn't see it, so the client's copy, not the server, is the suspect.
- Matt's standing view (Dec 18): conductor is expected to settle and change rarely. Scope conductor prompts on that: smallest change that meets a ruling, no new machinery for future flexibility, structure work only where a real bug or a repeated cost justifies it. The Dec 17-18 audit is closed (185-195).
- A conductor chat has no session identity: `start_session("conductor")` opens none, 193's stale-session refusal leaves it out, its `note` writes are unchecked; Matt's closed-sessions rule rests on the planner alone there. If it bites: give conductor chats a session number. Low priority.
- The inbox's *Unreviewed reports* listed conductor's 187 and 188 while `read(what="conductor-report")` said nothing was past the planner's mark (another chat had moved it), costing two full report reads (helium s43, #14962). Fix: the inbox reads the same mark as the report reader.
- **197**, unseen live: whether a picture pasted into a claude.ai chat lands in `/mnt/user-data/uploads/` (planner.md's *Images* route assumes so; else Matt attaches it as a file); a toast shown from the child process (same AUMID; check one appears); a native crash named by `faulthandler`. Geodes may set `memory_budget_gb` (Blender jobs ran 17-25 GB); its `catchup-from-session1.md` can now go (**delete**).
- Due from checkpoint #15703 (helium-hustle s45 pipeline review, Matt approved): (1) planner.md rule — staging/design questions whose default matches the planner's take: the planner answers them (amend `answers` / `answer`) and tells Matt in one line; raises only those it would overrule or that set new design direction. Evidence: 8 round trips in s45 (413, 416-418, 420, 421, 423, 424) all ended "your take is good". (2) Readonly survey preamble/template: a finding that something is a design bug ("does nothing", "never happens") must be checked against code or a test before it is reported as fact, else labeled unverified. Evidence: 419's Microwave Receiver claim was wrong and cost a ruling plus an amendment (421).
- **198**, unseen live: a planner finding a rule with one `section="search"` read instead of guessed `match` reads (helium s46's cost). Image folder prompt, asking for the control folder itself: tried in s47, grants returned; Matt to say if a prompt still shows.
- helium-hustle 411 deferred, for conductor: check a batch's parts against the repo (`git log -S`, `docs/qa-findings.md`) before writing it (398 staging); a second small review pass over `git diff <reviewed sha>..HEAD` before the report; a message when a farm worker leaves mid-item (400); report per-arm farm shard locations (400).
- Structure (audit Dec 17, `docs/daemon-state.md`): tests regrouped by area.
- **After "restart all"**: file 173's request (its report) for helium-hustle's `worktree_skip`.
- The planner's MCP worker died mid-`edit_state` (helium s25, #7595; a retry worked). Log why it dies; a dropped write says so plainly.
- Corelight's `.gitignore` lacks `picks/`, `session.md`, `review.md`; its control folder no remote (Matt's).
- Check a first outline against its done-when (aicomplete 153).
- **App closed unexplained** (Dec 20 10:35am): pid 33988 vanished ~20 s after Remove project (geodes), 24 s after "restart all" started it; no log line, no WER entry or dump, no event. Not reproduced in the sandbox (real dialog, tray, 2 projects, current or last tab). The flight recorder (`app/blackbox.py`, `docs/app.md`) now logs start, exceptions, Qt warnings, native stacks, breadcrumbs and exit: read `app.out.log` on the next one. Separately, a toast child (`python -m conductor.notify`) crashed natively in winrt Dec 19 11:09pm (BEX64); harmless to the app.
- **Needs a human**: a toast click doesn't open the app (try a `conductor-app:` URI + `launch_action`); an app-started daemon's windows may open behind.
- Remind an executor whose outline ETA trails its `eta` by ⅓ (156). (aicomplete 164, #7341, as is the next)
- 116's OOM fix (`index.html`'s recycle, reload) is unrun in a browser: check aicomplete's laptop tab (`coresReplaced`, no `load failed` gate).
- An item-file edit that only appends answers to the stage's own questions should keep the stage and deliver once (177 restaged, got two copies). (aicomplete 193, due from #8636, as are the next two)
- A browser result refused (HTTP 4xx) is dropped; its shard waits out its lease (10 min). Rare since 126. If it bites: post `ok: false` after a 4xx.
- `farm-seeds`: no worker → one native run at the item's threads (30 vs ~10 min). #32 (shards below a seed: `planner-ideas.md`).
- farm-seeds' help: name `.conductor\remote\jobs\<id>\shards` (kept after a stop; pruned after `keep_jobs_days`). (aicomplete 202, #8974, as is the next)
- A calibration item `partial` with a named next lever gets a hint to queue it as a follow-up (192's d0 pick waited for 196).
- Check a queued prompt's absolute write paths against `write_roots` (receipt warning) and show them in staging: 186's path outside surfaced only at run time (a 10-min `ask`). (wordwarriors 193, #5587, as is the next)
- Warn when a test lane starts with `CONDUCTOR_PORT` taken (an item's dev server broke `@smoke`).
- Preamble: a tool's `Connection closed` (restart) means retry, never end the turn (009 red); "detached" is `start` only; a long item reports per milestone. (workbench 013, #265)
- aicomplete 290 (#13203): `recover` lists the cut session's background commands; the `remote` hook advises farming only on seeded `aic-sim experiment`/`farm`; a self-audit names its merge.

- fractals s7 (#2150): 1-5 scores in pickers; idle repos' old parked edits draw an item; `read` image contact sheets.
- One cleanup template with a scope knob (notes | + repo audit), both due → the broad one (fractals s8: 069 + 070). Matt agreed 11-22; #2582.
- fractals (#2582): kill strays by tree or by `out/` in their command line (015's Chrome held a port 1.5 h); a cut's resume names its running subagents (076).
- `Path.write_text` CRLF broke helium-hustle 062, 063: normalize executor writes, or refuse naming the fix (helium s8).
- A `pick:` after a save reopens the picker (helium 118, #3421): no-op it.
- No resume for a red item in a `worktrees = false` repo (fractals 094, #3669): a main-checkout `retry:`.
- Fractals s8 (#2582): picker keeps strand with no serial item to ride (079, 084): offer a carrier item.

- **`external_data` landing mid-run** (105, not built): its branch lands only at the end or by `land:`. If it bites: a `land_now` progress field fast-forwarding main to the branch head between steps, refused while another item holds the repo.

**From 177's review** (ranked; detail: its report):

1. A merge waiting on a dirty main runs ~12 git calls a tick (`restore_main` each time); `state._hold` spawns `git.is_repo` per head a tick.
2. A `regenerate` child outlives a crash or `--force` restart (plain `Popen`): record its pid, kill its tree on cut-off.
3. When room is needed: `inbox.describe()` (~500 lines) to `event_text.py`; `remote/client.py`'s bundle code to `remote/bundle.py`.
4. Emergency facts lack `regenerate` and `regen_log`; `{report}` paths `.as_posix()` (fractals W216); `stats` counts emergency lands as corrections; one `util.tree_size`.

Still not live:

- **105**: a cut run's resume, the update-restart warning, `external_data`'s red line.
- Unseen live: `◐ 1 running` on a cut taskbar button (127); `matt:` only on real hand-offs (131–132); the revisit nudge, `--at` old sides (133); aicomplete's cause in a sim's last 20 lines (134).
- **119–124**: the worker test with the laptop joined; the farm reminder only on real direct runs (124); anything lost in *Dropped in 123*, diff reviews' worth; unseen: **Run game** (119), `UNCHANGED_RE` over-catching (121), legit denials (122).
- **190**, unseen live: an item reading its design doc tab itself (a headless probe read helium's); `review: all` briefs enough for **process all**?
- **172**, unseen live: does `SessionStart` `compact` fire in `-p`?
- **182**, unseen live: does a `Stop` hook block in `-p`, and does Claude Code honour its 660 s timeout? A `parts:` false positive on a prompt's numbered method steps?
- **184**, unseen live: do executors keep to the `spare time` row?
- **181**, unseen live: a loaded farm beside the laptop (`farm:` 0 local?); does its own load flap it?
- **174**, unseen live: an `on_pick` on a real save (fractals' next blind test), a busy-repo wait.
- Unseen live: a two-picker `needs_pick`, `kept/` carry paths (150); SubagentStop's `agent_id` = the Agent call's id? (151); `( … ) &` refusals, fresh seeds after review, `use`/`needs` slow lines (152); a cut's time, landed lines (153); a `hung_wait` interrupt or kill (155); a crash's app restart (162); a watch's design conflict as a `notify:` (159), its `notify!:` only when Matt must act (179); a review on the brief inbox, `bullets` on a live state.md (163); a `header:` warning, `land`'s parked (164).
- **149**: the app's daemon restart is sandbox-proven (toast 12 s after a kill); autostart off till Matt turns it on. `stats`' corrections: 177 TODO 7.
- **143**, unseen live: a `[rules]` edit carried; a `memory_note`; a stub report; `quiet` holding another project. **148**: do executors stop writing heredoc scripts?
- **147**, unseen live: the hourly sweep in a daemon; job order on a multi-row farm; `--native-only`; 2 days / 5 GB of jobs right?
- **144**, fake-tested only: check the usage-limit wait (box's zone) and `retry: … model:` on the first live limit red; build nothing till then.
- TO VERIFY (11-19): habits.md pruned against `docs/tuning-items.md` (fractals s7: nine reports, 0 bridge writes).
- `farm-seeds` keeps no per-worker offered/overtaken tally in `job.json`. (aicomplete 37)
- **142**: two chats on one project are only counted (if it bites: a session token).
- **MCP step 2 of 3** (11-19): sessions MCP-first, bridge writes noted. Step 3 (bridge → emergency doc; daemon flags writes without `via: mcp`) once `stats` shows 5 sessions running, 2 projects, `bridge` 0, no lost write. Later: a Fable preamble trim trial, `friction: none` reports.
- **137**: fractals is split (19.6 KB, still over 15); wordwarriors, workbench, helium next (15 KB stays: Matt, Dec 18). Does a diff review cite `docs/rulings.md`; do hunts stop on yield (two thin rounds) without dropping real bugs?
- **114–115**, unseen live: `--cancel` freeing `aic-sim.exe`, a killed `native_build` finishing; toast settle times, a renumbered item's `depends_on`.
- **199**, unseen live: an item with the setting on `opus` recording `model: claude-opus-5-6` (the setting was `fable` when it landed).
- **201**, unseen live: an `amend` with `needs_pick`; a `match` in a big source file answering in one read.
- **200**, unseen live: an item running `farm-seeds --workers` instead of asking for a worker; a planner queuing a due retro at start.
- **135**: unseen live: does a `--resume` with `--model` keep the stage's cache; do Fable items obey preamble and hooks?
- **111**: unseen live: a `--resume` after a 403 carrying on mid-step, its cost. **110**: kept reads' 3 items / 2 GB right?
- **109's `warnings:`**: unseen live. aicomplete's design checker (205) is the first user: its `CLAUDE.md` *Warning checks* or `warning_checks` is its planner's to add; do executors run the checks and copy the parts verbatim?
- **Farm load** (aicomplete 168, #7341): no broker → `run_local` at full `--threads`: cap at `main_slots`, which a `remote` item's load warning names; a worker offline mid-item should raise a flag (watch or *Now*).
- A spec newer than a worker's bundle fails every shard (167): rebuild the bundle when a job names a spec it lacks. #7341.
- **Remote workers** (87–89): the laptop joined *Public* only via an old Allow rule (uv's `python.exe`); *Keep screen awake* hides on the LAN URL.
- A picker row swapping its options in place (a key per version), so comparisons stay in the picker (workbench 018-019). #784.
- helium-hustle 331 farmed ~2 h on the main box with a worker joined: find why. #11117.
- Flakes on a loaded box: 180's stop test (psutil `NoSuchProcess`); `test_restart_mid_setup…` (a killed pid still alive: 201); `test_tools.py`'s `test_menu_and_signal_start_one_server…` (a second `run_start`, `reused`: 200).
- Timed starts (fractals s15, #7405): `send_later` fired with the chat's tools lost, so held items went unapproved (148/149, 161): a daemon-enforced `not_before: <time>`.
- `queue_item` started a new item before the held one it depended on (approve a second later: fractals 151 ran before 149; #7405): warn when a body names a held or proposed item of its repo, or approve first in one batch.
- geodes 015 post-audit: diff review after code, before the first full render (014 lost ~25 min); warning checks on the first candidates too (~90 min late); refuse a `status:` outside done/partial/red when written (014's `green`); "if present" for `<name>.audit.md` (budget-as-target: 184's `spare time` row).
