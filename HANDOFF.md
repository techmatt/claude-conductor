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

Last cleanup: 2026-12-09, after prompt 176

Phases 1–4 are done; phase 5 (real projects, started from `claude-ai-new-project.md` alone) runs live with corelight, wordwarriors, aicomplete, fractals, workbench (92) and helium-hustle (each `C:\Code\<name>-control`). Each prompt's report in `reports/` says what it changed; `README.md` and `docs/` hold how it works.

Live, by area (the doc named holds the detail):

- **Queue and scheduling**: per-repo queues, worktrees, items landed as one squashed commit with serial merges, `alongside` and readonly items beside others, exclusive templates alone (a readonly item may join a running one that measures nothing, 183), staging, rewrites and amendments, `depends_on` warnings (a cancelled dependency holds only its dependent, 82), `land:` for a kept red branch; a fast-forward stopping part-way is put back and retried (`checkout_dirty`, red, when what is left is not the branch's); a rewrite's receipt names what changed, or that identical bytes changed nothing (128); `worktree_skip` globs leave bulky tracked files out of new worktrees (sparse, 173) (`docs/items.md`, `scheduling.md`, `worktrees.md`).
- **Executors**: a light preamble for a small item, a lean one for a watch, the full one otherwise (`docs/preambles.md`); questions, progress lines, outlines, `tell:`, `audit:`, `pause:` / `resume:`, `resume:` items, run targets, conductor-owned templates and audit notes (108; post-audits 113), a hung wait capped, interrupted, then killed (155), a crash a death the app restarts (162), memory sampling with job objects, a launch guard and a leftover reaper (`docs/executors.md`, `progress.md`, `questions.md`, `templates.md`, `memory.md`). 135: one machine-wide model (`opus` / `fable`: app, `model:`) for new sessions; stages, resumes and forks keep theirs (`executors.md`, *Model*).
- **Planner loop**: `session: start` makes a checkpoint and `session.md` (`[links]`, the inbox, `state.md`'s due lines, *Planner habits*), numbered per project and titled `<display name> session N` (112); conductor's own reports past the marker list in *Unreviewed reports*; a receipt per planner write; `reviewed:` / `review: all`; `ack: invalid` (`docs/inbox.md`, `receipts.md`, `signals.md`, `open.md`).
- **Pickers** (`docs/picks.md`): one per `pick:` header line, a Pick… menu when several (82); `kind: many` rows (58); a picker retires on a later `_r<N>` round or `retire:` (60, 65; since 168 picks stay, the rest to `_to_delete/`); `needs_pick:` holds an item until its pickers are saved (66; a list since 150); images at a judgeable scale (121).
- **Night shift**: a stall check, `W<n>_watch` items every 30 minutes (and for a question blocked 15), backlog draws within a nightly budget, autopilot gating draws only; routine watches one digest line (`docs/night-shift.md`).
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
- **143–150**: `memory_note`; API-red stubs; `locks: [quiet]`; `retry: X model:`; usage-limit waits; hourly disk sweep (`retention.md`); farm jobs oldest first, `--native-only`, `--shard-seeds N`; scripts by Write; retros queued unasked when they fit; picker `label`s; Ctrl-Break stops farm-seeds; `needs_pick: [a, b]`; readonly kept files at kept paths.
- **151–153**: per-repo `results`; `wait_for` `agent`; *Doc budget*; `.steps.md`; "accumulate" = `park`; fresh seeds; `&` jobs refused; `slow:` `use`/`needs`; **trim habits** over 15; `memory_note` `read`; "Landed beside you"; picker-round defaults.
- **154–160**: inbox folds read staging and resolved questions, hides routine events; lean receipts, `status`, report reads; MCP servers' private stdin, `hung_wait`; a question ends with its item's report (158); a reorder is one write; `read` `repo` `fields`; `early_partial`; watch tells off design (159). 160: executors' control-folder writes hooked; `remote: true` waits for `[remote]`; tamper reds name the command. 161: same-box tab cap, lone-launch toast, `range = "cases"`, cold-bundle wait, flag edits keep a stage. 163: brief `read` `inbox`, `read` `match` (one bullet), `edit_state` `bullets`, state warning once. 164: order-free report header; no `blocks`/`carry` is a `header:` warning. 165: no `max_hours`: no limit (8 h backstop); `append`; `match` rows; quiet 15 min. 166: `shrink` guard; picks' `file`. 167: index races (`guard.md`); failed requests' receipts; landed commits named at launch; run targets restart. 168: `_to_delete/`; `needs_pick` on retired rounds; outline per step; `out/` heredocs. 169: lax status line; a red first gets `E<n>_emergency` (land/release/hold: `emergency.md`). 170: undeclared `MAX_AGENTS` is 10; edit refusals name what works; `start` `cwd`; `fail`; new `.md`. 171: JSON `match`; `no warnings`; bold leads. 172: paragraph `match`; `read` `progress`/`item`/`file`; `extend:`; prompt after compaction; `$K` paths. 173: `worktree_skip`. 174: compact `read` `picks`; `on_pick` (`read-picks.md`); `read` `kept`; **fold state**, **trim habits**, **doc trim** rows; `fields` names missing ones; `edit_state` ops as JSON strings. 175: `[remote] build_inputs`; dead-contract warning; one-line edit refusals. 176: `regenerate` (`merge-conflicts.md`); shared links self-ignored; ETAs by steps. 177 (review): ref-busy commits retried (`guard.md`); `[defaults]` validated; restarts routine in the digest. 178: amend `answers`: only those staging Qs close. 179: a watch's `notify:` is panel only; `notify!:` toasts. 180: `stop` ends a `start`ed job's whole group; a missing `shared` folder warns and waits for setup; the seed-ledger line only where one is. Then: `push` on by default; digests flag `false`. 181: loaded box farms remote first; `farm:` split. 182: a design question holds its item's finish up to 10 min for Matt's answer while the planner is active (`Stop` hook, `grace.py`); `parts:` warns on a numbered prompt part or amendment a report skips.

Planner docs: `planner.md` (`start_session` returns it whole), `planner-bridge.md`, `planner-vocab.md` (rare ops, 125), `claude-ai-new-project.md`.

A next prompt should know:
- A behaviour change updates `planner.md` (and `claude-ai-new-project.md` where it covers the topic) and the matching `docs/` file, not README's body.
- Every doc and code file has a size budget (`CLEANUP.md`, *Size budgets*; `uv run python tools/sizes.py`, 1 KB = 1,000 bytes). An addition to `planner.md`, `CLAUDE.md` or this file trims first, in the same item (e.g. a rule `docs/` holds folds to a pointer); other splits wait until a prompt would pass budget. `Daemon` is `daemon.py` plus one `daemon_*` mixin per concern; the app's tabs are one `app/*_panel.py` each.
## Open

Accepted gaps nobody plans to fix unless they bite live in `docs/known-limits.md`.

Chores:

- **After "restart all"**: file 173's request (its report) for helium-hustle's `worktree_skip`.
- `needs_pick` on a picker a queued item will make is refused (helium s35: 304 on 303's): accept it, hold till saved. #10040, as is the next
- Helper worktrees (helium-hustle 253, 266; 168 deferred): refused; the copy recipe (165) or a `git apply --3way` patch (266) stands in. Allow them, or preamble the patch.
- The planner's MCP worker died mid-`edit_state` (helium s25, #7595; a retry worked). Log why it dies; a dropped write says so plainly.
- Corelight's `.gitignore` lacks `picks/`, `session.md`, `review.md`; its control folder has no remote (Matt's).
- `ask` holds the session for its window (147 idle 10 min): a non-blocking `ask` answered by message. (aicomplete 153, #6654)
- Check a first outline against its done-when (aicomplete 153).
- **Needs a human**: a toast click doesn't open the app (try a `conductor-app:` URI + `launch_action`); an app-started daemon's windows may open behind.
- Staging `Questions:` deciding a rule's shape could block launch (156's Q1 cost a rework); since 120, open rulings. (aicomplete 164, #7341, as are the next three)
- Remind an executor whose outline ETA trails its `eta` by ⅓ (156).
- 116's OOM fix (`index.html`'s recycle, reload) is unrun in a browser: check aicomplete's laptop tab (`coresReplaced`, no `load failed` gate).
- paged.md grows unwarned (helium s30: ~56 KB, cut to ~10 by hand): a "trim paged" line like state.md's; maybe drop an item's "defaults stand" calls at review. #8849.
- An item-file edit that only appends answers to the stage's own questions should keep the stage and deliver once (177 restaged, got two copies). (aicomplete 193, due from #8636, as are the next two)
- A browser result refused (HTTP 4xx) is dropped; its shard waits out its lease (10 min). Rare since 126. If it bites: post `ok: false` after a 4xx.
- `farm-seeds`: no worker → one native run at the item's threads (30 vs ~10 min). Shards below a seed (260: 2 h → ~20 min) need `native`/`run` `--part p/P` (contiguous cells): agree with aicomplete's planner. #32.
- Design-doc text crosses the planner twice (helium s22, ~12k tokens a way): 165 proposes executors read the Claude Doc tab themselves. Matt's call.
- **A `bars:` header line** (Matt agreed 11-11, #8636; 114 built the status half, 131 `partial:` for a partial's misses): unmet soft bars of a `done` (`bars: 2 of 6 unmet — d0 88.5 vs ≥90`) for the digests. Not built.
- farm-seeds' help: name `.conductor\remote\jobs\<id>\shards` (kept after a stop; pruned after `keep_jobs_days`). (aicomplete 202, #8974, as is the next)
- A calibration item `partial` with a named next lever gets a hint to queue it as a follow-up (192's d0 pick waited for 196).
- Check a queued prompt's absolute write paths against `write_roots` (receipt warning) and show them in staging: 186's path outside surfaced only at run time (a 10-min `ask`). (wordwarriors 193, #5587, as is the next)
- Warn when a test lane starts with `CONDUCTOR_PORT` taken (an item's dev server broke `@smoke`).
- Preamble: a tool's `Connection closed` (restart) means retry, never end the turn (009 red); "detached" is `start` only; a long item reports per milestone. (workbench 013, #265)
- aicomplete 290 (#13203): `recover` lists the cut session's background commands; the `remote` hook advises farming only on seeded `aic-sim experiment`/`farm`; a self-audit names its merge.

- `review: all` bundles whole reports (s17: ~25k tokens): header, blocks, For Matt, Deferred inline, the rest by name. #5038.
- Promote **process all** / **review all** into planner.md when room frees.
- fractals s7 (#2150): 1-5 scores in pickers; idle repos' old parked edits draw an item; `read` image contact sheets.
- One cleanup template with a scope knob (notes | + repo audit), both due → the broad one (fractals s8: 069 + 070). Matt agreed 11-22; #2582.
- fractals (#2582): kill strays by tree or by `out/` in their command line (015's Chrome held a port 1.5 h); a cut's resume names its running subagents (076).
- `Path.write_text` CRLF broke helium-hustle 062, 063: normalize executor writes, or refuse naming the fix (helium s8).
- A `pick:` after a save reopens the picker (helium 118, #3421): no-op it.
- No resume for a red item in a `worktrees = false` repo (fractals 094, #3669): a main-checkout `retry:`.
- Matt (11-24, #2582): `locks: [quiet]` only when his request allows it ("quiet okay"): say so in planner.md *Front-matter*; 143's timing-step text suggests, never requires.
- Fractals s8 (#2582): picker keeps strand with no serial item to ride (079, 084): offer a carrier item.

- **`external_data` landing mid-run** (105, not built): its branch lands only at the end or by `land:`. If it bites: a `land_now` progress field fast-forwarding main to the branch head between steps, refused while another item holds the repo.

**From 177's review** (ranked; detail: its report):

1. A merge waiting on a dirty main runs ~12 git calls a tick (`restore_main` each time); `state._hold` spawns `git.is_repo` per head a tick.
2. A `regenerate` child outlives a crash or `--force` restart (plain `Popen`): record its pid, kill its tree on cut-off.
3. `_fast_forward`'s retries wrap `git.run`'s: 16 tries, ~7 s blocking. `retry=False` there.
4. `self.holds` keeps lifted holds: a stale `next (held)` toast; a repeat hold unlogged.
5. `habits.md` is capped by count only (helium: 15 bullets, 7.5 KB): add a KB budget.
6. When room is needed: `inbox.describe()` (~500 lines) to `event_text.py`; `remote/client.py`'s bundle code to `remote/bundle.py`.
7. Emergency facts lack `regenerate` and `regen_log`; `{report}` paths `.as_posix()` (fractals W216); `stats` counts emergency lands as corrections; one `util.tree_size`.

Still not live:

- **105**: a cut run's resume, the update-restart warning, `external_data`'s red line.
- Unseen live: `◐ 1 running` on a cut taskbar button (127); `matt:` only on real hand-offs (131–132); the revisit nudge, `--at` old sides (133); aicomplete's cause in a sim's last 20 lines (134).
- **119–124**: the worker test with the laptop joined; the farm reminder only on real direct runs (124); anything lost in *Dropped in 123*, diff reviews' worth; unseen: **Run game** (119), `UNCHANGED_RE` over-catching (121), legit denials (122).
- **172**, unseen live: does `SessionStart` `compact` fire in `-p`?
- **182**, unseen live: does a `Stop` hook block in `-p`, and does Claude Code honour its 660 s timeout? A `parts:` false positive on a prompt's numbered method steps?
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
- **137**: fractals is split (19.6 KB, still over 15); wordwarriors, workbench, helium next: is 15 KB right? Does a diff review cite `docs/rulings.md`; do hunts stop on yield (two thin rounds) without dropping real bugs?
- **114–115**, unseen live: `--cancel` freeing `aic-sim.exe`, a killed `native_build` finishing; toast settle times, a renumbered item's `depends_on`.
- **135**: unseen live: does a `--resume` with `--model` keep the stage's cache; do Fable items obey preamble and hooks?
- **111**: unseen live: a `--resume` after a 403 carrying on mid-step, its cost. **110**: kept reads' 3 items / 2 GB right?
- **109's `warnings:`**: unseen live. aicomplete's design checker (205) is the first user: its `CLAUDE.md` *Warning checks* or `warning_checks` is its planner's to add; do executors run the checks and copy the parts verbatim?
- **Farm load** (aicomplete 168, #7341): no broker → `run_local` at full `--threads`: cap at `main_slots`, which a `remote` item's load warning names; a worker offline mid-item should raise a flag (watch or *Now*).
- A spec newer than a worker's bundle fails every shard (167): rebuild the bundle when a job names a spec it lacks. #7341.
- **Remote workers** (87–89): the laptop joined *Public* only via an old Allow rule (uv's `python.exe`); *Keep screen awake* hides on the LAN URL.
- Inbox *Finished* repeats friction and carry (*Unreviewed reports* has them): one line an item. #5344.
- A picker row swapping its options in place (a key per version), so comparisons stay in the picker (workbench 018-019). #784.
- helium-hustle 331 farmed ~2 h on the main box with a worker joined: find why. #11117.
- 180's stop test flakes (psutil `NoSuchProcess`).
- Timed starts (fractals s15, #7405): `send_later` fired with the chat's tools lost, so held items went unapproved (148/149, 161): a daemon-enforced `not_before: <time>`.
- `queue_item` started a new item before the held one it depended on (approve a second later: fractals 151 ran before 149; #7405): warn when a body names a held or proposed item of its repo, or approve first in one batch.
- geodes 015 post-audit: diff review after code, before the first full render (014 lost ~25 min); warning checks on the first candidates too (~90 min late); refuse a `status:` outside done/partial/red when written (014's `green`); "if present" for `<name>.audit.md`; budget-as-target harder (011, 014 stopped 1–2 h short).
