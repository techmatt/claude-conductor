# Merge conflicts conductor settles

How a landing (`worktrees.md`, *Merging*) gets past a rebase that stops, without a red,
when every file it stops on is of one kind conductor knows how to settle. Any other
conflict is `worktrees.md`'s *Rebase conflict*: red, branch and worktree kept.

- *Prose conflict:* when every conflicted file is prose (the repo's `prose` globs,
  see `items.md`), the rebase is left stopped and a short **merge executor** (headless
  Claude Code, no ask tool, no messages, at most `merge_minutes`) runs in the item's
  worktree, logged `resolve`. Its prompt names the files, says which side of the
  markers is `main` and which is the item, lists the commits that landed on `main`
  and the item's commit and prompt (for intent only), and tells it to keep both
  sides' intent, touch nothing else and run no git command. When it exits, conductor
  checks its work: a result, no conflict marker (`<<<<<<<`/`>>>>>>>` lines) left,
  the stopped rebase where it was, no other tracked or untracked file changed, no
  control-folder change. Then conductor stages the files and continues the rebase
  (`--skip` if the resolution leaves the replayed commit empty); a later stop does
  the same again, and the merge goes on as usual. The `merge` event lists
  `resolved` files. Output: `reports/<repo>__NNN_name.merge.log` (and
  `.merge.prompt.md`, `.merge.stderr.log`). A merge executor that fails any check
  is a *rebase conflict* below: the rebase is aborted, so the branch keeps the
  item's version and `main` its own, and the `conflict` event carries `resolver`
  (its log) and the failed check as `error`. While it runs, later merges in that
  repo wait, and the tamper guard counts it as a running executor. A restart adopts
  it by pid. A conflict touching any non-prose file is never handed to it.
- *Append-only files* (79): a repo's `append_only` globs (`control-folder.md`) name logs
  that items only add rows to (aicomplete's `experiments/history.md`). Each rebase runs with
  `-c core.attributesFile=` a file in `.conductor/merge-attributes/` giving those files,
  by exact path from `main`'s and the branch's trees, git's `merge=union` driver: both
  sides' added rows are kept (main's first) and the file never stops the rebase. Nothing is
  written into the repo, so Matt's own merges are unchanged; a repo `.gitattributes` setting
  `merge` for the path wins. A conflict in any other file stops it as before (prose to a
  merge executor, anything else red). Aicomplete 112 and 114 both appended a row; 112's
  rebase conflicted, was held red and needed a third item (115) to land. Union suits rows
  only: a file whose lines are edited in place belongs in `prose`, not here.
- *Generated files* (176, `regen.py`): a repo's `regenerate` table (`control-folder.md`)
  names files a command rewrites from the tree, and the project's tests. When every file a
  rebase stops on matches its `files`, conductor gives each main's side of its conflicting
  hunks, keeping both sides' other changes (`git merge-file --ours` on the three index
  stages: an item's new tests beside the constants stay), then runs `command` and `test`
  in the item's worktree through Git Bash on a daemon thread (`regenerate` event; output
  `reports/<repo>__NNN_name.regen.log`; `minutes`, default 30, for both). Passed, and
  what they changed all matching `files`, those are staged and the rebase continues;
  the `merge` event carries `regenerated` and the report's `conductor:` line says so. A
  failing command or test, a timeout, a change outside `files` or markers left is a
  rebase conflict (red; `conflict` with `regen_log`). Later merges in the repo wait while
  it runs; a restart mid-run aborts the stopped rebase and lands again from the branch.
  Helium-hustle 310 and 315 (Dec 9) went red, each with an emergency, only for its golden
  pins, which `scripts/set_golden.py` rewrites. A stop mixing these with other files is
  handled as before.
