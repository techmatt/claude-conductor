# Disk retention

Conductor keeps its own disk use bounded without being asked. `disk.py`,
`transcripts.py` and `remote/retention.py`.

## When it runs

- The daemon sweeps hourly, the first sweep 10 minutes after it starts
  (`daemon_reap.keep_disk`), in a thread with its own event-log connection so a walk over
  gigabytes never holds the loop; a sweep still running is never doubled; one that fails logs a
  `warning` and is tried the next hour.
- `conductor prune [<control>] [--dry-run]` sweeps at once and prints a line per rule:
  what it removed (or would) and what it kept, with sizes.

Every removal is a `pruned` event with its size (`events.md`).

## Kept worktrees: rebuildable output

A red item's worktree is kept for inspection (`worktrees.md`). Once nobody needs to look, its
rebuildable output goes; the sources, `out/` and the branch stay, so `land:` and `retry:`
still work (a retry rebuilds). Due when:

- its last `finish` has a `reviewed` event (the planner reviewed that finish), or its repo
  has a `clear` after it;
- it isn't running again (no `start` since that finish) and wasn't swept since (a `pruned`
  is logged once even when nothing was there, so the worktree isn't walked again).

What goes: every folder named in the repo's `rebuildable` (`[repos.<name>]`, default
`["target", "node_modules"]`, `[]` turns it off; folder names, not paths) at any depth, but
only one git ignores (`git check-ignore`), never under the worktree's top `out/`, never through
a shared link or other junction, and only the outermost match. `pruned` detail: `what: build
output`, `path`, `dirs` (relative path → bytes), `bytes`.

## Claude Code transcripts

Claude Code writes each session to `<config>/projects/<folder>/<session>.jsonl`, with a
`<session>/` folder for subagents and long tool results. An item's go when all of this holds
(`transcripts.due`):

- it finished 7 days ago or more (`transcripts.KEEP_DAYS`) and has not started since;
- its run log is in `reports/` (`.log.gz`, or `.log` under 256 KB);
- it has no kept worktree (`retry:` resumes a red item's session there);
- no queued, proposed or running `resume:` item names it;
- the transcript was not written to in 7 days (a session reopened by hand).

They are found by the session ids in conductor's own events, never by folder name, so a session
conductor did not start is never touched, even in the same folder. A project folder goes only
once empty. `cleanupPeriodDays` (Claude Code's own, 30 by default) is the backstop.

Seven days: of 94 resumes up to 2026-12-27, 92 came within 2.5 days of the original's finish
(the others at 21 and 28). An **ask X** past it goes red at launch, naming the missing transcript.

What is lost: compared on five helium-hustle items, the run log held every tool call and result
of the lead session, but in two of the three that used subagents none of the subagents' own calls
(145 and 1,034): those are only in the transcript. What the lead saw of them stays.
`pruned` detail: `what: transcripts`, then as for the farm's below.

## `.conductor/remote/`

In a project with `[remote]`, newest first:

| What | Pruned | Bounds (`[remote]`) |
|---|---|---|
| `jobs/<id>/` | past its age, or the oldest past the size cap in all (the newest within its age always stays) | `keep_jobs_days` (2), `keep_jobs_gb` (5) |
| `bundles/<key>` with its `.build.log`, `.spawn.log`, `.failed` | past the count or its age | `keep_bundles` (20), `keep_bundles_days` (3) |
| `trees/<n>/` and `<n>.json` | while more than the bound exist, the highest-numbered one no live process holds (a free tree is reused lowest first) | `keep_trees` (2) |
| a tree's `target/` profiles | superseded: not named in the `[remote]` commands, written by no farm in a day, another profile built since | none |
| `rev-*/` | a `--at` extraction (or a cleared profile) a killed run left, after a day | none |

**Superseded build output** (`prune_tree_builds`): a project that moves its farm to another cargo
profile leaves the old one's output in every tree (helium-hustle: 1.0 GB of tree 0's 2.3 GB). A
profile folder is one holding cargo's `.cargo-lock`, under a folder holding `CACHEDIR.TAG`
(`target/<profile>`, `target/<triple>/<profile>`). It is judged by profile name over all trees and
triples together, so an idle tree keeps the profile in use and its next farm builds warm, and a wasm
profile keeps its native proc macros. A tree a live process holds is left alone.

Never pruned: a job the broker still has open (`board.json`), one whose `farm-seeds` is alive
(`owner.json`), or one a queued or running item's file names (`j<digits>-<n>`); a bundle such a
job, a held farm tree or an item's file (a 12-hex key) uses, one being built (a `.tmp` or a
lock under 45 minutes old), or the worker test's. A job's age is its newest of the folder,
`shards/`, `job.json` and `main.log`. `pruned` detail: `what` (`farm jobs`, `farm bundles`,
`farm trees`, `farm tree builds`), `removed`, `bytes`, `names` (the first 20), `kept`, `kept_bytes`. A pruned
bundle whose key is farmed again is built again: a new job resets the board's `ready` for a key
whose bundle folder is gone. The broker does not sweep `jobs/` itself.

The keys are `[remote]`'s but not the broker's: changing one never restarts it.
`kept/` is bounded separately (`worktrees.md`, *Kept reads*).
