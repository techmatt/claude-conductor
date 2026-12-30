# claude-conductor

Conductor is a daemon that runs queued Claude Code prompts for one project. It is
pointed at the project's **control folder**, runs approved prompts from per-repo
queues as headless `claude -p` sessions (each in its own git worktree, merged into
`main` when it finishes; one at a time per repo unless an item is readonly or
`alongside`), and records everything in an append-only event log from which the inbox and
every other view is derived.

`planner.md` is how a planner session uses it, through conductor's MCP tools (`docs/mcp.md`;
rare ops in `planner-vocab.md`, the file-bridge fallback in `planner-bridge.md`);
`claude-ai-new-project.md` is how a project is started, parked and resumed. This file and
`docs/` are how conductor works: the canon for commands, file formats, fields and event
kinds, a topic per file. `CLEANUP.md` is the maintenance pass, with each file's size budget.

## Install and run

```
uv sync
uv run conductor init <control folder> --project NAME --repo NAME=PATH [--repo …]
uv run conductor run --detach <control folder>   # the daemon, detached (or the app's Start daemon)
uv run conductor app [<control folder> …]        # the desktop app (docs/app.md)
```

Every command and flag, `--since`'s forms and the control folder's default:
`docs/commands.md`. Stopping the daemon does **not** stop executors (the next start
adopts them); a **tree** kill does, so never start it as a Claude Code background
command (`docs/restart.md`).

## Topics

| File | What it covers |
|---|---|
| `docs/commands.md` | Every `conductor` command and flag; `--since`; the default control folder |
| `docs/control-folder.md` | Layout, `.gitignore`, `conductor.toml`, `conductor init` |
| `docs/guard.md` | The control-folder guard: snapshot, drift, tamper, index races and failed rollbacks |
| `docs/requests.md` | Planner requests: applying, waits, failures and order, edit blocks, deletes |
| `docs/rename-repo.md` | `conductor rename-repo` |
| `docs/runtime.md` | The `.conductor/` folder: lock, heartbeat, journals, scratch |
| `docs/retention.md` | Disk retention: kept worktrees' build output, old transcripts, farm jobs, bundles, trees; `conductor prune` |
| `docs/items.md` | Queue items: front-matter, rewriting, `depends_on`, max_hours; legacy `paths:` concurrency and prose files |
| `docs/scheduling.md` | When an item starts: NNN order, holds, readonly and `alongside` items, exclusive templates |
| `docs/worktrees.md` | Per-item worktrees, merges, leftovers; staging |
| `docs/merge-conflicts.md` | Conflicts settled on landing |
| `docs/push.md` | Pushing main and the control folder, `push:`, closeout; failures |
| `docs/executors.md` | Launching an executor: MCP and settings files, `wait_for`, delivery, long calls, setup, subagents' model and cache |
| `docs/hung-wait.md` | A `wait`/`wait_for` that never returns: its cause, the supervisor, interrupt and kill |
| `docs/preambles.md` | What it is told: the full, light or watch preamble and its optional blocks, kept as text in `templates/preambles/`; port and scratch |
| `docs/hooks.md` | The PreToolUse hook; the rule ledger's legend and its hooked rules |
| `docs/preamble-rules.md` | The rule ledger's rules left as preamble text, and those dropped |
| `docs/reports.md` | The report's header, an item's outcome, and reviewing it (`reviewed:`, `review:`) |
| `docs/logs.md` | Run logs: compaction and gzip |
| `docs/ultracode.md` | `ultracode: true`: how it turns on |
| `docs/templates.md` | Audit notes and the conductor-owned templates (the cleanups, bug hunt, self audit, watch) |
| `docs/night-shift.md` | Stall check, watch item, stuck kill, pause, the night window |
| `docs/emergency.md` | An item-level red's `E<n>_emergency` item: land, release or hold |
| `docs/api-retry.md` | API outages: an executor's API failure retried in its own session; `retry:` |
| `docs/resume.md` | Resume items: asking a finished item's own session (forked); self-audit |
| `docs/retros.md` | Workflow retros: when one is due, conductor queuing it, the digest's line |
| `docs/warnings.md` | A report's `warnings:` line: a project's own checks, where warnings show |
| `docs/questions.md` | The `ask` tool, answers, defaults, blocking questions |
| `docs/progress.md` | `progress`, outlines, messages (`tell:`), short calls, amendments, opening a finished session |
| `docs/signals.md` | Every signal verb; how a signal file applies |
| `docs/open.md` | Desktop: `open:` (paths, URLs), `notify:` toasts |
| `docs/held-items.md` | Held (`proposed/`) items: amending one, `waits_for` |
| `docs/stale-sessions.md` | A closed or superseded planner session's writes refused; the `session` argument, `exception:` |
| `docs/receipts.md` | Each planner write's receipt: where, what it says, how long it lives |
| `docs/inbox.md` | Checkpoints, the `session.md` and `review.md` digests, `inbox.md` |
| `docs/toasts.md` | Desktop toasts: what toasts, what is panel only, coalescing |
| `docs/run-targets.md` | `[run.<name>]` targets: start, open, stop |
| `docs/images.md` | Matt's pictures for executors: `images/`, an item's or amendment's `images:` |
| `docs/picks.md` | Picker manifests, picker server and page, saved choices |
| `docs/picks-after.md` | After a save: pending pickers, retiring a round, `needs_pick` items |
| `docs/remote-workers.md` | Remote workers: `[remote]`, `farm-seeds`, local-remote worker, removal |
| `docs/remote-trust.md` | Remote workers' trust gate, bundles and provenance |
| `docs/farm-seeds.md` | `farm-seeds`: the commit it runs from, its dirty-tree warning, a failed shard's cause, `--cancel` and stop signals |
| `docs/remote-status.md` | The worker page; the app's chip, Workers tab |
| `docs/remote-url.md` | The one worker URL: PC name, hidden token, handover |
| `docs/remote-diag.md` | `remote-diag.md`, steps, page logs |
| `docs/remote-placement.md` | Who runs a shard; `main_slots`; leases |
| `docs/remote-cores.md` | A browser's core count |
| `docs/parked.md` | Parked edits: `parked/<repo>.md`, which item carries them, what goes back |
| `docs/memory-notes.md` | Executor memory notes under `~/.claude`: the planner's `memory_note`, applied by the daemon |
| `docs/memory.md` | Memory and load sampling, pressure levels, launch guard, leftover reaper, a daemon's death |
| `docs/app.md` | The desktop app: one per user, what it reads and writes, header, actions, project tools, tray |
| `docs/app-status.md` | The app's icon, tab motion, window title, tray and toast clicks |
| `docs/app-panels.md` | The app's tabs: Repos (with the Conversation view), Questions, Events, Proposed, Workers |
| `docs/mcp.md` | `conductor mcp`, the planner's tools: each write and its receipt, attribution, reads, reach, registration, the self-check |
| `docs/edit-state-mixed.md` | `sections`, `bullets`, `edits` and `append` in one `edit_state` call: order, all or nothing, clashes |
| `docs/read-repo.md` | `read` `repo`: a code repo's tracked files, read-only; JSON records by `fields` or `match` |
| `docs/read-items.md` | `read` `progress`, `item`, `file`; `match` finding a paragraph |
| `docs/read-picks.md` | `read` `picks` (compact), `kept`; a picker's `on_pick` command |
| `docs/mcp-launcher.md` | The MCP launcher: calls sent together, the call budget, the traffic log |
| `docs/events.md` | `events.db` and every event kind with its detail |
| `docs/stats.md` | `conductor stats`: items per week and model, spend by kind and token part, safety yield, conductor's own $, corrections, planner writes per session |
| `docs/restart.md` | The restart rule, self-restart on a code change; process groups, detached launches |
| `docs/daemon-state.md` | The daemon's fields: which mixin writes each, which share writers, `holds` |
| `docs/development.md` | The test suite, its lanes and the fake executor |
| `docs/known-limits.md` | Accepted gaps, by area |
| `docs/unseen-live.md` | Shipped and tested, not yet seen working on a real project |
