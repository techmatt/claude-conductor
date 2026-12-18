# Warnings

A report's `warnings:` line carries automatic warnings of any kind to the planner and
Matt without anyone hunting for them.

Warnings are surfaced, never gated: one never changes an item's status, stops it or holds
its queue. Projects define their checks; conductor carries and shows what trips.

## The line

```
warnings: none | <kind>: <what tripped>[; <kind>: <another>]
```

A header line beside `slow:` and `friction:` (`reports.md`), read the same way: anywhere in the
header block, absent is no problem, `none` is none, and so is any value saying there are
none — `no warnings`, `no`, `-`, empty, any case, a trailing period (`warns.says_none`) — and a
readonly item's `as on main` (it skips the checks, `preambles.md`). The kind is
one word (`design`, `data`, `perf`, `docs`, `security`, or anything a project defines);
a part without `<kind>:` counts as `other` (`warns.warning_parts`). Conductor adds a
`header:` part when the header lacked `blocks` or `carry` (not a red), and a `parts:`
part for a numbered prompt part or amendment the report has no line for (`reports.md`,
*Parts*). Every preamble (full,
light and watch) asks for it: the executor runs its repo's checks and reports what
trips, and may raise any other warning it notices.

A repo without checks is fine: the full preamble says so, and a part saying the repo
has no *Warning checks* section is dropped wherever warnings show (`warns.warnings_text`,
`NO_CHECKS_RE`), so it neither leads a report nor counts as a repeat.

## Declaring a project's checks

Two places, either or both, no conductor change needed:

- **`CLAUDE.md`, a *Warning checks* section**: the checks in prose (what to run, what
  trips, which kind). The preamble points every executor at it by that name, so it is
  the natural home for a check that needs judgement or only applies to some items.
- **`warning_checks` in `[repos.<name>]`** (`conductor.toml`, `control-folder.md`): a list
  of commands, named in the preamble as "and `<command>`; …" so every executor runs them
  before its report. Use it for a script that prints what trips.

A command should exit 0 and print one line per tripped check, `<kind>: <text>`, which
the executor copies into its line. Example, aicomplete:

```toml
[repos.game]
path = "../aicomplete"
warning_checks = ["uv run python tools/design_check.py --brief"]
```

A new project is offered checks for its domain at setup (`claude-ai-new-project.md`).

## Where warnings show

- The `finish` event carries `warnings` as written (`events.md`); `conductor events`
  and the inbox's event lines add ` · **warnings: …**`.
- **`## Warnings`** in `inbox.md` and `session.md` (after *Questions* and *Staging questions:
  open rulings*, before *Unreviewed reports*) and in `review.md` (before *Unreviewed
  reports*): one line per unreviewed finish that raised any, `- <item> (<status>,
  finished <clock>, #<id>): **<kind>**: <text>; …`, then for each repo a line counting
  the kinds shown that repeat in its last five reports: `- repeated in `<repo>`'s last 5
  report(s): design ×3 (205, 206, 207)`. A line leaves once its report is reviewed.
- **Standing warnings fold**: a part (kind and text, case and spacing aside) that
  its repo's last reviewed report also raised is left off its item's line and shown once
  per repo, `- standing in `<repo>`, unchanged since <num> (reviewed), again on <nums>:
  <kind>, …` (kinds only; the text is the reviewed report's), so new warnings stand out. An item with only standing parts has
  no line of its own; a changed number is a new warning.
- **Unchanged from main**: the full preamble (light has no room) asks for `<kind>: unchanged
  from main: <text>` when a warning is the same as on main or its check measures nothing
  the item touched. Such a part (`warns.unchanged`: the marker, or a paraphrase like "the
  same as on main", "pre-existing", "unchanged by this item", "changes no rules") leaves its
  item's line and shows once in the repeat line, `balance, unchanged from main on 016, 017`,
  even when its kind repeats in no other report; an event line shows it unbolded. A new or
  changed warning still leads. Parts split on `;` outside
  parentheses only.
- **Maintenance facts** (`session.md`): per repo, ``- `warnings:` kinds repeated in the
  last N report(s): <kind> (<numbers>); …`` or `none`, like `slow:` and `friction:`.
- **No toast**: warnings are panel only (`toasts.md`).

The planner raises a `warnings:` line to Matt first, with the item's own judgement
(`planner.md`, *Reading a report*).
