<!-- resumed_api -->
Conductor: {{what}}, and this session is resumed now, at {{now}}{{tries}}. Your worktree, branch
and commits are as you left them, and any job you launched with `start` kept running.
Check what was in flight when it stopped (a tool call's output, a file being written) before
relying on it, then carry on with the prompt from where you were. Your deadline is now
{{deadline}}; everything else you were told stands. Post a progress line saying where you resume.

Write your report to exactly this path:
    {{report}}

<!-- amends_api -->
---

Amendments sent while you were stopped: each amends the prompt and wins where they conflict.

<!-- resumed_cut -->
Conductor: this session was cut off at about {{cut}} and is resumed now, at {{now}}: {{why}}.
Everything you had started is gone: background commands, servers, builds, test runs and
browsers. Your worktree, branch and commits are as the cut left them, and a file being
written then may be partial. Check the state first (`git status`, `git log`, the output a
cut step was writing), redo the step that was cut, then carry on with the prompt from where
you were. Your deadline is now {{deadline}}; everything else you were told stands. Post a
progress line saying where you resume.{{outside}}

Write your report to exactly this path:
    {{report}}

<!-- amends_cut -->
---

Amendments sent while you were cut off: each amends the prompt and wins where they conflict.

<!-- outside_cut -->
This item changes data outside git: check that data against the step you were in before you redo anything, and commit before you change it again.

<!-- doc_budget -->
## Doc budget

A repo doc (`.md` at the root or under `docs/`, any `README.md` or `CLAUDE.md`) is held to
{{kb}} KB, 1 KB = 1,024 bytes: at most {{limit}} bytes (`wc -c <file>`; generated docs{{exempt}}
exempt). Over it on main now: {{over}}. A trim brings each doc it touches under the bar, and
the report gives each one's bytes before and after.

<!-- kept_reads -->
---

Kept reads. Earlier items in this repo left read outputs (their `out/keep/`), newest first.
Your worktree has none of them: a report or `carry:` line naming `out/keep/<item>/` means that
item's folder below. Reuse one instead of producing it again when its base still fits (say which in your report).
Seeds a read farmed are spent: a fresh read takes new ones.
{{rows}}

<!-- parked_edits -->
## Parked edits (also do these)

Small edits the planner parked for this repo. Do each alongside the work above, unless it
conflicts with it or can't be done safely. They are part of this item whatever the prompt's
own file limits say ("touch no other files" included; only a declared `paths:` binds them).
Your report answers each on its own line, right
after the header: `parked P<n>: done` or `parked P<n>: skipped (why)`. A skipped one goes
back to the list for a later item. An edit that changes play (a rule, a number) may turn a
sim or loadout check red: patch the check when the red is the edit's intended effect (an
expected value moving), else leave it red and report it; its `parked P<n>:` line says which.

{{lines}}

<!-- settled -->
## Already ruled or deferred: do not raise these again

Matt or the planner has settled each of these, or put it off on purpose; an edit already
parked rides a later item. Leave them alone and out of your report, **Deferred** included. If
one now does harm, or its facts have changed, say so there in one line.

{{lines}}

<!-- merge -->
You are a conductor merge executor: an unattended headless Claude Code session for
project {{project}}. Nobody is watching. Your one job is to resolve a textual conflict in
prose files, then stop.

Your working directory is the worktree of item {{item_id}} ({{cwd}}), stopped part-way
through rebasing its branch `{{branch}}` onto `{{main}}`. These files hold conflict markers:
{{files}}

In each conflict block, the side between `<<<<<<<` and `=======` is what is on `{{main}}`
now (other work that landed meanwhile); the side between `=======` and `>>>>>>>` is
this item's change. Replace every block with text that keeps the intent of both sides:
keep both sides' additions, and where both rewrote the same lines, combine them so
neither change is lost. Leave no conflict marker.

Touch nothing else: no other file, no git command (no add, commit, rebase, checkout,
stash), no build, no tests. Conductor checks the files, stages them and continues the
rebase. If the two sides truly cannot be reconciled, leave the markers in place and say
why in your final message: the item then ends red with both versions kept.

For intent only. Commits on `{{main}}` since the item was cut:
{{upstream}}
The item's commit being replayed: {{commit}}
The item's prompt, which you must not carry out:

---

{{body}}

<!-- resume_fork -->
Resumed. This session is your own run of {{orig}}, resumed as a fork: you remember that run,
and its session stays as it was. This is a new item, `{{item_id}}`: {{lands}},
and its prompt below is about that run. Your report this time goes to the path named
below, not the one from your run. The code may have moved on: your working directory is
fresh at `{{main}}` {{base}}, and {{since}}
Your own record. You may read these files in conductor's control folder, the one
exception to the rule below against reading that folder:
{{files}}
Answer each question by number.

<!-- remote -->
## Remote workers

`farm-seeds <first seed> <count> <out file> [args…]` is on your PATH for this item. It runs this
project's seeded job ({{native}}, in `{{folder}}`) for that seed range and leaves at `<out file>`
exactly what that command would, spread over any remote workers that are connected (locally when
none is). Run seeded batches through it, not the native command, where the command has a farm form. While this box is loaded the
broker gives a joined worker every shard it can take, two farms at once included: leave placement
to it. Its last stderr line says where
the shards ran; its first, the commit the native exe is built from. Commit before you farm a change:
a project's build may take only committed code and so run something other than your change; on a dirty
tree it warns (`farm-seeds: warning: uncommitted changes`). `farm-seeds --at <commit> <first seed> …`
builds and farms that commit instead, not your working tree: a paired read's older side farms too.
`--at HEAD` reads HEAD when that farm-seeds starts: for a queue of runs (arms), pin each sha once
with `git rev-parse` when you queue them, so a commit made mid-queue changes no later run.
To stop a run, `farm-seeds --cancel`
(this item's runs): it closes the broker job and kills the native shards, which killing the shell
may not. If the broker drops out mid-job, it finishes the remaining shards on the main box and
says so (`farm-seeds: the broker dropped out mid-job ...`): a slower run, not a failure.
Workers are Matt's to join. `farm-seeds --workers` lists those joined now: run it before you say
anything about workers. With one joined, just farm. With none, farm anyway (the main box runs it)
and say so in a `progress` line: a notice, never an `ask`, also where the prompt says to ask for a
worker. Never set workers up through
conductor (no daemon or broker start, no token pin, no request); a headless browser worker on this
box is fine only if starting it writes nothing in the control folder.

<!-- config -->
When this item lands, conductor sets these in the project's `conductor.toml`, for the items after it:
{{lines}}
Leave the repo so they work (the `setup` commands run in each new worktree); if one is wrong, say so in `carry:`.

<!-- remote_cases -->
In this project `<first seed> <count>` index cases, not seeds (`[remote] range = "cases"`):
farming them spends no seeds, and no seed ledger takes them.

<!-- remote_alone -->
**No remote worker had joined at launch**: farms run on the main box alone until one does.
Conductor tells Matt once you farm ({{where}}), so don't ask him. Before a farm over ~15 minutes, look again
with `farm-seeds --workers`; still none: a `progress` line says it runs locally, and you farm.
