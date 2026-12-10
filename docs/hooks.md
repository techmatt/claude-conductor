# Hooks and the rule ledger

The executor's PreToolUse hook (`talk.pre_hook`, matcher `talk.PRE_TOOLS`: the shell, file,
Agent/Task and Workflow tools) denies a call that breaks a rule a hook can check cheaply and
reliably, with a one-line `permissionDecisionReason` starting `conductor: refused:` that says
what to do instead. The checks live in `rules.py` (the agent cap in `fanout.py`); the hook also
caps shell timeouts (`progress.md`, *Short calls*). It runs as
`<python> -m conductor.talk pre --cap <s> --control <folder> [--readonly] [--background=<glob> …]`,
one Python start per matched call. A hook error lets the call through. Checked live (122): a
real `claude -p` in the sandbox had its `sed -i` and `%TEMP%` Write refused and its heredoc
commit message allowed.

Enforcement beats text (Anthropic's Claude Code team cut its system prompt ~80% for frontier
models: short guidance plus enforcement beat long rule lists). Since 123 the preambles
(`preambles.md`) are short principles; a hooked rule keeps at most a clause there.

**A dropped rule comes back** when a retro or a report's `friction:` line shows its failure
again: preferably as a hook, else as a line in the preamble, with its row here updated.

## The ledger

Every executor rule, one row each, the hooked ones here and the rest in `preamble-rules.md`: its gist, its origin (conductor item numbers, — where
unrecorded; in brackets the project incident that prompted it), and where it lives now. *Full* and *light* are the
preambles, *both* the two; *hook* is `rules.py`/`fanout.py`; *dropped* is gone from the text
and not enforced.

### Enforced by the hook

| Rule | Origin | Lives |
|---|---|---|
| Edit with Write/Edit, never `sed -i`, a heredoc to a file or a file-writing `-c` string | 72, 82 (wordwarriors 174, aicomplete 074, fractals 025, website 003); 128 (helium-hustle 029, wordwarriors 181 still tried); 133 (aicomplete 267, 270 each lost a call) | hook; 128: each refused form named in both preambles; 133: "Never …: the hooks refuse each", "Write a script, then run it"; 142 (aicomplete 292): one script for the whole change, run alone; 146 (helium-hustle 031-037) up front, a *Files* paragraph; 147 (aicomplete 314, 315): a heredoc into a relative `out/` path passes (`rules.into_scratch`); 148 (helium-hustle 067-071: a heredoc script loses a backslash level): scripts by Write, never a heredoc (one into `out/` still passes); 151 (helium-hustle 102-105): heredoc-fed Python named, bypass mode's shell-edit note disowned; 152 (helium-hustle 131): "a heredoc into a file outside `out/`"; 168: a heredoc script whose quoted paths all start `out/` passes; 170 (helium-hustle 278), 175 (306, 309; a worktree too): the refusal names the form that works, one line; 172 (fractal-wallpapers 138): a path via a variable set plainly in the same command (`K=out/x; cat > "$K/a" <<EOF`, not an env prefix) resolves (`rules.assignments`), else the refusal says to write it out; only `$(cat <<` is a commit message (any `$(` was); `-c` into `out/` stays refused |
| No `%TEMP%`, `$TMP`, `/tmp`, `mktemp` or temp-file APIs | 61 | hook; a clause in both |
| Never `isolation: worktree` (it lands in the main checkout) | — (aicomplete 040) | hook only |
| Helpers never `git checkout`/`restore`/`switch`/`stash`/`clean -f`/`reset --hard` | 86 (aicomplete 144), 122 | hook only |
| Any fan-out ≤ 10 agents; a Workflow's `const MAX_AGENTS`, 10 when undeclared (170) | 68, 117 (aicomplete 234), 120, 170 | hook; a clause in full |
| No elevation (`sudo`, `runas`, `-Verb RunAs`) | 76 (aicomplete 103) | hook; a word in both |
| No Bash `&`, `nohup`, `disown`, `setsid` jobs: `start` | 106 (aicomplete 188); 152 (helium-hustle 131: `( … ) &` then `sleep 1` ran, the hook only checked a trailing `&`) | hook (`rules.amp_job`: an `&` anywhere outside quotes, comments, `&&`, `>&`, `&>`, `\|&`); `start` in *Short calls*, "`&` jobs" in both |
| No `sleep` ≥ 5 s or poll loop: `wait_for` | — (wordwarriors 034), 122 | hook; `wait_for` in *Short calls* |
| Every `run_in_background` sets a `timeout` | 82 (fractals 026, website 003) | hook; in *Short calls* |
| `~/.claude`: config only, never memory or a `CLAUDE.md`; lessons in `carry:` | 74 (aicomplete 087) | hook; "lessons go in `carry:`" in full |
| Only the report (and `write_roots`) in the control folder | —, 114 (`write_roots`) | hook (file tools) and the tamper guard; one line in each |
| Run nothing that writes the control folder: conductor's writing commands, daemon, broker or app starts and restarts, token pins, git there | 160 (helium-hustle 185 restarted its daemon and asked for a token pin mid-run: tamper, red) | hook: `rules.CONDUCTOR_RE` (`conductor run/app/init/tell/answer/…`, `restart_all.py`, `conductor.remote.broker`; reads like `status` pass) and git in a command naming the folder; a sentence in full, a clause in light and watch; a remote item's paragraph says workers are Matt's (`remote-workers.md`) |
| Readonly items commit nothing | 79 | hook; the readonly line |
| A `remote` item farms seeded runs, not the native sim directly | 124 (aicomplete 249) | the message hook: one reminder, never a denial (a native run is the fallback; `remote-workers.md`); since 133 it names `farm-seeds --at <commit>` for an older revision (aicomplete 270) |
| Revisit a taken design default with time left | 133 (aicomplete 271) | the message hook: one nudge at the first report write with over an hour left (`questions.md`, *Revisit*) |

The preamble half of the ledger (rules left as text, and those dropped in 123): `preamble-rules.md`.
