# Control-folder guard

What the daemon does when the control folder changes under it (`guard.py`); the folder itself: `control-folder.md`.

The guard's snapshot (`.conductor/snapshot/`) holds every tracked file's bytes, every
ref but remote-tracking ones, symbolic HEAD and the index tree. It is persisted, so an
item adopted after a restart is judged against the snapshot it launched under.
`refs/remotes/*` (what a remote holds; conductor's own push moves them) are never drift,
tamper or reverted.

- Before a launch while **no executor is running**, the folder is compared with the
  snapshot; a difference is `drift` (made outside an executor's window — accepted,
  logged, re-snapshotted).
- Whenever the folder is checked while **an executor is running** — at every executor
  exit, before every launch, before every request — any difference (a modified,
  deleted or newly tracked file, a new commit, a moved ref or branch, a staged change)
  is reverted to the snapshot and logged as a red `tamper` event naming the item. The
  item ends red. When several executors were running, the event lists them all
  (`concurrent`). It is pinned on those whose own writing tool calls (`Write`, `Edit`,
  a shell command…, the lead's or a helper's) named a changed path since the snapshot:
  only they end red (`attributed`). The message hook notes the control-folder paths
  each call names in `.conductor/touch/<repo>__<NNN_name>.jsonl` (`talk.touch_paths`:
  a file tool's target, every path in a shell command, reads too; never `reports/` or
  `.conductor/`, so writing its report is no evidence). A path covers a change of
  itself or a file under it; the bare folder (`git -C <control> …`) covers only a
  commit, ref, HEAD or index change (`guard.named`). When no item's calls cover the
  change (a change from outside, a script or relative path that never names the folder,
  a stage or merge executor, which runs no hook, a call still running at the check),
  each running item ends red, as conductor cannot tell which did it.
- The event's `by` and the red reason name what did it (160): the covering calls (a shell
  command as run, cut to 160 chars; a file tool as `Write state.md`), else the live
  processes under the blamed executors naming the folder or working in it (`guard.suspects`).
  The reason reads `tamper: changed the control folder (reverted): <files>; by <what>`.
- Untracked files are not guarded (the report itself is one).
- A staged change is the index's content against the snapshot's tree, read without a lock
  (`git diff-index --cached`, `git.index_matches`), never the index's bytes: another
  process's stat refresh (a `git status`) rewrites those and is no change (167).
- **Index races (167).** Every git call conductor makes runs with `GIT_OPTIONAL_LOCKS=0`
  (no stat-refresh writes), and so does every child it starts (`procs.child_env`:
  executors, their MCP servers and helpers). A git call that finds the index locked or
  cannot replace it (`index.lock`, "unable to write new_index"), or a ref the same way
  ("couldn't set 'refs/…'": on Windows, any process holding the ref file open as git
  renames its lock over it; a ref's `.lock` that exists: 177), is tried again, four
  tries over ~0.9 s (`git.run`). A commit that landed but could not write its index
  ("repository has been updated") counts as landed and the index is reset to HEAD.
- **A failed rollback is a red, not a crash (167).** When putting the folder back fails
  (a request's commit failed, then its `reset --hard` too: helium-hustle's daemon died so
  on Dec 4), the red says it (`restore_failed` on `request_failed` or `tamper`), the
  snapshot stays, and the daemon tries the rollback again each tick and before the next
  check compares, so the leftover is never drift nor pinned on an item.
- Tamper is the first entry of the inbox's Red section.

The guard is the backstop: the preamble forbids touching the control folder, and in
the sandbox executors refused even when told to. So executor tamper is exercised in the
fake-executor tests; end to end, with a change from outside during a live run.
