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

Last cleanup: 2026-12-24, after prompt 209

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
- **Around it**: `conductor init` (91, 117); `rename-repo` (57); self-restart and "restart all" (68, 71; waits 60 s for a new daemon, exit 1 if none, Jan 1; `docs/restart.md`); auto-push (`docs/push.md`); `open:` / `notify:` (`docs/open.md`); project tools (64, 67); port blocks (119; `control-folder.md`); the app, its Repos tab and live status (77–127) (`docs/app.md`, `app-panels.md`).
- **Remote workers** (87, opt-in; `docs/remote-workers.md`): `[remote]` starts a LAN broker; a farming item's `farm-seeds` shards a seeded job over browser tabs (wasm), a local worker and the main box behind fingerprint gates (89), merged byte-identical. Live on aicomplete (88). The rest: `remote-*.md`, `farm-seeds.md` (114–134).

- **Split state, hunts on yield** (137): `state.md` is the wavefront; `habits.md` and `paged.md` are control files (the digest reads `habits.md`, else the old section); standing rulings live in each repo's `docs/rulings.md`, named in the preamble and diff review when present. Bug hunts default to recent changes and end at the first thin round, full ones at two in a row (207; `templates.md`).
- **Planner MCP tools** (136–142; `docs/mcp.md`): `conductor mcp` in the Claude desktop app is the planner's surface: `start_session`, `status`, `read`, and writes of the bridge's files `by: planner`, `via: mcp`, each returning its receipt. A launcher runs the server fresh per code change; `--selftest`; a traffic log; calls answer in 65 s, a project's writes in order. The bridge is the exception (images).
- **Scoreboard, dead daemons** (139, 149): `conductor stats` / `read(what="stats")` (`docs/stats.md`); the app toasts a dead or hung daemon once, and since 149 restarts a dead one, naming Windows' reason; `autostart` (`memory.md`).
- **143–153**: `memory_note`; API-red stubs; `locks: [quiet]`; `retry: X model:`; usage-limit waits; hourly disk sweep (`retention.md`); farm job options; `needs_pick: [a, b]`; per-repo `results`; *Doc budget*; "accumulate" = `park`.
- **154–195** (each report has the detail): lean reads and receipts, `hung_wait`, hooked control-folder writes, brief `read` `inbox`, `match` (JSON, paragraph), order-free report headers, 8 h backstop, quiet 15 min, `_to_delete/`, outline per step. 169–185: `E<n>_emergency` (`emergency.md`), `MAX_AGENTS` 10, `extend:`, `worktree_skip`, `on_pick`, **fold state** / **trim habits** / **doc trim**, `regenerate` (`merge-conflicts.md`), amend `answers`, `notify!:`, `push` on by default, `grace.py`, `parts:`, `spare time` rows, watches on flags only, backlog and autopilot removed. 188: subagents on Opus (5-minute cache since 209); long waits in the lead. 193: a closed or superseded session's writes refused, `exception:` (`stale-sessions.md`); `needs_pick` on a picker a queued item makes; `bars:` header line; the helper patch route. 197: `images:` (`images.md`); `edit_state` `delete: true`; toasts in a child process, `faulthandler`, a native crash named; `memory_budget_gb` / `memory_gb` (`memory.md`, *Budget*). 198: `section="search"` (`read-repo.md`); `later-acts.md`. 202: `review: next`, `[data]` files, `config:` on landing (`items.md`), stages wait for `depends_on` (`worktrees.md`). 208: `edit_state` kinds mix in one call (`edit-state-mixed.md`). 211: `amend` takes a held item; a held item's `waits_for` (another project's item) is announced as ready, once (`held-items.md`). 213: long repo / doc pages read outline first (`read-repo.md`); planner text deduplicated. 214: a refused `queue_item` rewrite writes nothing (`items.md`); picks launch with their maker's `carry:` and report (`picks-after.md`); a many row's `expect` (`picks.md`). 215: finished items' Claude Code transcripts go after 7 days (`retention.md`); `keep_trees` 2. 216: a farm with no worker toasts once and stands in the inbox and `status` (`remote-workers.md`, *Farming alone*); `search_skip` (`read-repo.md`); **examine the question(s)**. 217: briefs hold the opening, what is off target, the design doc lines (`reports.md`, *Briefs*). 218: farm trees drop superseded build output (`retention.md`), run logs rotate, a hung wait gets a message before its server is stopped (`hung-wait.md`), a kept folder a report names stays a week. 219: `answer` is in the *Start* tool search. 220: two revisions farmed in turn each keep a built farm tree (`farm-seeds.md`, *Which tree a key takes*). 221: `section="search"` on a `[data]` file, JSON lines by `fields` (`read-repo.md`); 225: picked by `where`, `spread` over the whole file.

Planner docs: `planner.md` (`start_session` returns it whole), `planner-bridge.md`, `planner-vocab.md` (rare ops, 125), `claude-ai-new-project.md`.

A next prompt should know:
- A behaviour change updates `planner.md` (and `claude-ai-new-project.md` where it covers the topic) and the matching `docs/` file, not README's body.
- Every doc and code file has a size budget (`CLEANUP.md`, *Size budgets*; `uv run python tools/sizes.py`, 1 KB = 1,000 bytes). An addition to `planner.md`, `CLAUDE.md` or this file stays in budget, trimming in the same item if it must (e.g. a rule `docs/` holds folds to a pointer); budgets were raised 2026-12-18 so rules stop being reworded to fit, and the slack is not room for new rules; other splits wait until a prompt would pass budget. `Daemon` is `daemon.py` plus one `daemon_*` mixin per concern; the app's tabs are one `app/*_panel.py` each.
- A test helper two files need lives in `tests/conftest.py` (repos: `tests/repos.py`); a wait on another process is `until(...)`, never a hand-written loop (`docs/development.md`).

## Open

Accepted gaps nobody plans to fix unless they bite live in `docs/known-limits.md`.

Chores:

- **225**, unseen live: a planner answering "what happened over this run" with one `where` and `spread` read.
- helium-hustle 622 (retro of 619): `wait_for` on a `log` that `start` made should end when the job writing it ends (`start` knows the pid and the log); would have saved about 16 idle minutes in 619.
- helium-hustle 622 (retro of 619): the preamble's farm paragraph names `target/farm/hh-sim.exe` "in `.`", but that file isn't in the item's worktree; say it is the farm's own build and a local run needs the repo's build. Cost one failed start.
- helium-hustle 622: the git-in-control-folder hook refuses calls that only read there while git runs in the worktree (`git status` in the worktree plus listing a report; `git grep` in the worktree plus reading the run log); it could test where git runs. A turn each time.
- helium-hustle 646 (post-audit of 627): `wait_for` with `agent` should return at once when that agent has already finished; it waited its full 10 minutes though the wait just before had reported the agent done (10 min lost).
- helium-hustle 646 (post-audit of 627): `wait_for` with a `log` and no `pid` should end when the job `start` launched into that log exits (9.5 min lost). The preamble already says to wait on the process and send one `wait_for` per message, and the run broke both, so a tool that catches it would help more than another line of text.
- **224**, unseen live: a planner processing a report `review: next` gave whole (to 6 KB) without reading it again; helium-hustle re-read 616 and 617, whole already.
- **223**, unseen live: a planner reading `playlogs/newest` with `part=-1`.
- Matt, Dec 30: always use the Oxford comma, across all his projects. Executors see it only if the preamble (or each repo's CLAUDE.md) says so; helium-hustle's text rules get it by a parked edit.
- helium-hustle 611 (retro of 602): when an item takes a goal or tool away from a stretch of play, planner.md's prompt guidance could ask what the player sees there instead; for 602 it would have saved an amendment to 609.
- helium-hustle 611: the preamble could say that a part with a named surface left undone reads `partly`, even when the report explains it; 602's `done` hid one.
- helium-hustle 611: 602's raw read was gone within six hours, most likely because its report didn't name the folder and three later items kept theirs; a finish-time warning ("`out/keep` has files the report doesn't name") would have saved it.
- helium-hustle 611: warn at finish when `friction:` has no minutes or `slow:` names a step under 15 minutes; 602's lines had both faults.
- helium-hustle 611: "Size the plan to use it" in the staging prompt invites an outline stretched to the cap (602 said 8:00pm, finished 6:03pm); ask for the expected time, the cap a limit only.
- helium-hustle 618 (general cleanup): with no `remote: true`, `farm-seeds` is a stub, so its paired read ran natively (~34 min, plus ~20 min of friction). On a `[remote]` project the vocab's **general cleanup R** row could set `remote: true`.
- **222**, unseen live: a planner reading an item's staging questions on a receipt's `open staging questions:` line.
- helium-hustle 588 (retro of 561), staging template: for a new rule, program line or verb, have the staging plan fill in a table with one row per outcome (did all, did some, nothing to do, short, locked) and what the player sees for each, and ask about every empty cell. Would have saved 561 a question and about 15 minutes of rework; the prompt side is now a helium-hustle planner habit.
- helium-hustle 588 (retro of 561), commit names in reports: 561's report names four branch commits, but its branch landed squashed, so none is on main. Have conductor add the landed commit to the report's header.
- helium-hustle 588 (retro of 561), fast answers to design questions: a planner's answer to a `design: true` question was reversed by Matt about three minutes later, after it was built. Let such an answer be marked provisional, so the executor waits before building a non-default part. Small saving in 561, where the answer was also the default.
- helium s63: a way to get an item's kept files into the planner's workspace with no folder prompt (14 tables, ~160 KB, came by the bridge; `read` `kept` gives 8 KB a part, in the chat). Not built (218): the MCP server can only answer into the chat, so it needs a new route.
- helium-hustle 546, left out of planner.md (218): a cost or balance prompt's done-when names the whole table from a new game, every tier, timeline 1 shown. It fits only a game with tiers and timelines, and helium-hustle's `habits.md` has it.
- helium-hustle 528: the prompt text tells executors to commit the pictures in `references/feedback/`, which that repo git-ignores on purpose (they can show Matt's tabs or email): drop the line for such a repo.
- helium-hustle 529 (retro of 523), for planner.md: run a bar's named command on main before writing it; give a sweep a closed edge (a command whose output is the list, or "these files; list the rest"); an engine feature and a page-wide text sweep are two items (together: 368K context, a compaction). Worked: a `design: true` question returning at once, answered by message 5 min later.
- helium s58 (due from checkpoint #18964): each saved-memory edit reloads the memory snapshot into the chat (~10k tokens): planner.md's closeout section should say to batch them in one turn, at closeout where they can wait.
- wordwarriors 228 (idle CPU, 2026-12-25): conductor is ~half the box's idle CPU (~7.6% of ~14.6%), mostly re-reading; est. down to ~2.5-3%. Its report has the detail: `talk.py` `delivered` and `questions.py` `scan` skip unchanged files, `check_reviewed_reports` once a minute; `load.py` `Sampler.sample` in one system call; `app/model.py` `TargetProbe` one shared connection-table read every ~10 s, hidden tabs refreshed less; `procs.py` `alive` without `status()` on Windows. One item, load sample first. Waits for Matt's word.
- helium s55: an executor waited ~20 of 29 min on the log of a test job the hook had refused (helium-hustle 500): a refused background job says plainly nothing started and no log will come, or a wait on a log with no live job ends at once (due from checkpoint #18560).
- helium s56: a staging question whose default would overturn a named ruling of Matt's holds the item until he answers: the stager marks it (`overturns: <ruling>`), conductor holds and toasts. helium-hustle 504 launched on such a default; 506 undid it (17 min, $3.03) (due from checkpoint #18577).
- wordwarriors 210 (retro of 199): staging ends with notes on the files it read (hooks, line numbers): 14 were read again; planner.md: each "any X has to…" in a goal is also a *Done when* bar; a cost or agent cap on diff reviews ($15 of $27; Dec 17 ruled as is); drop the preamble's no-`node_modules` line where setup ran `npm ci`; `stop` waits a few seconds before naming survivors.
- wordwarriors s17 (#6971): parked edits ride a hunt or general cleanup, or a small item of their own when only templates wait; a `defaults: <item>` signal closes staging questions with no message to the executor.
- wordwarriors 227 (retro of 224): two reviewers and one verifier for a ~1,200-line ultracode diff review (half of $19); staging searches before reading whole files, or the run starts fresh from the plan; `out/keep/` in the preamble: "and scripts a later item could reuse".
- helium-hustle 490 (retro of 488): a launch over an hour after staging starts fresh from the plan (~$2).
- mathwarriors 041 (retro of 026): planner.md: a prompt about something kept in a save names the interruptions in *Done when* (closed in the hub, in a room, after its last question, in battle, a second tab); spare time goes to a named risk, not the longest check (*Time*, leftover-budget line); `wait_for` says when a wait outruns the posted finish; a watch's messages signed as conductor's, not Matt's.
- helium-hustle 457, left: a fresh run from the plan above ~150k staging tokens.
- mathwarriors 018, 021, left: keep a killed item's scratch scripts; an overruling amendment names and marks the line it replaces; `wait_for` says at once a log nothing writes; `steps.md` lists most-printed files; watch #494 wrongly said the tools were gone.
- Don't undo the `ask` refusal without a `default overrides prompt:` line (helium-hustle 439).
- Audit rulings (Matt, Dec 17; 393/394 logs): lead keeps the 1-hour cache; no earlier compaction or trimming; diff review as is.
- helium-hustle, geodes, fractals: drop `watch_every_minutes = 0` from `[defaults]`, now the default (planner, 185).
- **196**, needs an app quit and restart (the launcher itself changed); then unseen live: whether the desktop app re-lists tools on `notifications/tools/list_changed`. `queue_item` has listed `session` since 193; helium s44's chat (tools listed Dec 18 3:15pm, after 193) still didn't see it, so suspect the client's copy.
- Matt's standing view (Dec 18): conductor is expected to settle and change rarely. Scope conductor prompts on that: smallest change that meets a ruling, no new machinery for future flexibility, structure work only where a real bug or a repeated cost justifies it.
- The inbox's *Unreviewed reports* listed conductor's 187 and 188 while `read(what="conductor-report")` said nothing was past the planner's mark (another chat had moved it) (helium s43, #14962). Fix: both read one mark.
- **197**, unseen live: whether a picture pasted into a claude.ai chat lands in `/mnt/user-data/uploads/` (planner.md's *Images* route assumes so; else Matt attaches it as a file); a toast shown from the child process (same AUMID; check one appears); a native crash named by `faulthandler`. Geodes may set `memory_budget_gb` (Blender jobs ran 17-25 GB); its `catchup-from-session1.md` can now go (**delete**).
- helium-hustle 411 deferred, for conductor: check a batch's parts against the repo (`git log -S`, `docs/qa-findings.md`) before writing it (398 staging); a second small review pass over `git diff <reviewed sha>..HEAD` before the report; report per-arm farm shard locations (400).
- Structure (audit Dec 17, `docs/daemon-state.md`): tests regrouped by area.
- The planner's MCP worker died mid-`edit_state` (helium s25, #7595; a retry worked). Log why it dies; a dropped write says so plainly.
- Corelight's `.gitignore` lacks `picks/`, `session.md`, `review.md`; its control folder no remote (Matt's).
- Check a first outline against its done-when (aicomplete 153).
- **App crash after Remove project**, fixed Dec 27: background-thread garbage collection freed Qt objects (`docs/app.md`, *Garbage collection*); likely Dec 20's unexplained close too. If the app vanishes again, read `app.out.log`. A toast child (`python -m conductor.notify`) crashed natively in winrt Dec 19 11:09pm (BEX64); harmless to the app.
- **Needs a human**: a toast click doesn't open the app (try a `conductor-app:` URI + `launch_action`); an app-started daemon's windows may open behind.
- Remind an executor whose outline ETA trails its `eta` by ⅓ (156). (aicomplete 164, #7341, as is the next)
- 116's OOM fix (`index.html`'s recycle, reload) is unrun in a browser: check aicomplete's laptop tab (`coresReplaced`, no `load failed` gate).
- An item-file edit that only appends answers to the stage's own questions should keep the stage and deliver once (177 restaged, got two copies). (aicomplete 193, due from #8636, as are the next two)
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


**From 177's review** (ranked; detail: its report):

1. A merge waiting on a dirty main runs ~12 git calls a tick (`restore_main` each time).
2. A `regenerate` child outlives a crash or `--force` restart (plain `Popen`): record its pid, kill its tree on cut-off.
3. When room is needed: `inbox.describe()` (~500 lines) to `event_text.py`; `remote/client.py`'s bundle code to `remote/bundle.py`.
4. Emergency facts lack `regenerate` and `regen_log`; `{report}` paths `.as_posix()` (fractals W216); `stats` counts emergency lands as corrections; one `util.tree_size`.

Shipped and not yet seen live, older ones: `docs/unseen-live.md`. Also:

- **105**: a cut run's resume, the update-restart warning, `external_data`'s red line.
- **149**: the app's daemon restart is sandbox-proven (toast 12 s after a kill); autostart is on (it brought the app and daemons back after the Jan 1 Windows restart). `stats`' corrections: 177 TODO 7.
- TO VERIFY (11-19): habits.md pruned against `docs/tuning-items.md` (fractals s7: nine reports, 0 bridge writes).
- **MCP step 2 of 3** (11-19): sessions MCP-first, bridge writes noted. Step 3 (bridge → emergency doc; daemon flags writes without `via: mcp`) once `stats` shows 5 sessions running, 2 projects, `bridge` 0, no lost write. Later: a Fable preamble trim trial, `friction: none` reports.
- **137**: fractals is split (19.6 KB, still over 15); wordwarriors, workbench, helium next (15 KB stays: Matt, Dec 18). Does a diff review cite `docs/rulings.md`; do hunts ending at the first thin round (207) miss real bugs?
- **Farm load** (aicomplete 168, #7341): no broker → `run_local` at full `--threads`: cap at `main_slots`, which a `remote` item's load warning names.
- A spec newer than a worker's bundle fails every shard (167): rebuild the bundle when a job names a spec it lacks. #7341.
- **Remote workers** (87–89): the laptop joined *Public* only via an old Allow rule (uv's `python.exe`); *Keep screen awake* hides on the LAN URL.
- A picker row swapping its options in place (a key per version), so comparisons stay in the picker (workbench 018-019). #784.
- helium-hustle 331 farmed ~2 h on the main box with a worker joined: find why. #11117.
- Flakes (loaded box): `test_pause_and_resume…` red once in 216; the known ones were fixed 2026-12-24. `test_signals_and_requests_move_while_setup_runs` on a likely cause only (the fake's commits had no index-busy retry): red again means look further.
- Timed starts (fractals s15, #7405): `send_later` fired with the chat's tools lost, so held items went unapproved (148/149, 161): a daemon-enforced `not_before: <time>`.
- `queue_item` started a new item before the held one it depended on (approve a second later: fractals 151 ran before 149; #7405): warn when a body names a held or proposed item of its repo, or approve first in one batch.
- geodes 015 post-audit: diff review after code, before the first full render (014 lost ~25 min); warning checks on the first candidates too (~90 min late); refuse a `status:` outside done/partial/red when written (014's `green`); "if present" for `<name>.audit.md` (budget-as-target: 184's `spare time` row).
