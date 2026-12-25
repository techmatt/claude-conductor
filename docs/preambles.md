# Preambles

What conductor tells an executor before the item body. How it is launched, its MCP and
settings files, `wait_for` and message delivery: `executors.md`. Every rule a preamble
carries and where it lives (text, hook or dropped) is in the rule ledger, `hooks.md` and
`preamble-rules.md`. This file is the structure: which text an item gets, and what each is for.

The preambles are short general guidance, not one rule per incident. A rule a hook enforces
keeps at most a clause; a rule dropped comes back when a retro or a `friction:` line shows its
failure again, preferably as a hook.

## Where the text lives

Every preamble and block is a Markdown file in `src/conductor/templates/preambles/`, beside
the maintenance templates; open one to read the text an executor gets. `preambles.py` reads
them at each launch (again only when a file changed), so an edit takes effect on the next
launch without a restart. `executor.py` chooses the texts and fills them in.

- A file holds one text named after it (`full.md`, `light.md`, `watch.md`, `pick.md`), or
  several, each under a `<!-- name -->` line (`time.md`, `blocks.md`, `parts.md`, `stage.md`;
  `carried.md`: what other modules add, through `preambles.text` with the blank lines around
  it: the API-wait and cut-off resume heads and their amendment lines, *Doc budget*, *Kept
  reads*, *Parked edits*, *Already ruled or deferred*, the merge executor's prompt, a fork's resume paragraph, an item's `config:`, *Remote workers*).
  `picks.section` stays in code: it is built row by row.
- Placeholders are `{{name}}`, as in the maintenance templates, filled in one pass: a value
  holding `{{…}}` (an amendment, a gist) is never filled again. One with no value is an error.
- A text is stripped of the blank lines and spaces around it; `executor.py` adds what joins it
  to its neighbours, so trailing blank lines in a file never change what is sent.
- Word caps (tests): the full preamble up to `{{calls}}` 1,100 words, `light.md` 360 and a
  rendered light preamble 450, a rendered watch 300 (raised 2026-12-18: rewording rules to fit
  cost more than the words; slack stays slack, never room for new rules).

## Three preambles

Chosen by conductor, never by front-matter:

- **Watch** (`watch.md`) for `W<n>_watch` items: one `progress` line, scratch, messages, the
  time limit and the report rules. An `E<n>_emergency` item gets it too, role `emergency
  response`, with no workdir line (its template says where it may commit) and a hook that is
  not readonly (`emergency.md`).
- **Light** (`light.md`) for a small item (`executor.is_light`): a body under 150 words
  (`LIGHT_WORDS`), none of `ultracode`, `template`, `resume`, `audit` or an explicit
  `max_hours`, and nothing that could produce candidates (`PICK_RE`: a short art round needs
  the picker schema). The rules a short job can trip on and none of the ceremony: no outline,
  ETAs, pickers, servers or diff review.
- **Full** (`full.md`) for everything else: the time sentence, then *Files*, *Asking*,
  *Latitude*, *Measurement*, *Progress*, *The box* and *Messages*, the optional blocks, where
  it works, the **report-path line** (word for word: `tests/fake_claude.py` and the restart
  preamble find the path by it), the header, the status definitions and the report rules.

A template item other than a watch always gets the full one, as do `audit` items and resume
items (with *Resumed*).

## Time

`executor.time_text`, from `time.md`. A declared `max_hours` is a target to use
(`time_budget`); none declared is no time limit, the kill only the backstop (`backstop_hours`),
named as not a budget (`time_none`). Both add `time_aim` and `time_stop`: a prompt's own "aim
for about N hours" is the outline's target whatever the limit (the stage gets it too), and an
item that stops for time names the limit it assumed. With a declared `max_hours`, or a body
naming spare time (`SPARE_RE`), `spare` follows: a `spare time` outline row, the final read
~40 minutes before the cap, and a `nothing useful left: <why>` line to finish earlier. Light
says each in one line (`time_light`); the stage and the resume head have their own pair
(`stage.md`). `extend:` (`signals.md`) moves a running item's limit; the executor is told.

## Optional blocks

In `blocks.md` unless named:

- *Short calls* (`calls`; light `calls_light`): the `foreground_seconds` cap and how to wait
  (`wait_for` on a pid or a subagent, waits kept in the lead), with `calls_bg` naming the repo's
  `background` globs; none when the cap is 0 (`progress.md`, *Short calls*).
- *Servers* (`servers`) where the repo can serve (`executor.has_servers`: a run target's `cwd`
  in the repo, or a `package.json` at its root or one folder down with a `dev…` or `preview…`
  script). Light gets `port_light` instead.
- *Calibrate* (`calibrate`) for `rules: true` or a body naming a gate, band, target or seed
  count (`executor.wants_calibrate`): the freeze line. `calibrate_ledger` adds taking farmed
  seeds in the repo's seed ledger, only where it tracks one (`kept.seed_ledger`) and farmed
  ranges are seeds (not `range = "cases"`).
- *Pickers* (`pick.md`) and the header's `pick_line` when the body could produce candidates
  (`executor.PICK_RE`; schema: `picks.md`).
- *Audit notes* (`templates/audit.md`) for `audit` items, note-keeping templates and every
  readonly item but a watch, in the light preamble too, with `audit_fix` for a writable
  `audit: true` item (`audits.writes_notes`).
- **Diff review** (`review`) for a writable full item that isn't a template: one read-only
  subagent reviews the item's whole diff against its base (the worktree's base, or the main
  checkout's head at launch: `run["repo_head"]`) before the report, which carries a `Diff
  review:` line. An `ultracode` item gets `review_ultra`: its adversarial review counts as this
  one. Light, template and readonly items skip it.
- *Numbers only* (`numbers_only`; light `numbers_only_light`) for a writable item without a template: a change the repo's
  docs define as that skips the diff review and reports in a few lines (`reports.md`).
- **Standing rulings**: when the item's worktree (else the repo's main checkout) has
  `docs/rulings.md` (`executor.has_rulings`), *Latitude* names it first among the locked rulings
  (`parts.md`: `rulings_full`, `rulings_light`) and the diff review's brief carries it
  (`review_rulings`, `review_ultra_rulings`). A watch never gets it.
- *Data outside git* (`external`) for an `external_data` item.
- *Matt's images* (`images`) for an item with `images:` (`images.md`).
- The memory budget (`memory_budget`) where one is set, never for a watch (`memory.md`, *Budget*).
- The config lines (`config`, in `carried.md`) for an item with `config:` (`items.md`).
- Stage, resume and amendment texts (`stage.md`): `worktrees.md`, *Staging*.

Template texts follow the preamble unchanged, then `leftover` (`leftover_audit` for a self
audit; none for a watch, a bug hunt or a readonly item), then what the planner or conductor
added under a `who_…` line.

## Readonly items

A readonly item in a worktree, light or full, gets the `readonly` line in place of the
worktree's commit and merge paragraph, and no leftover step. Not a watch, `readonly_carry` adds
that nothing merges, so seed-ledger entries and anything the prompt says to commit go in
`carry:`. Its working papers go in `out/keep/<item>/`, named at their kept path (`kept.papers`;
full: `papers_readonly` in *The box*, light: `readonly_light`), and it skips the repo's warning
checks, reporting `warnings: as on main` (read as `none`) unless it ran a check its read
depends on (`run_checks_readonly`).

## Filled in at launch

- **Running beside you now** (`running_now`) ends the working-directory lines of a full or light
  preamble: the project's other items executing or in setup, any repo, not paused, no watch, or
  "nothing" (`talk.running_beside`, kept in the run record as `running_beside`). An `alongside`
  item can start later, so on a change the next `progress` or `wait_for` return ends with the
  new line, once. Other projects' daemons don't show here; *Now*'s load line does. Items warned
  about starting beside each other get `beside`, and each one already running a `beside_tell`
  message.
- **Port.** Every launch (a resumed stage too) gets a TCP port of its own: free at launch, from
  the OS's ephemeral range, never a run target's or tool's, another live item's or the
  picker's. It is in the run record and the `start` event (`port`), and in the executor's
  environment as `CONDUCTOR_PORT`; the preamble names it only where the repo can serve. Stages
  and merge executors get none.
- **Threads.** One budget: `{{threads}}`, `load.run_threads()` (the box's threads less
  `load.FREE_THREADS`, 4, and 2 of headroom), counting child processes. `load_high` logs under 2
  free for ~3 min and messages only an item that is a real share of it; a Git Bash `nice -n 10`
  gives `BELOW_NORMAL` on Windows, inherited by children.
- **Scratch.** The daemon makes `out/<item>/` at launch; `out/keep/` stays shared and outlives
  the worktree (`worktrees.md`, *Kept reads*). `out/` is ignored before every launch and stage
  (`git.ignore_locally`: `/out/` in `.git/info/exclude`, never committed). Working papers go to
  the repo's `results` folder (default `experiments/results`), or, where that is under `out/`
  or git-ignored, to `out/keep/<item>/` (`papers_kept`, `kept.no_results`).
- **Warnings.** The header's `warnings:` line names the repo's CLAUDE.md *Warning checks* and
  its `warning_checks` (`executor.checks_text`; `warnings.md`).
- **Writable roots.** `write_roots` (`control-folder.md`; default `open_roots`) are named
  writable (`writes`) and the only-file line allows them; not readonly items or watches.
- **Doc budget.** A writable item whose body (or template) names a trim, a doc or size budget,
  an `N KB` figure, or a repo doc over `doc_budget_kb` gets a *Doc budget* section after the
  body: which files count, the limit in bytes (1 KB = 1,024 here, as the digest measures), the
  repo's `doc_budget_exempt`, and each doc over it on main with its bytes; the report gives each
  trimmed doc's bytes before and after (`docbudget.section`).
