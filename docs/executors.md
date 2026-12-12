# Executors

Each item runs as

```
claude -p --dangerously-skip-permissions --output-format stream-json --verbose --session-id <uuid>
       --model <id> --mcp-config reports/<repo>__NNN_name.mcp.json --settings reports/<repo>__NNN_name.settings.json
```

with cwd = the item's worktree (the repo itself when `worktrees = false`) and the
prompt on stdin: a conductor preamble followed by the item body. A staged item is
resumed with `--resume <session id>` instead of `--session-id` (`worktrees.md`, *Staging*; a fork:
`resume.md`). The exact text sent is kept as `reports/<repo>__NNN_name.prompt.md`.

The preamble (watch, light or full), its port and the scope, scratch and load rules every
executor is told: `preambles.md`.

**`wait_for`** (`mcp__conductor__wait_for`) replaces hand-written polls: 109 of
aicomplete 009's 281 turns were 60-second polls, about a third of its cost.

```
wait_for(path | pid | log + line [fail?, fresh?], pid?, every?, minutes?)    # every: 50 s; minutes: at most and by default 20
```

It returns when `path` exists, `pid` exits, or a line matching the regular expression
`line` is in `log` (lines already there count; a UTF-16 log reads fine), saying what
changed; a relative path is the working directory's (`--workdir`). With `fresh: true` only
lines this session's earlier `wait_for` on that log hasn't read count (a hit stops reading
just after its line), and on the first such call, only lines written after it: aicomplete
130's relaunched job's stale `RUN_DONE` ended three waits at once (84). A log that shrank
(rewritten) is read from its top again. A `log` wait also ends on
a line matching `fail` (default `waitfor.FAIL_DEFAULT`, failure lines since 170: `panicked`, a line
starting `error`, `error:` / `error[E…]:`, an `XxxError`, `FAILED`, a line starting `ERROR`, a
traceback; helium-hustle 281 stopped on a passing `..._is_an_error_not_a_panic ... ok`; `""` turns it off), `line` winning
on one line that matches both; the result says to narrow `fail` if the line is harmless, since
the same call would stop on it again. A `pid` beside `path` or `log` is the process doing the
work: its exit ends the wait with how things stand (aicomplete 051: a panic unseen for ~5 min,
waits on an exited script running out at 4 and 11 min). After `minutes` it says
how things stand: `path` not there, `pid` running, or `log`'s size, age and last line. The target
is checked every `every` seconds, the item's mailbox every second, so a message ends the
wait at once and the hook after the call delivers it; each mail file does that once, so a
helper's call can't spin (`ask`'s rule). `agent` (a subagent's id, or `any`), alone or beside
another target, waits on a background subagent (128: helium-hustle 027 and 030 sat 12 and 10
minutes in a wait on a path nothing would write, their reviewer long done): the executor's
`SubagentStop` hook (`talk.py subagent`) appends a line to
`.conductor/touch/<repo>__<NNN_name>.subagents.jsonl`, and a wait returns for a line it names
written after it began (`Subagent <id> (<type>) finished after Ns: …`; an id prefix of 6+
characters matches). Since 151 no other subagent ends a wait (128 ended it on any: a
Workflow's inner agents returned it ~10 times a fan-out, fractals 086, 022); those finishing
during it are named in its return (`Meanwhile N subagent(s) finished: …`). Claude Code
2.1.326 runs that hook as a background subagent ends, while the lead is inside another call. `pid` is a Windows pid: Git Bash's `$!` is not one,
so a bash job waits on a `log` line or a marker `path`, or is launched with `start`. A `wait_for` counts as one tool call
and pings as `ask` does (*Long tool calls*). Code: `waitfor.py`, `ask_server.py`.

**A hung wait** (155: fractals 124 and 125 each sat two hours in `wait_for` after their work
finished, killed at max_hours with nothing committed). The cause: a `git` started from a call's
thread (153's *Landed beside you* line) inherited the server's stdin pipe, and on Windows a
child holding a pipe that another thread is blocked reading stalls at startup until a line
arrives; Claude Code sends none while it waits for the reply. `serve_stdio` (both MCP servers)
now reads a private copy of stdin with fd 0 on the null device, and `git.py` passes
`stdin=DEVNULL`. Three guards stand on top. **Supervisor** (`Server._supervised`): a `wait` or
`wait_for` body runs on its own thread; if it hasn't handed back by its `minutes` plus 60 s
(`HARD_GRACE`), or 10 s (`STUCK_SECONDS`) after a message lands, the supervisor replies for it:
*conductor ended it*, or the message line. **Escalation** (`daemon_hung.py`, every minute): a
lead's `wait`/`wait_for` still open after 30 min (`runlog.open_wait`, from Claude Code's
heartbeats in the run log) is hung, since no healthy wait passes ~21. The daemon stops the item's
conductor MCP server, which ends the call at once with `Error: Connection closed` (probed), and
posts it a message saying its conductor tools are gone, to check with short commands and
finish. If the same call is still open 5 min later, it kills the executor, which finishes red
(`killed: hung in `wait_for` for N min; …`). Each step is a `hung_wait` event (`action`
`interrupt` or `kill`).

**`start`** (`mcp__conductor__start`, 106) launches a long job that must outlive its shell:
a Git Bash `&` (or `nohup`, or a `run_in_background` command) dies when Claude Code ends or
reaps that shell (aicomplete 188's farm). `start(command, log?, cwd?)` runs `command` through Git
Bash (`procs.git_bash`: `CLAUDE_CODE_GIT_BASH_PATH`, else beside `git`, never System32's WSL
`bash`; `/bin/sh` elsewhere) via `procs.spawn_detached`: a launcher that exits at once, own
process group, out of the job object where allowed, below-normal priority, stdin closed, in
the working directory or `cwd`, a folder under it (170: helium-hustle 278's `vite preview` for
`web/` ran in the worktree root; a shell's own `cd` never carries over), output to `log`, relative to
the working directory either way, (default `out/<item>/<first word>-<HHMMSS>.log`). The log
is always fresh (116): a file already at that path (fractals 008's `out/browser.log` opened with
007's rows) moves aside to `<stem>.<MMDD-HHMMSS of its mtime><suffix>`, and the return says so.
It returns at once with the Windows pid for `wait_for`. Its cwd is the worktree and its
parent is gone, so the end-of-item reap (`procs.strays`) and the memory scan both count it.
Its whole group is held (180, geodes 001: an executor's `kill` of the pid ended only its bash
wrapper, and Blender wrote to the same scratch for ~4 min): on Windows it starts suspended and
joins a job of its own (nested in the executor's) before it runs, the server holding the job;
elsewhere its own session is its process group. **`stop(pid)`** (`mcp__conductor__stop`) ends
that group (the job terminated; elsewhere SIGTERM, then SIGKILL after 5 s), orphans included,
and returns once nothing is left, or names what survived (an error). A pid `start` didn't start
this session gets a tree kill, and the return says orphans are out of reach. `wait_for(pid)` on
a started pid counts it running while anything in its group runs ("pid N has exited but 2
process(es) it started still run (blender.exe); `stop` ends them"). The tool text and the
preamble (*Short calls*, *Servers*) say to stop it with `stop`, never `kill`/`taskkill`.

The `--mcp-config` names one stdio server, `conductor`, run by the daemon's own Python
(`python -m conductor.ask_server --control … --item … --default-minutes … --session-id …
--workdir …`); its tools are `ask` (`questions.md`), `progress` (`progress.md`), `wait` (a
paused item), `wait_for`, `start` and `stop`. The
`--settings` file holds the PostToolUse message hook and the PreToolUse hook (*Short calls*, `progress.md`; the agent cap and preamble-rule denials, `hooks.md`), the `SessionStart` hook on `compact` (172,
`talk.compacted`: after a compaction it names the prompt file to read again, `.stage.prompt.md`
first for a staged item, and the delivered amendments' `.amend.md`; fractal-wallpapers 138
parsed its transcript for the prompt's rulings), and
`"ultracode": true` for an `ultracode` item. A stage gets neither file.

**Delivery.** The message hook (`progress.md`) runs after every tool call, a
subagent's too, and delivers only on the lead's: Word Warriors 059 lost amendment #1500
to a helper that read it as injected text. Probed in 2.1.305 (`claude -p`, a hook
dumping its stdin): a subagent's call adds `agent_id` and `agent_type`; the lead's
(its `Agent` call included) has neither, and both share `session_id` and
`transcript_path`. A non-empty `agent_id` takes nothing and prints nothing: the mail
stays pending, no `delivered`, and the lead's next call delivers it
(`talk.subagent_call`). `agent_type` alone (`--agent` sessions) and unreadable input
count as the lead's. The `progress` tool hands out no mail: its server can't tell who
called, and the hook right after it can (`matcher: ""` covers MCP tools). The context
says it is Matt, the operator, through conductor's channel the preamble names, and tells
a helper that sees it anyway to pass it up word for word. Since 110 it also says that a
message changing the executor's base (a rule, a card or a stage out or in) means a lever or
pick chosen on earlier reads gets one re-read on the new base before it ships, named in the
report: conductor can't tell which messages do, so every one carries it (aicomplete 201
shipped two picks read before Annihilate was taken out).

**Long tool calls.** Claude Code (2.1.301) aborts an MCP tool call that sends no
response or progress for 1800s, and `MCP_TOOL_TIMEOUT` does not change that. Two guards
keep a blocking ask alive, each proven alone with a 35-minute call: the server entry carries
`"timeout": 604800000` (7 days in ms), and the ask server sends
`notifications/progress` every 60s against the `progressToken` Claude Code puts in
every call's `_meta`. `"alwaysLoad": true` spares a ToolSearch turn (probed, 2.1.314).

Conductor generates the session id and passes it with `--session-id`, so the id is
known (in `.run.json` and the `start` event) before the executor writes a byte; phase 3
resumes sessions with it. Variables that bind a process to an enclosing Claude Code
session (`CLAUDECODE`, `CLAUDE_CODE_SESSION_ID`, …) are stripped from the executor's
environment, so conductor can be started from inside a Claude Code terminal. So is
conductor's own venv (84, `procs.child_env`): `VIRTUAL_ENV` goes and PATH loses every
entry inside `sys.prefix`, since `uv run` put it first and an executor's plain `python` was
conductor's, without the repo's Pillow or ruff (fractal-website's `builder check` skipped
four checks, website 002 and 005). Conductor's own children name `sys.executable` outright.

stdout (stream-json, one JSON object per line, ending with a `"type": "result"` line)
goes to `reports/<repo>__NNN_name.log`; stderr to `.stderr.log`. Stream-json rather
than plain JSON, so a killed run still leaves its transcript.

**Setup.** A repo's `setup = [...]` commands run after a new worktree is created
(launch or stage) and after a staged worktree moves to current `main` on resume; never
for `worktrees = false`. They run off the daemon loop, in a runner process
(`python -m conductor.setup_run <spec.json>`, started like an executor: own process
group, no window, cwd `.conductor/` so a worktree's modules can't shadow `conductor`),
which the daemon polls each tick, so signals, requests, questions and other repos keep
moving. The runner runs each command in order in the worktree through the shell, each
limited to `setup_minutes`, appending output (its own too) to
`reports/<repo>__NNN_name.setup.log`, and writes its result JSON atomically. Meanwhile
the run record has `phase: setup` (a stage's record `setup.state: running`), the item
holds its repo and named locks, `setup` is logged, and status reads `setup NNN_name
…, pid <runner>` (the inbox's *Now*: `NNN_name (setting up)`; the app: `setting up`;
a stage in setup still shows `staging`). Success starts the executor (`start` or
`stage` gains `setup_seconds`). A failing command, a timeout, a runner that exits
without a result, or setup still running past `max_hours` (`stage_minutes` for a
stage) is a red launch error for a run (`setup 'npm ci' exited 1 (see
code__001_x.setup.log)`, worktree discarded) and discards a stage. Setup time counts
toward those deadlines. Code: `daemon_setup.py` (`SetupMixin`), `setup_run.py`.
In a repo with setup, a `shared` folder missing from the main checkout is linked only after
setup (180, geodes 002: an empty `tools/blender` linked in first, and setup's rename of its
unpacked folder onto that path failed, red at launch); one setup made is kept in the worktree,
unshared, with a `warning` (`worktrees.md`, *Untracked state*). So a folder setup creates is
shared only once it exists in the main checkout (run setup there once), and then setup must
tolerate an existing folder or link at that path.

## Model

Which Claude model a new session runs on is one setting for the whole machine (135),
`opus` (the default) or `fable`, in `~/.conductor/model.json` (`$CONDUCTOR_MODEL_FILE`
names another; the test suite's). `models.py`'s `MODELS` table maps each name to a full id
(`opus` → `claude-opus-5-5`, `fable` → `claude-fable-5-2`): when a model ships, that table is
the one place to change. Claude Code's own aliases (`--model opus`, `--model fable`) resolve
to the latest too (its `--help`, 2.1.328); conductor passes the full id so the id a run records
says exactly what ran.

Every daemon reads the setting at each launch of a **new** session: an item, a stage, a watch,
a merge executor. The id is fixed in the run record (`model`) then, and
every later launch of that session passes it again: a staged item resumed at launch (switching
would re-bill the stage's context uncached), an API-wait or `retry:` resume (`api-retry.md`),
a machine-restart resume (`restart.md`). A fork (an `ask`, a post-audit, a workflow retro:
`resume.md`) takes its source session's model (the source's `finish` or `start` event). A run or stage from before 135 recorded none and
passes no `--model`, as before. Subagents and Workflow agents inherit their lead's. Two
overrides (144), for a session stopped by its model's usage limit: `retry: <item> model: opus`
(`api-retry.md`) and a resume item's `model:` front-matter (`resume.md`).

Set it with the app's **Model** button (toolbar and tray, `app.md`) or a `model: opus|fable`
signal to any project (`signals.md`; its receipt says what it is now). The `start`, `stage`,
`resolve` and `finish` events carry `model`, the report gets a `model: <id>` line after its
header (`reports.md`), and *Now* in the inbox, `session.md` and `review.md` names the setting;
a running item on another model says `(on <Model>)` there.

The report it ends with, its header and the outcome: `reports.md`.
