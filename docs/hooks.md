# Hooks and the rule ledger

The executor's PreToolUse hook (`talk.pre_hook`, matcher `talk.PRE_TOOLS`: the shell, file,
Agent/Task and Workflow tools) denies a call that breaks a rule a hook can check cheaply and
reliably, with a one-line `permissionDecisionReason` starting `conductor: refused:` that says
what to do instead; a shell call's adds that nothing in it ran. The checks live in `rules.py` (the agent cap in `fanout.py`); the hook also
caps shell timeouts (`progress.md`, *Short calls*). It runs as
`<python> -m conductor.talk pre --cap <s> --control <folder> [--readonly] [--background=<glob> …]`,
one Python start per matched call. A hook error lets the call through. Checked live: a
real `claude -p` in the sandbox had its `sed -i` and `%TEMP%` Write refused and its heredoc
commit message allowed.

Enforcement beats text (Anthropic's Claude Code team cut its system prompt ~80% for frontier
models: short guidance plus enforcement beat long rule lists). The preambles
(`preambles.md`) are short principles; a hooked rule keeps at most a clause there.

**A dropped rule comes back** when a retro or a report's `friction:` line shows its failure
again: preferably as a hook, else as a line in the preamble, with its row here updated.

## The ledger

Every executor rule, one row each, the hooked ones here and the rest in `preamble-rules.md`: its gist and where it lives now. *Full* and *light* are the
preambles, *both* the two; *hook* is `rules.py`/`fanout.py`; *dropped* is gone from the text
and not enforced.

### Enforced by the hook

| Rule | Lives |
|---|---|
| Edit with Write/Edit, never `sed -i`, a heredoc to a file or a file-writing `-c` string | hook; each refused form named in both preambles; "Never …: the hooks refuse each", "Write a script, then run it"; one script for the whole change, run alone; up front, a *Files* paragraph; a heredoc into a relative `out/` path passes (`rules.into_scratch`); scripts by Write, never a heredoc (a heredoc script loses a backslash level; one into `out/` still passes); heredoc-fed Python named, bypass mode's shell-edit note disowned; "a heredoc into a file outside `out/`"; a heredoc script whose quoted paths all start `out/` passes; the refusal names the form that works, one line (a worktree too); a path via a variable set plainly in the same command (`K=out/x; cat > "$K/a" <<EOF`, not an env prefix) resolves (`rules.assignments`), else the refusal says to write it out; only `$(cat <<` is a commit message; `-c` into `out/` stays refused |
| No `%TEMP%`, `$TMP`, `/tmp`, `mktemp` or temp-file APIs | hook; a clause in both |
| Never `isolation: worktree` (it lands in the main checkout) | hook only |
| Helpers never `git checkout`/`restore`/`switch`/`stash`/`clean -f`/`reset --hard` | hook only |
| Any fan-out ≤ 10 agents, a ceiling; a Workflow's `const MAX_AGENTS`, 10 when undeclared; a report-only part ≤ 3 readers, major findings checked | hook (the 10); a clause in full |
| No elevation (`sudo`, `runas`, `-Verb RunAs`) | hook; a word in both |
| No Bash `&`, `nohup`, `disown`, `setsid` jobs: `start` | hook (`rules.amp_job`: an `&` anywhere outside quotes, comments, `&&`, `>&`, `&>`, `\|&`); `start` in *Short calls*, "`&` jobs" in both |
| No `sleep` ≥ 5 s or poll loop: `wait_for` | hook; `wait_for` in *Short calls* |
| Every `run_in_background` sets a `timeout` | hook; in *Short calls* |
| `~/.claude`: config only, never memory or a `CLAUDE.md`; lessons in `carry:` | hook; "lessons go in `carry:`" in full |
| Only the report (and `write_roots`) in the control folder | hook (file tools) and the tamper guard; one line in each |
| Run nothing that writes the control folder: conductor's writing commands, daemon, broker or app starts and restarts, token pins, git there | hook: `rules.CONDUCTOR_RE` (`conductor run/app/init/tell/answer/…`, `restart_all.py`, `conductor.remote.broker`; reads like `status` pass) and git in a command naming the folder; a sentence in full, a clause in light and watch; a remote item's paragraph says workers are Matt's (`remote-workers.md`) |
| Readonly items commit nothing | hook; the readonly line |
| A `remote` item farms seeded runs, not the native sim directly | the message hook: one reminder, never a denial (a native run is the fallback; `remote-workers.md`); it names `farm-seeds --at <commit>` for an older revision |
| Revisit a taken design default with time left | the message hook: one nudge at the first report write with over an hour left (`questions.md`, *Revisit*) |
| A status line for each prompt part and amendment | the message hook, at a report write that lacks one (`reports.md`, *Parts*) |

The preamble half of the ledger (rules left as text, and those dropped): `preamble-rules.md`.
