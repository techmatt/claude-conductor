# Worktrees, merges and staging

## Worktrees and merges

Unless its repo sets `worktrees = false`, each item runs in its own git worktree,
`<worktree_root>/<repo>/<NNN_name>`, on a branch `conductor/<NNN_name>` cut from `main`
at launch. Executors never touch each other's files or Matt's checkout. The preamble
tells the executor to commit to its branch, leave nothing uncommitted, and never touch
`main` or the main checkout.

- **Untracked state.** A worktree holds only tracked files. Each `shared` folder of the
  repo is linked into the worktree at the same path (a directory junction on Windows,
  a symlink elsewhere), so data, a venv or build output is shared, not copied; a change
  there is a change everywhere. A shared folder that does not exist yet in the main
  checkout is created there first (noted on the `worktree` event), so every worktree
  links the same one; a *file* at that path is a `warning` and is not linked. A shared
  folder should be git-ignored in the repo —
  conductor logs a `warning` if it is not, since an executor could commit it. Then the
  `setup` commands run in the worktree, off the daemon loop (`executors.md`, *Setup*);
  a failing or timed-out command is a launch failure (red). Links are always removed before a worktree is deleted, so
  removing a worktree never reaches into a shared folder.
- **Left-out files** (173): a repo's `worktree_skip` globs (`a/**/*.png`) stay out of new
  worktrees: `--no-checkout`, `sparse-checkout set --stdin` (`/*`, `!/<glob>`), `read-tree
  -mu HEAD`, in that worktree's config only. Skip-worktree bits keep `status` clean and
  landing carries them as on main; a new match commits. The preamble names them and
  `git sparse-checkout disable`; a failed setup is a full checkout plus a `warning`.
- **Merging.** When an item finishes `done` or `partial`, it waits in `running/` (phase
  `merge`) and is merged serially per repo, in finish order: **squash** the branch to
  one commit on its fork point from `main` (subject `<repo>/<NNN_name>: <subject>` of the
  branch's final commit, or the item's first heading with no commit to take it from: a title
  goes stale, aicomplete 051's "Rules revision 21" on r22 code; the body lists the branch's commit subjects),
  rebase that one commit onto current `main` inside its worktree, fast-forward the main
  checkout, remove the worktree and the branch (`merge` with `squashed`, `worktree`
  events), then log `finish`. So `finish` means merged, a `depends_on` item never
  starts before its dependency's changes are on `main`, and a conflict is only a real
  one against `main`: never a replay of the branch's own commits, or of branches merged
  into it, one by one (Word Warriors 099). The squash is one ref move, skipped when the
  branch already is that commit, so a restart mid-merge repeats nothing; a branch whose
  changes net to none lands nothing. A worktree removed meanwhile is made again from
  the branch.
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
  - *Rebase conflict:* the rebase is aborted, a `conflict` event names the files, the
    item ends red; branch and worktree are kept, `main` is untouched. A rebase that
    fails with no conflicted file (a stale lock, an untracked file in the way, a file
    held open), a merge executor that cannot start, or a stopped rebase that vanished
    is conductor's machinery, not the item: a hold, retried each tick.
  - *Left its branch:* an executor whose worktree HEAD is no longer on
    `conductor/<NNN_name>` (another branch, detached) ends red, worktree kept — its
    commits are not on the branch conductor would merge.
  - *Main checkout not clean* (tracked changes) or not on `main`: the merge waits,
    logged once as a `hold` (with `merge: true`), and proceeds once it is. Merges
    behind it in the same repo wait too. Untracked files never hold a merge unless the
    fast-forward would overwrite one.
  - *Fast-forward stopped part-way* (Windows holding the index or a lock: "unable to
    write new index file", aicomplete 035): the checkout is put back to its HEAD, but
    only when every dirty path is the branch's own, holding exactly the branch's version
    (or gone where the branch deletes it); the branch's files left untracked are removed
    with it, and a `warning` names them. A failure on the index or a lock is then tried
    again at once (`FF_TRIES` 4, backoff from 0.5s, doubling); any other failure holds
    to the next tick. A checkout still dirty after that, with changes that are not the
    branch's, is `checkout_dirty` (red, toasted) and the merge holds until someone
    cleans it. The same restore runs when a merge finds the checkout dirty (a daemon
    killed mid-fast-forward), so that case no longer needs a person either.
  - *Uncommitted changes* left in the worktree make the item red (they would be lost).
  - *Red item:* never merged; branch and worktree kept for inspection (links removed); once
    its finish is reviewed or its repo's hold cleared, its ignored build output (`rebuildable`,
    default `target`, `node_modules`) is removed (147, `retention.md`).
    A report saying `done`/`partial` gets a `conductor:` line under its header (`red
    (…); NOT on main: branch … kept`), so nobody reads it as merged.
  - *Red of conductor's own making:* a control-folder change the guard pins on
    conductor's own git work (only ref moves, during or after a control push since the
    snapshot: a `drift` with `own`, accepted, never reverted) is no red of the
    executor's. The item lands if its own result was `done`/`partial` with a clean
    tree; its `finish` carries `conductor` (the reasons) and its report a `conductor:
    landed on main as … despite …` line. No `red`, so no queue hold.
  - *readonly item:* never merged; its worktree and branch are discarded.

  **Landing a kept branch: `land: <repo>/<NNN_name>`** (`signals.md`). It takes a
  finished item's kept branch through the same squash path (a merge executor for prose
  conflicts, holds while `main` is dirty), from `.conductor/landing/` so a restart
  resumes it. `land` events: `state: started`, then `landed` (sha, commits, squashed);
  the worktree and branch go, the report's `conductor:` line says it landed later, and
  the queue hold, if that item's red holds it, is released (`clear`, by `conductor`), and
  the parked edits its report answered `done`, which its red put back, come out of
  `parked/<repo>.md` again (164: the `land` event's `parked_done`). A
  conflict is a `conflict` with `land: true`; branch and worktree stay. Refused for an
  item already on `main`, without a branch, or whose worktree has uncommitted changes.
  This is how a red item's work is recovered: never a hand-written item merging the
  branch.

  *Kept reads* (110, `kept.py`). Before any worktree is removed (merged, readonly,
  discarded, a leftover's retry), its `out/keep/` moves to `.conductor/kept/<repo>/<NNN_name>/`
  (a move failing never blocks the removal); an `out/keep/` holding only `<NNN_name>/` moves that folder's
  contents, not a doubled `<NNN_name>/<NNN_name>/` (117: aicomplete 228, 233 hunted for theirs). The full
  preamble names that kept path (`kept.where`; a `worktrees = false` repo's own `out/keep/`) for the report
  to point at, and tells an executor to put read outputs a later item could reuse there (a farm's `games.jsonl`, its specs, a readonly
  write-up): aicomplete 205 re-farmed 200's and 199's reads, ~15 minutes, because they went
  with the worktree. Each repo keeps its newest 3 items' (`KEEP_ITEMS`) and at most 2 GB
  (`KEEP_BYTES`; the newest always stays). Every non-watch prompt for that repo ends with a
  *Kept reads* section naming each folder, its item, when it was kept and its files, and (in a
  project that farms) the seed ranges its `farm-seeds` runs spent, from the ledger
  `.conductor/remote/seeds.jsonl` (111: 209 checked 204's read for reuse, its seeds spent), and
  says the worktree has none of them: an `out/keep/<item>/` in an older report or carry line
  means that item's folder there (150: helium-hustle 100 hunted for 099's). A readonly item is
  told its papers' kept path (`kept.papers`) and to name files there, never `out/keep/`. A red
  item's worktree is kept whole; a `worktrees = false` repo's `out/keep/` simply stays.

  *Leftover worktrees.* Removing a merged, readonly or discarded item's worktree can
  fail while another process holds a file in it (a dev server an executor left
  running, an editor): `PermissionError 13` on Windows. The failure is a `warning` and
  a row in `.conductor/leftovers.json`; the item concludes as usual. Conductor retries
  each row at daemon start, before a `disk_cleanup` launches, and whenever that repo's
  queue empties (`queue_empty`, but
  not the row of the item that just emptied it, since whatever held its files a
  moment ago still does). A retry that works logs the `worktree` event the first try
  would have (`removed`/`discarded`, note `leftover removed on retry (...)`) and drops
  the row; one that still fails logs a `warning` and keeps it. A row whose path a live
  item has since taken over (a stage discarded, then the item launched fresh there) is
  dropped without touching the path.

  To remove a kept worktree, delete its folder, then `git worktree prune` and
  `git branch -D conductor/<NNN_name>`. Never `git worktree remove --force` a tree
  that still holds a junction: Git for Windows follows it and empties the target
  (proven on this box). Conductor itself never calls it: it unlinks every directory
  link in the tree (whatever `shared` says now), deletes the files, then prunes.

  A `conductor.toml` request that drops a repo with items in `running/` is refused
  (`invalid`); the previous config stays in force.

## Staging

When a repo's queue head is blocked **only** by a busy lock (the repo's or a named one)
or by a dependency that is still running, and the repo uses worktrees with `stage` on
(an item's `stage:` overrides), conductor stages it: it creates the item's worktree and
launches a session with a stage preamble — read the prompt and what it points at, run
read-only commands only, nothing long or heavy, no edits, no asks (no `--mcp-config`),
write a plan as the final message, stop; it names the item's `max_hours` once launched, so
the plan is sized to it (147). The item stays in `queue/`; its record is
`running/<repo>/NNN_name.stage.json` (`stage` event, then `staged` with the plan's
first 500 characters). At most one staged item per repo. A `template: cleanup`,
`general_cleanup` or `disk_cleanup` item never stages: what it is handed (audit notes, sizes) is
fixed at launch, and the item it waits on may still change it. Nor does a `resume:` item
(`resume.md`): a stage is a new session, and its point is the original's.

When the head can run, conductor checks the worktree is still exactly as cut (HEAD,
tracked files, and no untracked files beyond what setup made), moves it to current
`main` (`git reset --hard`), reruns setup, and resumes the **same session in the same
worktree** with `claude -p --resume <session id>`. The resume message says the lock
is held, the time limit starting now and the kill time (147), how many commits landed since staging (`git log <old>..HEAD`), and then gives
the full execution preamble. The `start` event carries `resumed: true` and `landed`.

A stage runs setup too, before its session (untracked files are recorded after setup,
so setup output is allowed in a stage). A stage is discarded — `warning` event,
worktree removed, the item launches fresh later — if its setup failed (`stage
discarded: could not stage: <error>; the item launches fresh`), it changed its
worktree, left no result or errored, ran past `stage_minutes`, tampered with the
control folder, or the item left the queue. If the item file changed (during setup,
while staging, or once staged) beyond the flags a stage never reads (161, `items.md`), the stage is discarded the same way but the item may
stage again, from its new text (`… it starts again from the new text`; `items.md`,
*Rewriting a queued item*). The head waits for a stage still running when it could
otherwise start.

**Resume and working directory.** Claude Code stores sessions per working directory
(`~/.claude/projects/<cwd>/<session>.jsonl`). In 2.1.301 `--resume <id>` also found a
session started in a different directory, but conductor resumes in the stage's own
worktree path anyway, so it never depends on that.
