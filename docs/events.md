# Event log

`events.db`, table `events(id, ts, kind, item, repo, paths, detail)`. `ts` is local
ISO time with offset; `paths` is a JSON list (relative inside the control folder); `detail` is a JSON object. Triggers reject UPDATE and DELETE.

Any event of a write the planner's MCP server made (a signal file and all its lines' events, a request, a queue item's `enqueue` / `edited`, an amendment, an answer, a `planner_write`, a `memory_note`) carries `via: mcp` (`mcp.md`, *Attribution*); a bridge write's has no `via`. `delivered`'s `via` (`hook`, `prompt`, `resume`) is its own and never `mcp`.

Every kind the code raises has a row here and an `inbox.describe` case (`tests/test_event_sync.py`).

| kind | when | notable detail |
|---|---|---|
| `daemon_start` / `daemon_stop` | daemon lifecycle | pid, control, code (start: its code version, `restart.md`; previous_end and previous_error when the run before ended without `daemon_stop`); running and staging items at stop, note; stop `reason` (`signal`: a `stop: daemon` signal, with its paths and by; `interrupt`: Ctrl+C; `error`: three ticks in a row failed on `OSError`, with error) |
| `daemon_restart` | the old daemon restarts itself on a code change or a `restart: daemon` (`restart.md`); the new one logs `daemon_start` | reason (`code changed: <old sha> → <new sha> <subject>`, or `asked by <by> (restart: daemon)`, paths), from, to (`<src tree id> <pyproject blob id>`), pid, new_pid, running, staging, note |
| `daemon_died` | at start: the last daemon didn't stop cleanly (red) | pid, started, last_beat, last_beat_clock, gap, note, memory (its last sample: at, level, commit, limit, free), running; windows (the System log's reason, e.g. an update restart: `memory.md`); error and where (the exception that ended it, from its `daemon.json`, else a traceback ending `daemon.out.log`) |
| `load_high` | under `load_warn_free_threads` (2) free for 3 samples and `load_warn_seconds` (180), again every `load_tell_minutes` (15) while it lasts (`memory.md`); inbox only, no toast; messages only an item that is a real share of the load (40%), once a stretch | free, keep, items (told now), causes (items that are a real share), load, caution |
| `memory` / `memory_critical` | the memory level changed (`memory_critical`, red: to critical) | level, was, commit, limit (GiB), percent, free (GiB), top (item, kind, count, private_mb), others (name, count, private_mb), load (cpu, top: who, cpu, item, of; `memory.md`), action |
| `reaped` | processes an item left in its worktree were killed | context, processes (pid, name, kind, private_mb), private_mb |
| `pruned` | the disk sweep removed a reviewed kept worktree's build output (item, repo) or old farm jobs, bundles or trees (`retention.md`) | what; path, dirs (relative → bytes) / removed, names, kept, kept_bytes; bytes |
| `enqueue` | an item is first seen in `queue/` | its front-matter fields (`paths` as `paths_declared`, `resume` as `resume_of`; not `remote`: `start`); `renumbered_from` and `number_taken_by` (its file's number was in use: renamed, `items.md`); `reordered_from`, `reorder` (renamed by that `reorder` event, whose `via` it carries: no receipt, not a planner write); `shares_number` (older logs: other items with its number); starts (when it will start and why: `receipts.md`); parked (the parked edits it will carry as the queue stands); warning (a `depends_on` that can't be met) |
| `edited` | a queued item's file changed before it launched (it runs the new text) | staged (its stage is discarded and redone); amendments (ids still standing); launching (the write landed mid-launch, which was undone); starts (only when the rewrite moved its start); warning; changes (what changed, `items.md`); choices (a saved picker it now carries); identical (the same bytes written again: nothing changed) |
| `invalid` | (red) bad item, signal, stray queue folder, bad config, a queue file written for an item that already launched (set aside as `.md.bad`) | error, path; `applied` (lines already applied) for a part-applied signal |
| `hold` | a queue head cannot run, an item is set aside (its dependency cancelled), or a merge waits (reason changed) | reason; merge; alone (only this item holds) |
| `setup` | a setup runner spawned (`executors.md`, *Setup*); paths: the setup log | commands, pid, stage (true for a stage's setup) |
| `start` | executor launched | session_id, pid, deadline, port, worktree, branch; resumed, landed (a staged item); setup_seconds; template, template_version, notes (a template item; a cleanup's notes); alongside (its line), beside (ids executing or in setup in its repo then; `scheduling.md`); resume_of, resume_session (`resume.md`); parked (the parked edits it carries: `parked.md`); model (the id it ran on: `executors.md`, *Model*; also on `stage`, `resolve`, `finish`); error (launch failed, setup included) |
| `stage` | a blocked queue head launched read-only | session_id, pid, worktree, deadline; setup_seconds |
| `staged` | the stage finished cleanly | session_id, worktree, plan (first 500 chars), cost_usd, spend, questions (its plan's `Questions:` or `## Questions`, `questions.md`), questions_parsed (their count) |
| `worktree` | created, linked (shared folders after setup), moved (a stage to current main), removed (merged), kept (red), discarded | action, branch, base, note (a shared folder created; `leftover removed on retry`) |
| `merge` | an item's branch landed on main | branch, sha (main after), commits (the item's own: pre-merge main to sha), note; resolved (prose a merge executor fixed); regenerated; squashed (commits folded in) |
| `api_retry` | an executor exited on an API failure and waits (`waiting`), its session resumed (`resumed`), or a `retry:` resumed a red item (`retry`; `api-retry.md`) | state, attempt, of, at, error, session_id; usage_limit, reset (a usage-limit wait); pid, deadline (resumed, retry); by, model (retry) |
| `land` | a `land:` began, then landed | state, branch; sha, commits, note, resolved, squashed, hashes; parked_done (its done parked edits, out of `parked/` again) |
| `resolve` | the rebase stopped on prose files only; a merge executor resolves them | files, step, commit (the one being replayed), session_id, pid, deadline, note |
| `regenerate` | stopped on generated files only (`merge-conflicts.md`) | branch, files, command, test, step, note |
| `conflict` | the rebase onto main conflicted, or its merge executor or regenerate failed (red) | branch, files, error, note; resolver, regen_log (their logs); land (a `land:`) |
| `checkout_dirty` | a fast-forward of the main checkout failed part-way and left changes that are not the branch's, so nothing was put back (red; the merge holds: `worktrees.md`) | branch, files (the paths not the branch's), error, note |
| `paths_violation` | the branch changed files outside `paths` (red) | files, paths_declared |
| `adopt` | restart found the executor (or stage: `stage: true`) alive | pid, session_id |
| `recover` | restart found it finished while the daemon was down, a merge to resume, or a cut-off run resumed (`restart.md`) | note; continued, pid, cut, why, deadline |
| `requeue` | restart found it never launched, or mid-setup | reason |
| `kill` | max_hours reached, or with none set the backstop (`backstop_hours`), a hung wait the interrupt didn't end, or a stuck item (red) | pid, reason (`daemon.kill_what`) |
| `stuck_kill` | a watch's `stuck:` tell, no progress line in `watch_stuck_minutes`: killed red (`night-shift.md`, *Stuck*) | tell, minutes, note |
| `hung_wait` | a lead's `wait`/`wait_for` open 30+ min (`hung-wait.md`) | action (`interrupt`: its MCP server stopped; `kill`), tool, minutes, servers, note |
| `finish` | item done (after its merge, when it had one) | status, report_status, reasons, blocks, carry, slow, friction, warnings, partial and bars (as written, or null), matt_on (what each `partial:` part names; null with no `matt:` part), pick (`<repo>/<path>` or null; picks: all if several), parked_done, parked_back (its parked edits), session_id, exit_code, cost_usd (a resume item's: its fork's), spend, findings, diff_review, friction_min, friction_over, friction_was (`stats.md`), api_tries, retried (`api-retry.md`), model (models: each in order, after a `retry: … model:`), farm (remote/local shards), turns, branch, merged, needs_planner, after_red; status_note (its status line's rest); emergency (its response); conductor (own red, landed); early_partial (minutes left at a time item's early `partial:` for time); audit (kept notes), template, resume_of |
| `audit_used` | a cleanup (or general cleanup) concluded, not red: the audit notes it acted on; or an `audit_used:` signal (no item, `by`) | notes (item ids); paths (their files) |
| `red` | the item's status is red | reasons, after_red; external_data (its kept branch); emergency (the `E<n>_emergency` its hold waits on) |
| `emergency` | an emergency response queued for a red, and its verdict carried out (`emergency.md`); item: the red one | er, state (`queued`, `landing`, `landed`, `released`, `held`, `moot`), mode and behind (queued), diagnosis, sha (landed), note |
| `tamper` | control folder changed during an executor's window (red) | changes, concurrent, found (the check that saw it); attributed (with several running: those whose own tool calls named a changed path, the only ones that end red; empty: all do; `control-folder.md`); by (the calls or processes that did it, up to 4); restore_failed (the revert failed; retried each tick) |
| `drift` | control folder changed with no executor running, or by conductor's own git | changes, note; own |
| `repo_renamed` | `conductor rename-repo` gave a repo a new key; every earlier row now names the new one (`rename-repo.md`) | old, new, path, moved, sha, by |
| `request` / `request_failed` | a request applied or rejected (none while it waits for targets) | request, message, targets, no_change (it committed nothing), identical (every target matched HEAD after the wait), state_kb + fold (`state.md` left past budget), over (`paged.md`/`habits.md` past theirs: [KB, budget]) / error; restore_failed (putting the folder back failed too; retried each tick) |
| `request_stale` | a request folder with no `request.md`, untouched an hour, moved to `requests/stale/`; paths: from, to | request, files |
| `commit` | conductor committed the control folder, or an item committed in its repo; an item's is logged as it ends, dated by the commit's own time, so ids, not times, give log order | scope, sha, subject; happened (the commit's own time), branch (in a worktree) |
| `read` / `clear` | signals, or a `closeout:` request | through; session (a `session:` signal's checkpoint id); closeout (the request's name) / repo; note (a `land:`) |
| `reviewed` | a `reviewed:` signal marked a finished item's report as acted on | finish (its event id), status, by; hashes (`report`, `audit`: sha256 or null); questions_closed (ids it settled) |
| `report_changed` | a reviewed report or its `.audit.md` changed since its `reviewed` (or last `report_changed`): unreviewed again (`inbox.md`) | files (`report`, `audit`: what differs from the review), reviewed (its id), hashes; opened, opened_by (the latest `session_opened` since it finished) |
| `exception` | `exception:`: an old session writes for 30 min (`stale-sessions.md`) | session, words, minutes, by |
| `session_opened` | a `session_opened:` signal: a finished item's session opened by the app's Terminal or `conductor open` | session_id, by |
| `review` | a `review:` signal wrote `review.md`; paths: the signal, `review.md`; item: the ref's (none for `all`) | which (`all` or the item id), items (inlined, oldest first), conductor (conductor reports inlined), by |
| `checkpoint` | a `checkpoint:` (or `session:`) signal started a new session view (its id is its number) | label, by; session (`session.md`, from a `session:` signal) |
| `progress` | the executor called `progress` | seq, at, note (absent on an outline-only line), eta, done, remaining, outline ([{title, eta, done}]); grace (held, landed, passed); reply_to (the tell or running amendment it answers) |
| `tell` | a `tell:` (or `outline:`) signal queued a message for a running executor (event id = message id); `by: conductor` for a memory, load or started-beside message | text, by; outline_request (an `outline:` signal's fixed request); beside; waiting_on (the open question its `ask` hands back for: `questions.md`; `answers` in older logs); pause, resume, extend; stuck (a watch's `stuck:`, `night-shift.md`) |
| `delivered` | the message or amendment reached the executor | tell or amend, via (`hook`, `stop`; an amendment also `prompt`/`resume`; `progress` in older logs), text, waited_seconds, after_seq (progress lines by then); kept (an amendment's `.amend.md`) |
| `amended` | an amend file was taken (the event id is the amendment's number) | text, by, state (`queued`/`staging`/`staged`/`running`), delivery, answers (staging questions it closed; `questions.md`), stage_questions, open_numbers, open_questions |
| `planner_write` | the MCP server wrote a proposed item or parked file (which log no event of their own); not in the inbox | what (`proposed`, `parked`; `backlog` in older logs), via; paths: the file |
| `memory_note` | the daemon changed an executor memory note on the planner's `memory_note` request (`memory-notes.md`) | repo, note, op (`write`, `edit`, `delete`), path, result, via; paths: the request |
| `memory_refused` | a `memory_note` request not carried out (nothing written) | reason; paths: the request |
| `parked_edit` | a `park:` line added, removed or replaced a parked edit (`parked.md`) | repo, op (`add`, `remove`, `replace`), was, line, waiting (every line after), by; paths: the signal |
| `amend_refused` | an amend file for a merging or finished item, or empty or unreadable (red; the file stays) | state, reason, path, hash, by |
| `run_start` / `run_ready` / `run_open` / `run_stop` | a run target or tool (`tool: true`) started (or was already starting: `reused`), answered, had its URL opened, was stopped (or restarted: its repo's HEAD moved since it started); a job (`job: true`, `run-targets.md`) is "ready" when its command succeeded | target; pid, command, cwd (`reused`: note) / waited_seconds / url, opened / note |
| `run_failed` | a run target or tool (`tool: true`) never came up, a job's command failed or outran `ready_seconds`, or its URL could not be opened (red; holds no queue) | target, error, log_tail |
| `pick_open` | a `pick:` signal (or `conductor pick`) served a manifest and opened its page; item: the latest finish that named it, if any | name, manifest, url, opened (false: the browser reported it did not open); by |
| `pick_saved` | Matt saved a picker; paths: its choices file; no `by` (the page has no identity) | name, manifest, changed, notes, rows |
| `pick_command` | a saved picker's `on_pick` ended (`read-picks.md`); paths: its output file | name, repo, command, exit, timed_out, error, seconds, lines, cut |
| `pick_failed` | the browser raised, `conductor pick` refused the manifest, or its server could not start (red; holds no queue) | manifest, name, url, error; by |
| `pick_retired` | a picker's files were moved to its repo's `_to_delete/` (`picks-after.md`) | name, manifest, moved, to (its `_to_delete/<date>/<name>`, when any moved), kept (picked, tracked, or another live picker's); later (the round saved) or by. In older logs: `deleted` |
| `to_delete_purged` | dated folders past `to_delete_days` deleted from a repo's `_to_delete/` (`picks-after.md`) | removed (repo-relative folders), days, at (`daemon start` or `disk cleanup`) |
| `opened` | an `open:` signal (or `conductor open-path`) launched its action | verb, path or url; by |
| `open_refused` | an `open:` target failed its check (not red; the signal file goes on) | verb, target (as given), reason; by |
| `notify` | a `notify:` signal or a watch's (toasts unless a watch's without `urgent`) | text, by; item, urgent, held_tell |
| `approve` | a `proposed/` item moved into its queue | item, from |
| `cancel` | a queued or proposed item set aside in `.conductor/cancelled/` | from (`queue`/`proposed`), kept; dependents and warning (queued items that depend on it); retro_of (a retro conductor queued: never queued again, `retros.md`) |
| `reorder` | items of a queue (repo) or of `proposed` renumbered | before, after (names in queue order); note (finished after a restart) |
| any signal-caused event | a signal file had `by:` | by |
| `ask` | a question file appeared | question (id), text, block, default, deadline, deadline_clock; design (held for Matt, `questions.md`); overrides_prompt (its first line's flag, here and on the question's later events: `questions.md`) |
| `answer` | answered before it resolved | question, text, outcome, reason, waited_seconds, deadline (moved, when blocking); by (the answer file's `by:`) |
| `default` | the default deadline passed unanswered | question, text (the default), outcome, reason, waited_seconds |
| `late` | an answer file after a default or close | question, text, outcome, note; by |
| `question_closed` | resolved with no answer: item finished, the tool call cancelled, a message answered it (`by_message`), or its finished item's report was reviewed (`reviewed`, its default as text) | question, text, outcome, reason, waited_seconds |
| `queue_empty` | an item finished and its repo has nothing queued or running (no toast: the finish's says it) | last |
| `watch_flag` | the night shift's check flagged something (`night-shift.md`) | flag (`quiet`, `eta`, `question`, `blocked`, `memory`, `run_failed`; `backlog` in older logs), key, text; watch (`skipped: <why>` for a stall no watch looked at) |
| `watch_answer` | a watch's `answer:` action answered a question | question, text, source, watch |
| `pause` / `resume` | a `pause:` / `resume:` signal (`night-shift.md`, *Pause*) | repo; items, by; paused_seconds (resume) |
| `extend` | an `extend:` signal gave a running item a new time limit (`signals.md`) | max_hours, was_hours, deadline, was, by |
| `watch` | conductor queued a watch item | reason, flags (their keys), file, by |
| `retro` | a self-audit queued (`retros.md`) | of, why, file, by |
| `retro_skip` | a `partial` whose every unmet bar waits on Matt queued no retro (`retros.md`) | waits (each `matt:` part with `(on <what it names>)`), by |
| `backlog_draw`, `backlog_sleep`, `autopilot` | old logs only (`stats` reads `backlog_draw`) | from, full_length, night, by; key, reason, until, spent_hours, budget_hours; mode, was, by |
| `model` | a `model:` signal set the machine-wide model (`executors.md`, *Model*); the file holds it, not this log | model (`opus`, `fable`), model_id, was, by |
| `ack` | `ack: invalid` (`signals.md`) | what, events (`invalid` ids), by |
| `push` | main was pushed to the remote (`push.md`); repo: none for the control folder | target (repo or `.control`), remote, branch, sha, why (`merge`, `start`, `signal`, `closeout`, `commit`), up_to_date, recovered (the first success after a failure) |
| `push_failed` | a push failed, once per failure (an automatic retry of the same one logs nothing) | target, remote, branch, why, error, signature, output (git's last lines), rejected (the remote moved on: never forced) |
| `closeout_push` | every push a `closeout:` request started is done | request, pushed, failed |
| `config_reload`, `warning` | config applied / worth a note, not red; the note says what (e.g. a runtime path not ignored; a failed toast, `open:` launch, self-restart, tick, memory sample, log compaction or night shift; a stage discarded; a worktree not removed; a main checkout restored; a report unreviewed at a checkpoint or re-reviewed; an undelivered message, a `tell:` or amend file naming no live item; a signal cut by a crash; a daemon under Claude Code; a watch's action not done; a bad `[remote]`; an optional tick check that raised, once per check and kind) | note; check, error, where (an optional check's); checkpoint, finish (unreviewed at a checkpoint); applied (a part-applied signal); amend, tell (never delivered); verb, target (an `open:` launch); action (a watch's); item, branch, files (a restored checkout) |
