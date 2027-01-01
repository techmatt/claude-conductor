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

**`wait_for`** (`mcp__conductor__wait_for`) replaces hand-written polls.

```
wait_for(path | pid | log + line [fail?, fresh?], pid?, every?, minutes?)    # every: 50 s; minutes: at most and by default 20
```

It returns when `path` exists, `pid` exits, or a line matching the regular expression
`line` is in `log` (lines already there count; a UTF-16 log reads fine, and color codes are
stripped before matching), saying what
changed; a relative path is the working directory's (`--workdir`). With `fresh: true` only
lines this session's earlier `wait_for` on that log hasn't read count (a hit stops reading
just after its line), and on the first such call, only lines written after it. A log that shrank
(rewritten) is read from its top again. A `log` wait also ends on
a line matching `fail` (default `waitfor.FAIL_DEFAULT`, failure lines: `panicked`, a line
starting `error`, `error:` / `error[E…]:`, an `XxxError`, `FAILED`, a line starting `ERROR`, a
traceback; `""` turns it off), `line` winning
on one line that matches both; the result says to narrow `fail` if the line is harmless, since
the same call would stop on it again. A `pid` beside `path` or `log` is the process doing the
work: its exit ends the wait with how things stand. A `log` that `start` opened needs no `pid`:
its newest job counts as if given (not once a later command redirects into that log), and when
it ends without `line` the return has its exit code and the log's last lines. A log that still
doesn't exist after 45 s (`waitfor.MISSING_SECONDS`; seen at the second look, 50 s) ends the wait when nothing is known
to be writing it: no running `start` job, subagent or Workflow, and no background shell command
naming it. One that exists is waited for, however quiet. After `minutes` it says
how things stand: `path` not there, `pid` running, or `log`'s size, age and last line. The target
is checked every `every` seconds, the item's mailbox every second, so a message ends the
wait at once and the hook after the call delivers it; each mail file does that once, so a
helper's call can't spin (`ask`'s rule). `agent` (a subagent's id, or `any`), alone or beside
another target, waits on a background subagent: the executor's
`SubagentStop` hook (`talk.py subagent`) appends a line to
`.conductor/touch/<repo>__<NNN_name>.subagents.jsonl`, and a wait returns for a line it names
written after it began (`Subagent <id> (<type>) finished after Ns: …`; an id prefix of 6+
characters matches), or at once for an agent that had already finished and isn't running again
(beside another target, once per finish); SendMessage resumes it, and the next wait is for its
next finish. `any` with none running returns at once, except beside another target or once the
session has launched a Workflow, whose agents come and go. Who runs is known from
`<repo>__<NNN_name>.launches.jsonl` (`launched.py`: the `SubagentStart` hook, which fires on a
resume too, and the message hook on `Agent`, `SendMessage` and `TaskStop`; probed in 2.1.358); an agent
cut off with its session counts as running. No other subagent ends a wait; those finishing
during it are named in its return (`Meanwhile N subagent(s) finished: …`). Claude Code
2.1.326 runs that hook as a background subagent ends, while the lead is inside another call. `pid` is a Windows pid: Git Bash's `$!` is not one,
so a bash job waits on a `log` line or a marker `path`, or is launched with `start`. A `wait_for` counts as one tool call
and pings as `ask` does (*Long tool calls*). Code: `waitfor.py`, `launched.py`, `ask_server.py`.

**A hung wait**, one open 30+ min, is sent a message, interrupted, then killed: `hung-wait.md`.

**`start`** (`mcp__conductor__start`) launches a long job that must outlive its shell:
a Git Bash `&` (or `nohup`, or a `run_in_background` command) dies when Claude Code ends or
reaps that shell. `start(command, log?, cwd?)` runs `command` through Git
Bash (`procs.git_bash`: `CLAUDE_CODE_GIT_BASH_PATH`, else beside `git`, never System32's WSL
`bash`; `/bin/sh` elsewhere) via `procs.spawn_detached`: a launcher that exits at once, own
process group, out of the job object where allowed, below-normal priority, stdin closed, in
the working directory or `cwd`, a folder under it (a shell's own `cd` never carries over), output to `log`, relative to
the working directory either way, (default `out/<item>/<first word>-<HHMMSS>.log`). The log
is always fresh: a file already at that path moves aside to `<stem>.<MMDD-HHMMSS of its mtime><suffix>`, and the return says so.
It returns at once with the Windows pid for `wait_for`. Its cwd is the worktree and its
parent is gone, so the end-of-item reap (`procs.strays`) and the memory scan both count it.
Its whole group is held: on Windows it starts suspended and
joins a job of its own (nested in the executor's) before it runs, the server holding the job;
elsewhere its own session is its process group. **`stop(pid)`** (`mcp__conductor__stop`) ends
that group (the job terminated; elsewhere SIGTERM, then SIGKILL after 5 s), orphans included,
and returns once nothing is left, or names what survived (an error). A pid `start` didn't start
this session gets a tree kill, and the return says orphans are out of reach. `wait_for(pid)` on
a started pid counts it running while anything in its group still works, then says its exit
code (Windows only: "pid N has exited with code 0"). What the job leaves behind holds no wait
when it is an MSVC helper (`waitfor.HELPERS`: `vctip.exe`, `mspdbsrv.exe`) or, all of it
together, used no CPU or disk for 45 s (`IDLE_SECONDS`): "it left python.exe, idle, which
`stop` ends". So a child that only sleeps for longer than that is taken as idle. The tool text and the
preamble (*Short calls*, *Servers*) say to stop it with `stop`, never `kill`/`taskkill`.

The `--mcp-config` names one stdio server, `conductor`, run by the daemon's own Python
(`python -m conductor.ask_server --control … --item … --default-minutes … --session-id …
--workdir …`); its tools are `ask` (`questions.md`), `progress` (`progress.md`), `wait` (a
paused item), `wait_for`, `start` and `stop`. The
`--settings` file holds the PostToolUse message hook and the PreToolUse hook (*Short calls*, `progress.md`; the agent cap and preamble-rule denials, `hooks.md`), the `SessionStart` hook on `compact` (`talk.compacted`: after a compaction it names the prompt file to read again, `.stage.prompt.md`
first for a staged item, and the delivered amendments' `.amend.md`), the `Stop` hook (design
grace: `questions.md`), and
`"ultracode": true` for an `ultracode` item. A stage gets neither file.

**Delivery.** The message hook (`progress.md`) runs after every tool call, a
subagent's too, and delivers only on the lead's: a helper reads it as injected text. Probed in 2.1.305 (`claude -p`, a hook
dumping its stdin): a subagent's call adds `agent_id` and `agent_type`; the lead's
(its `Agent` call included) has neither, and both share `session_id` and
`transcript_path`. A non-empty `agent_id` takes nothing and prints nothing: the mail
stays pending, no `delivered`, and the lead's next call delivers it
(`talk.subagent_call`). `agent_type` alone (`--agent` sessions) and unreadable input
count as the lead's. The `progress` tool hands out no mail: its server can't tell who
called, and the hook right after it can (`matcher: ""` covers MCP tools). The context
says it is Matt, the operator, through conductor's channel the preamble names, and tells
a helper that sees it anyway to pass it up word for word. It also says that a
message changing the executor's base (a rule, a card or a stage out or in) means a lever or
pick chosen on earlier reads gets one re-read on the new base before it ships, named in the
report: conductor can't tell which messages do, so every one carries it.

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
conductor's own venv (`procs.child_env`): `VIRTUAL_ENV` goes and PATH loses every
entry inside `sys.prefix`, since `uv run` put it first and an executor's plain `python` was
conductor's, without the repo's Pillow or ruff. Conductor's own children name `sys.executable` outright.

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
setup; one setup made is kept in the worktree,
unshared, with a `warning` (`worktrees.md`, *Untracked state*). So a folder setup creates is
shared only once it exists in the main checkout (run setup there once), and then setup must
tolerate an existing folder or link at that path.

## Model

Which Claude model a new session runs on is one setting for the whole machine,
`opus` (the default) or `fable`, in `~/.conductor/model.json` (`$CONDUCTOR_MODEL_FILE`
names another; the test suite's). `models.py`'s `MODELS` table maps each name to a full id
(`opus` → `claude-opus-5-6`, `fable` → `claude-fable-5-2`): when a model ships, that table is
the one place to change (`PRICES` beside it gains the id: `stats.md`, *Tokens*). Claude Code's
own aliases (`--model opus`, `--model fable`) resolve to the latest too (its `--help`, 2.1.328); conductor passes the full id so the id a run records
says exactly what ran.

Every daemon reads the setting at each launch of a **new** session: an item, a stage, a watch,
a merge executor. The id is fixed in the run record (`model`) then, and
every later launch of that session passes it again: a staged item resumed at launch (switching
would re-bill the stage's context uncached), an API-wait or `retry:` resume (`api-retry.md`),
a machine-restart resume (`restart.md`). A fork (an `ask`, a post-audit, a workflow retro:
`resume.md`) takes its source session's model (the source's `finish` or `start` event). A run or stage that recorded none
passes no `--model`. Subagents and Workflow agents run on Opus (*Subagents*). Two
overrides, for a session stopped by its model's usage limit: `retry: <item> model: opus`
(`api-retry.md`) and a resume item's `model:` front-matter (`resume.md`).

Set it with the app's **Model** button (toolbar and tray, `app.md`) or a `model: opus|fable`
signal to any project (`signals.md`; its receipt says what it is now). The `start`, `stage`,
`resolve` and `finish` events carry `model`, the report gets a `model: <id>` line after its
header (`reports.md`), and *Now* in the inbox, `session.md` and `review.md` names the setting;
a running item on another model says `(on <Model>)` there.

## Subagents

Every session conductor launches gets `executor.SUBAGENT_ENV`, by environment since a
stage and a merge executor get no `--settings`. `CLAUDE_CODE_SUBAGENT_MODEL=opus` with
`CLAUDE_CODE_SUBAGENT_MODEL_FORCE=1` (2.1.257+): every subagent and Workflow agent runs on Opus,
not the lead's model (a Fable price doubles), and a per-call `model` is ignored; a fork keeps
the lead's, sharing its cache. `CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL=5m` (`5m` or `1h`, 2.1.242+): it
governs only requests outside the main conversation, so the lead keeps its 1 hour. Most helpers live
under five minutes and a 1-hour write costs 1.6× a 5-minute one; a helper's cache lapses after 5 idle
minutes and each gap rewrites its context. So a wait over a few minutes belongs to the lead (both preambles, *Short calls*).
Probed (2.1.349, Fable lead): general-purpose, Explore and a Workflow agent on Opus.
Probed at `5m` (2.1.356): a helper's writes all 5-minute, the lead's all 1-hour.
The alias resolves in Claude Code, not `MODELS`: 2.1.354 gives `claude-opus-5-6`.

The report it ends with, its header and the outcome: `reports.md`.
