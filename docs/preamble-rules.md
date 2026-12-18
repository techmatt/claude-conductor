# Preamble rules

The rule ledger's second half: every executor rule that lives in the preamble text rather
than the hook, and the rules dropped in 123. The ledger's columns, its legend and the
hooked rules: `hooks.md`. The preambles' structure: `preambles.md`.

## In the preamble text

| Rule | Origin | Lives |
|---|---|---|
| Unattended: decide what you can, record it, keep going | —, 123 | full (first line) |
| `ask` only when a wrong guess wastes work or is hard to undo, with a default; a call holds the session; block only when every default is worse | 74 | both |
| A skip binds; a default never un-skips or overrides the prompt without `default overrides prompt:` | 61 (aicomplete 009, 030) | both |
| **Design asks** (`design: true`): design principle, reversed direction, ~30% split, a reading that removes what it names, departing from Matt's staging answer, a fix changing play | 79, 111 | full word for word; light the split and play-fix only |
| A `design: true` default changing the shipped build is confirmed afresh before regen and docs; in a picker round the default leaves the shipped build alone, the change drawn as a candidate | 144 (aicomplete 299 regenerated twice on a default it reverted); 153 (fractals 106 changed the build before Matt's answer, 108 unwound it) | full word for word |
| An undoable step last | 74 | full |
| Latitude: rulings, goal, bars, method; say what gave way, never ask | 102 (aicomplete 167) | both |
| Method is a route; required lines and CLAUDE.md *Working rules* bind | 102, 111 (aicomplete 206) | full |
| Bars strict, not chased; a numeric target's reachability first | 102 | both (the "~30 min, strongest lever" recipe dropped) |
| **Fix loops**: three failed attempts at one failure → change approach, `design: true` if design changes | 123 | both |
| Only hard stop: a prompt's wrong-repo guard | 102 | full |
| Fix the obvious in place, inside `paths:` | 113 | both |
| Leftover budget: over 30 minutes left, the next step on an unmet bar, repeated while one not shown unreachable remains | 75 (aicomplete 090), 102; 152 (helium-hustle 131 stopped with 54 minutes left, two bars unmet; an hour before) | both (`LEFTOVER_FULL` / `_LIGHT`) |
| Only unmet bar needs reads outside the prompt's scope: `ask` `design: true` before finishing partial | 151 (helium-hustle 112 finished partial, 1h26m left, unasked) | full (`LEFTOVER_FULL`) |
| A parked play-changing edit's sim red: patched when intended, else reported; its `parked P<n>:` line says which | 151 (helium-hustle 115) | parked section (`parked.SECTION`) |
| Working papers: the repo's `results` folder, committed, unless its CLAUDE.md says otherwise; under `out/` or git-ignored: `out/keep/<item>/` | 151 (fractals 072–082, 086) | full (`PAPERS` / `PAPERS_KEPT`) |
| Doc budget shown when the item names a trim, budget or over-budget doc | 151 (fractals 023) | section after the body (`docbudget.section`) |
| Fresh seeds after the diff review for any item with a bar read on seeds (rules, tuning, sim players, balance), not only a rules change | 123; 152 (helium-hustle 131 read fresh seeds before its review, and its fixes needed a second triple) | full (`REVIEW` / `REVIEW_ULTRA`) |
| `slow:` names its fix as existing (`use axes --runs 1`) or new (`needs a new early stop`) | 152 (helium-hustle 130's "an early stop would fix it" sent 131 on full careers though `--runs 1` existed) | all three report headers; full says to check the tool's flags first |
| **Measurement**: paired seeds, fresh seeds for a final read, timing on a quiet box, only ratios beside others, re-base only when alone | 74, 102, 117 (aicomplete 215) | full word for word |
| Re-read a quoted number from source | 74 | full |
| `progress` at start, milestones, a >15 min job, an estimate moving a third | 74, 103 | full; light start and long jobs |
| `outline` with a row per done-when item; staged: post it first | — | full |
| A prompt's "aim for about N hours" is the outline's target | 172 (fractal-wallpapers 138 planned 2.5 h past it) | full (`TIME_AIM`), the stage |
| Re-read the prompt after a compaction | 172 (fractal-wallpapers 138 parsed its transcript) | `SessionStart` hook (`compact`): names the prompt file |
| An `eta` names its source | 68 | full |
| Plan from the last tool return's clock | 86, 114 (aicomplete 143, 213) | both |
| Calibration freeze line, SE gap, seeds taken (the last only where the repo has a seed ledger, `kept.seed_ledger`) | 74, 86, 117, 180 (aicomplete 223, 234; geodes 004, 005) | *Calibrate* block |
| Servers on `CONDUCTOR_PORT`, detached, stopped (a started one with `stop`); `npm ci` first | 74, 84, 180 (aicomplete 135-138; geodes 001) | *Servers* block; light a port line |
| End a started job with `stop`, never `kill` (ends only its shell) | 180 (geodes 001) | full *Short calls*; the `start` tool text |
| Scratch in `out/<item>/`; the rest of `out/` is not fresh | 61, 116 (fractals 008, 010) | both |
| Working papers under the results folder, committed; readonly: in `out/keep/<item>/`, named at its kept path in report and carry lines (150) | 73 (aicomplete 079), 146 (helium-hustle 045: "committed" beside "commit nothing") | full (`PAPERS` / `PAPERS_READONLY`); light readonly the readonly line |
| Reusable reads in `out/keep/`, named in the report | 110, 117 | full |
| Scripts in files (read-only one-liners pass the hook) | 72 | full (a clause) |
| Heavy compute below normal priority, at most `{threads}` threads in all, children counted, half beside others (143: one budget; "leave 4 free" read as a second) | 72, 73, 143 | full; light `nice` and threads |
| A full test suite only between sims | 86 (aicomplete 142) | both |
| A load message is information: finish the unit, go smaller | 80, 82 | full |
| At most 2 heavy subagents, over any Workflow or Ultracode note | 73 | full |
| Helper briefs: rulings word for word, own scratch path; read-only helpers answer inline | 79 (aicomplete 111), 113 (website 006), 118 (aicomplete 239) | full |
| Messages and amendments outrank the prompt; answer by `progress`; helpers pass them up; `resume`/`answered` | —, 110 | full; light one line |
| *Short calls*: under `foreground_seconds`, background longer, `wait_for`, never end the turn to wait | — (wordwarriors 034), 82 | both (`CALLS` / `CALLS_LIGHT`) |
| A background subagent: `wait_for` with `agent` (its id) and `minutes` near its length, never a path nothing writes | 128 (helium-hustle 027, 030); 151 (fractals 086, 022: any subagent ending a wait cost ~10 calls a fan-out) | both (*Short calls*); since 151 only the named subagent ends a `wait_for`, others are counted in its return (`executors.md`) |
| ETA: the outline's steps summed, revised per step, then by rate; `(to the cap)` only for the whole limit | 68, 128, 176 | full; the `eta` field |
| Worktree: commit to the branch, never touch `main` or the main checkout | — | both (`WORKDIR_TREE` / `_LIGHT`); hooking it needs the shared-link list |
| `paths:` only | — | both; the merge's branch check enforces it |
| `write_roots` writable | 114 (fractals 050) | both |
| Readonly: nothing merges, so ledger entries go in `carry:` | 79 (aicomplete 109) | both |
| *Running beside you*; the latest return rules | 74 (aicomplete 080, 081) | both |
| **Diff review** before the report: one read-only subagent, the diff, rulings, done-when, *What failure looks like*; one more pass at most; a `Diff review:` line; a rules change gets it before fresh seeds, a config self-check is not it (144, from *Calibrate*: aicomplete 300) | 123, 144 | full, writable, not template; Ultracode's adversarial review counts |
| Report header, statuses (`done` / `partial` / `red`, a soft-band miss is `done`), the report-path line | 74, 109, 114, 117 | both word for word |
| Declared `max_hours` a target; none no limit; a stop for time names its limit | 165 (helium-hustle 200, 203) | `preambles.md` *Time* |
| A `spare time` outline row; the final read ~40 min before the cap; an early end needs `nothing useful left:` | 184 (helium-hustle 378, 385; geodes 011-017) | full, with a time target (`SPARE`) |
| A long Python CLI runs unbuffered (`python -u`) | 184 (fractals 175: a `start`ed log empty 10 min) | full, *The box* |
| An art or render round gets the diff review and a whole-record check before its final high-res pass | 184 (fractals 176: two full redraws, one ~50 min) | full, *Diff review* (both forms) |
| Parts lines exactly `1: done — <why>`, `A<id>: …`, not a bullet | 184 (helium-hustle 379) | both |
| `warnings:` from the repo's *Warning checks*; `unchanged from main`; never changes status | 109, 113, 121 | full; light the header line |
| Warning checks alone, foreground, to a file | 165 (helium-hustle 200) | full (`RUN_CHECKS`); light header |
| Readonly items skip the warning checks: `warnings: as on main` unless they ran a check their read depends on (read as `none`) | 146 (helium-hustle 045: a 100 s wasm build measuring nothing it touched) | full (`RUN_CHECKS_READONLY`); light the readonly line |
| `partial:` when partial: each unmet bar and why, `matt: ` on one only his call is left on, naming its question or `## For Matt` choice (all such: no retro; conductor checks the naming, 132) | 131, 132 (aicomplete 264) | full only (light at its word cap) |
| Report: what changes for the planner first, ~60 lines, answer every message, flag a two-change comparison, tests only for an unfixed red | 74 | full; light answers by number |
| Pickers: manifest schema, `pick:` line, never delete a round | 79, 121 | *Pickers* block |
| Audit notes under fixed headings | 75; 146 every readonly item but a watch (helium-hustle 045) | *Audit notes* block (`templates/audit.md`), in light too for a readonly item |

## Dropped in 123

| Rule | Origin | Why |
|---|---|---|
| Ask when the result rests on your reading of a scope line | 74 | Covered by "a wrong guess would waste real work" and the design asks. |
| Estimate in round trips (~15 s) plus measured run times | 84 | `progress` and `wait_for` returns carry the clock and time left. |
| Never kill and relaunch work for load alone | 82 | Folded into "finish the unit in flight, start the next one smaller". |
| Ultracode's "every substantive task" says when, never how big | 68 | The 10-agent cap is hooked. |
| Split helpers by file (same crate: a `git archive` copy, or after the lead) | — (aicomplete 040; 165) | the `isolation: worktree` refusal |
| Blocked time doesn't count toward the limit (in *Asking*) | — | The time-limit line says it. |
| Light: 2 heavy subagents, `~/.claude`, elevation spelled out | 73, 74, 76 | A light item rarely fans out; the rest is hooked. |
