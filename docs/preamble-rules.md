# Preamble rules

The rule ledger's second half: every executor rule that lives in the preamble text rather
than the hook, and the rules dropped. The ledger's legend and the
hooked rules: `hooks.md`. The preambles' structure: `preambles.md`.

## In the preamble text

| Rule | Lives |
|---|---|
| Unattended: decide what you can, record it, keep going | full (first line) |
| `ask` only when a wrong guess wastes work or is hard to undo, with a default; a call holds the session; block only when every default is worse | both |
| A skip binds; a default never un-skips or overrides the prompt without `default overrides prompt:` | both |
| **Design asks** (`design: true`): design principle, reversed direction, ~30% split, a reading that removes what it names, departing from Matt's staging answer, a fix changing play | full word for word; light the split and play-fix only |
| A `design: true` default changing the shipped build is confirmed afresh before regen and docs; in a picker round the default leaves the shipped build alone, the change drawn as a candidate | full word for word |
| An undoable step last | full |
| Latitude: rulings, goal, bars, method; say what gave way, never ask | both |
| Method is a route; required lines and CLAUDE.md *Working rules* bind | full |
| Bars strict, not chased; a numeric target's reachability first | both |
| **Fix loops**: three failed attempts at one failure → change approach, `design: true` if design changes | both |
| Only hard stop: a prompt's wrong-repo guard | full |
| Fix the obvious in place, inside `paths:` | both |
| Leftover budget: over 30 minutes left, the next step on an unmet bar, repeated while one not shown unreachable remains | both (`leftover_full` / `leftover_light`) |
| Only unmet bar needs reads outside the prompt's scope: `ask` `design: true` before finishing partial | full (`leftover_full`) |
| A parked play-changing edit's sim red: patched when intended, else reported; its `parked P<n>:` line says which | parked section (`parked_edits`) |
| Working papers: the repo's `results` folder, committed, unless its CLAUDE.md says otherwise; under `out/` or git-ignored: `out/keep/<item>/` | full (`papers` / `papers_kept`) |
| Doc budget shown when the item names a trim, budget or over-budget doc | section after the body (`docbudget.section`) |
| Fresh seeds after the diff review for any item with a bar read on seeds (rules, tuning, sim players, balance), not only a rules change | full (`review` / `review_ultra`) |
| `slow:` names its fix as existing (`use axes --runs 1`) or new (`needs a new early stop`) | all three report headers; full says to check the tool's flags first |
| **Measurement**: paired seeds, fresh seeds for a final read, timing on a quiet box, only ratios beside others, re-base only when alone | full word for word |
| Re-read a quoted number from source | full |
| `progress` at start, milestones, a >15 min job, an estimate moving a third | full; light start and long jobs |
| `outline` with a row per done-when item; staged: post it first | full |
| A prompt's "aim for about N hours" is the outline's target | full (`time_aim`), the stage |
| Re-read the prompt after a compaction | `SessionStart` hook (`compact`): names the prompt file |
| An `eta` names its source | full |
| Plan from the last tool return's clock | both |
| Calibration freeze line, SE gap, seeds taken (the last only where the repo has a seed ledger, `kept.seed_ledger`) | *Calibrate* block |
| Servers on `CONDUCTOR_PORT`, detached, stopped (a started one with `stop`); `npm ci` first | *Servers* block; light a port line |
| End a started job with `stop`, never `kill` (ends only its shell) | full *Short calls*; the `start` tool text |
| Scratch in `out/<item>/`; the rest of `out/` is not fresh | both |
| Working papers under the results folder, committed; readonly: in `out/keep/<item>/`, named at its kept path in report and carry lines | full (`papers` / `papers_readonly`); light readonly the readonly line |
| Reusable reads in `out/keep/`, named in the report, with how long they last | full |
| `design: true` on any ask whose default is safe to carry on with (537 waited 10 min on a plain one) | both |
| A staging default narrowing a read names what it leaves unread, there and in the report (537) | *stage*, `stage_defaults` |
| A before/after read names any other measure that moved over 3 SE (550 hid one falling 2,160 to 0) | full, *Measurement* |
| Scripts in files (read-only one-liners pass the hook) | full (a clause) |
| Heavy compute below normal priority, at most `{threads}` threads in all, children counted, half beside others (one budget) | full; light `nice` and threads |
| A full test suite only between sims | both |
| A load message is information: finish the unit, go smaller | full |
| At most 2 heavy subagents, over any Workflow or Ultracode note | full |
| Helper briefs: rulings word for word, own scratch path; read-only helpers answer inline | full |
| Messages and amendments outrank the prompt; answer by `progress`; helpers pass them up; `resume`/`answered` | full; light one line |
| *Short calls*: under `foreground_seconds`, background longer, `wait_for`, never end the turn to wait | both (`calls` / `calls_light`) |
| One `wait_for` per message; no long job behind one whose result could change it; over 30 min on an outside limit: `ask` (mathwarriors 018, 021) | full (*Short calls*) |
| A branch lands as one commit, whatever a repo rule says of separate ones (helium-hustle 473) | full (`workdir_tree`) |
| A background subagent: `wait_for` with `agent` (its id) and `minutes` near its length, never a path nothing writes | both (*Short calls*); only the named subagent ends a `wait_for`, others are counted in its return (`executors.md`); the tool itself ends a wait on finished work (226) |
| ETA: the outline's steps summed, revised per step, then by rate; `(to the cap)` only for the whole limit | full; the `eta` field |
| Worktree: commit to the branch, never touch `main` or the main checkout | both (`workdir_tree` / `workdir_tree_light`); hooking it needs the shared-link list |
| `paths:` only | both; the merge's branch check enforces it |
| `write_roots` writable | both |
| Readonly: nothing merges, so ledger entries go in `carry:` | both |
| *Running beside you*; the latest return rules | both |
| **Diff review** before the report: one read-only subagent, its findings numbered so the counts check, the diff, rulings, done-when, *What failure looks like*; one more pass at most; a `Diff review:` line; a rules change gets it before fresh seeds, a config self-check is not it | full, writable, not template; Ultracode's adversarial review counts |
| **Numbers only**: a change the repo's docs define as that: no diff review, a report of a few lines | both (`numbers_only` / `numbers_only_light`), writable, not template |
| Report header, statuses (`done` / `partial` / `red`, a soft-band miss is `done`), the report-path line | both word for word |
| Declared `max_hours` a target; none no limit; a stop for time names its limit | `preambles.md` *Time* |
| A `spare time` outline row; the final read ~40 min before the cap; an early end needs `nothing useful left:`, listing the prompt's cases not read | full, with a time target (`spare`) |
| A long Python CLI runs unbuffered (`python -u`) | full, *The box* |
| An art or render round gets the diff review and a whole-record check before its final high-res pass | full, *Diff review* (both forms) |
| Parts lines exactly `1: done — <why>`, `A<id>: …`, not a bullet | both |
| `warnings:` from the repo's *Warning checks*; `unchanged from main`; never changes status | full; light the header line |
| Warning checks alone, foreground, to a file | full (`run_checks`); light header |
| Readonly items skip the warning checks: `warnings: as on main` unless they ran a check their read depends on (read as `none`) | full (`run_checks_readonly`); light the readonly line |
| `partial:` when partial: each unmet bar and why, `matt: ` on one only his call is left on, naming its question or `## For Matt` choice (all such: no retro; conductor checks the naming) | full only |
| Report: what changes for the planner first, ~60 lines, answer every message, flag a two-change comparison, tests only for an unfixed red | full; light answers by number |
| Pickers: manifest schema, `pick:` line, never delete a round | *Pickers* block |
| Audit notes under fixed headings, every readonly item but a watch | *Audit notes* block (`templates/audit.md`), in light too for a readonly item |

## Dropped

| Rule | Why |
|---|---|
| Ask when the result rests on your reading of a scope line | Covered by "a wrong guess would waste real work" and the design asks. |
| Estimate in round trips (~15 s) plus measured run times | `progress` and `wait_for` returns carry the clock and time left. |
| Never kill and relaunch work for load alone | Folded into "finish the unit in flight, start the next one smaller". |
| Ultracode's "every substantive task" says when, never how big | The 10-agent cap is hooked. |
| Split helpers by file (same crate: a `git archive` copy handing back a `git apply --3way` patch, or after the lead) | the `isolation: worktree` refusal; the full preamble's helper line names the copy or patch |
| Blocked time doesn't count toward the limit (in *Asking*) | The time-limit line says it. |
| Light: 2 heavy subagents, `~/.claude`, elevation spelled out | A light item rarely fans out; the rest is hooked. |
