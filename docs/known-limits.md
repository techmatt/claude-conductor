# Known limits

Gaps nobody plans to fix unless they bite. Each says what would change that. A line that starts biting moves to `HANDOFF.md` *Open* as a bug, or a prompt.

## Queue, items and merges

- **Staged items and late amendments.** A staged item sees amendments only in its resume message (worded as overriding the plan); a stage started after an amendment was written still doesn't see it.
- **Leftover worktrees.** One is retried only at daemon start, before a `disk_cleanup` launches, and when its repo's queue empties (never for the item that just emptied it). If a stray dev server keeps one around, add a periodic retry.
- **`resolve` checks structure, not intent.** The merge executor is checked for markers gone and nothing else touched; whether it kept both sides' intent shows only by reading (in the sandbox it joined two rewrites of one sentence with a semicolon).
- **A stage plan's question with no `?`** parses as none, so it never reaches `questions:` or the start prompt.
- **`external_data` lands only at the end or by `land:`** (105). If it bites: a `land_now` progress field fast-forwarding main to the branch head between steps, refused while another item holds the repo.
- **Hard cases for a code repo's `CLAUDE.md`.** A repo asking for one-line commits conflicts with Claude Code's `Co-Authored-By` trailer.

## Control folder and requests

- **Tamper attribution.** A change is attributed only to an item whose hook saw it name a changed control path. A change made by a script that never names the path, or by a stage or merge executor (no hook), still ends every active item red.

## Executors

- **Messages during a subagent.** A message reaches an executor only after one of the lead's own tool calls ends (an `ask` hands back for one). During a subagent or Workflow call, an idle wait or at the run's end it is logged undelivered. Fallback: stream into `-p --input-format stream-json` stdin (`executors.md`).
- **`ask X` after transcript pruning.** It needs the original's transcript, which Claude Code prunes after `cleanupPeriodDays` (30 by default); then it fails red at launch. `report_changed` checks only reports whose review recorded hashes.
- **A reply is positional.** It is the first `progress` line after a delivery, so a milestone posted first shows as the reply. If that misfires, the preamble could ask for `re #N`.
- **`quiet` counts pipes.** `Tree.writes` counts pipe writes, so a chatty tool looks like work and holds a `quiet` off.
- **A UAC prompt hangs an item invisibly**: the preamble forbids elevation, but nothing flags one. The memory sampler could raise an inbox line while `consent.exe` runs (needs a real prompt to test).
- **Preamble scope over-matches**: *Servers* lands on every full item in some repos, "target" pulls in calibration lines, "candidate" pulls in *Pickers*.
- **No `quiet` for timing work.** A request that holds other runs while one times something was not built; the load line only shows the contention.

## Processes and the daemon

- **Executors are the daemon's own children** (exit codes kept), so a tree kill of the daemon takes them; only an app-started daemon is detached.
- **Reaper matching.** An orphan is matched by its executor's job, else by working folder or command line inside the item's run window. A leftover started while staging is matched only from the launch on, and `worktrees = false` items are never reaped, job or not.
- **Self-restart.** A second commit during a blocked wait is not re-checked (the new daemon runs what is on disk), and the handshake wait (up to 20s) holds the old daemon's loop.
- **A new daemon dying in `startup()` after a restart handover leaves nothing running.** The class is open: the ready file comes before `startup()`, so the old daemon can't fall back.
- **What Claude Code's reaper calls "critically low" is unknown.** After a reap, compare the `daemon_died` event's memory with `memory.jsonl` around it.
- **`OCControl.Service`** (Alienware OC Controls) swings free RAM by ~10 GiB every ~3 minutes on this box, so the default `memory_pressure_free_gb` (3) trips at its peaks under real work. The fix is outside conductor: stop the service or update AWCC.

## Digest and planner rules

- **A hidden red.** A red the planner never saw but wrote `state.md` after is hidden from the digest; *Now* and the app still show its effect.
- **Digest *Other*** still piles up daemon restarts and stage chatter after the last `state.md` request.
- **Reports finished before `reviewed:` existed** have no `reviewed` event: on Corelight they list as unreviewed until marked (**process all**).
- **Deferred design calls** live only in a cleanup report's **Deferred** and, once ruled, `state.md`. Conductor tracks none; a standing inbox section could, if they get lost.
- **Audit notes are uncapped.** A cleanup template inlines every unused audit note into its prompt. If a repo collects dozens, cap the count per cleanup (oldest first). (Repeats are deduped: `templates.md`.)
- **The planner action rules** (signals only from Matt's words, `reviewed:` only inside processing) are rules, not checks.
- **`ask` holds its session for its window** (up to its minutes; a non-blocking `ask` answered later by message is not built: Matt, Dec 18). Start background work first, as the preamble says.
- **Bridge writes carry no session**, so a closed or superseded session writing over the file bridge is not refused (`stale-sessions.md`); the MCP route is.

- **Two chats on one project** are only counted (142). If it bites: a session token.
- **A conductor chat has no session identity**: `start_session("conductor")` opens none, so 193's stale-session refusal leaves it out and its `note` writes are unchecked; Matt's closed-sessions rule rests on the planner alone there. If it bites: give conductor chats a session number.

## Remote workers

- **A browser result refused (HTTP 4xx) is dropped**; its shard waits out its lease (10 min). Rare since 126. If it bites: post `ok: false` after a 4xx.
- **`farm-seeds` keeps no per-worker offered/overtaken tally** in `job.json` (aicomplete 37).

## App and pickers

- **The app's refresh runs on the UI thread.** Run target probes run off it; it still re-reads every `finish`, `red`, `clear` and `reviewed` event. Move it to a worker if it gets sluggish.
- **Only the latest checkpoint shapes the views.** The Repos tab's earlier group shows the 10 newest settled items per repo; older ones are in Events (*since checkpoint* off), `conductor events --since checkpoint N` or `conductor open`.
- **`uv run conductor app` locks `.venv\Scripts\conductor.exe`** while the app is open, so any `pyproject.toml` change makes every `uv run` fail until it closes. `uv run python -m conductor app` would avoid it.
- **A restart loses the picker server's port and token,** so an open picker tab can't save until `pick:` is resent. A fixed port and a token in `.conductor/` would fix it.

## Costs

- **Run logs** are compacted, then gzipped; nothing is dropped. If the gzipped total grows too fast, drop logs of items reviewed long ago.
- **Defender takes ~15-18% of the box through a full test lane**, per process launch; no exclusion covers it, so only fewer spawns would cut it.
- **A Claude Docs tab exported into a prompt costs double tokens** (base64 inline, re-emitted into a shell command). An export saved straight to a file the bridge commits would be cheaper.
