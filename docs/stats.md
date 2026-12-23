# Stats

`conductor stats [project] [--weeks N]` (`src/conductor/stats.py`) prints a scoreboard
read from one project's `events.db`, so changes to how items run (a preamble rewrite, the
diff review, the Opus / Fable toggle, a template's rules) are judged by numbers, not feel.
A planner gets the same text from `read(what="stats", project, weeks?)` (`mcp.md`; `name`
may carry the weeks too). It only reads: no events, nothing a daemon does changes; past
`events.db` it reads only this checkout's `prompts/ledger.md` (*Conductor's own prompts*).

`project` is a name the app remembers (or a `*-control` folder beside this checkout holds),
or a control folder; with none, `$CONDUCTOR_CONTROL`, then the current folder. `--weeks`
(default 4) counts this week; weeks start Monday, local time. The text stays near 4 KB.

## What it shows

- **Items without a template, per week and model**: finished (each item's last `finish`
  in the week), `done/partial/red`, the share whose report had a real `friction:` or `slow:`
  line (not missing, empty or `none`), median hours (first `start` or `stage` to `finish`)
  and median cost (`finish` `cost_usd` plus any `staged` cost), questions asked (`ask`) and
  how many timed out to their default (`default`). The model is the `finish` event's (else
  the `start`'s), short (`fable-5-2`); runs with no model recorded show `unrecorded`.
- **Spend per week, by kind**: every finished item, `feature` (no template) or its
  template (`bug_hunt`, `self_audit` for retros, `watch`, the cleanups), largest first, with
  its share of the week's dollars and its executor hours; past five kinds the rest are
  summed as `other`.
- **Where the $ went** (*Tokens* below): per week, over the items whose `finish` has a
  `spend`, the dollar share by token part (`in`, `out`, cache `read`, cache `write`) and
  the subagents' share (`sub`, of the whole, across parts), then the median feature
  item's same five shares (watches, many and cheap, would set an all-item median).
- **Yield of the safety work** (*Yield* below): per week, bug hunts and cleanups
  (`*_cleanup` but `disk_cleanup`): found, fixed and dollars per fix from their `findings:`
  header, `unrecorded` without it; and the diff review over the items whose report has a
  `Diff review:` line: found / fixed / rejected totals and the share where it found nothing.
- **Friction over the bar**: per week, the share of finished items whose `friction:`
  cost passed the bar (`friction_over`: 15 minutes and 10% of the item's time,
  `reports.md`), then those items' `friction_min` summed, labelled rough: the minutes are
  the executor's own estimate. Items whose `friction:` names something with no minutes
  are counted apart as `N without minutes`.
- **Conductor's own prompts**: dollars and runs per week from the `[$12.34, <date>]` that
  `tools/prompts.py done` puts on the ledger's `done` and `stopped` lines (*Conductor's own
  prompts* below); `unrecorded` without one. The same line in every project's stats;
  `$CONDUCTOR_LEDGER` names another ledger (the test suite's).
- **Corrections**: items queued in the week to fix a finished one, of the non-template
  items queued, with the reason and the item numbers.
- **Planner writes per session**: a session runs from its `session:` checkpoint to the
  next. Each week's mean, then the latest six sessions: requests (and how many were
  refused), planner signal files, items queued and rewritten (`enqueue` / `edited`, not
  conductor's own watches, retros and, in old logs, backlog draws), amendments and
  answers `by: planner`, `other` (the server's proposed and parked writes, and old backlog
  writes, `planner_write`), then each of
  those writes by route: `mcp` (through the MCP tools) and `bridge` (the rest).

## The corrections rule

Cheap and stable, from what the log carries. An item counts when it is queued with no
template and:

- `resume_of` is set (`resume`), or
- a `depends_on` names an item already finished when it was queued (`depends`), or
- its slug holds a finished item's number in its repo (`fix_278`) or the word `followup` /
  `followups` (`name`);

and every `land:` begun (`land`: a kept red branch put on main) counts as one.

It misses a fix asked for in an unrelated item's prose, a follow-up whose name doesn't
point back, an amendment to a running item, and a planner's own edit. It overcounts a
`followups` item that is new work, and a `depends_on` used only for ordering. Retros
(`self_audit`) are not corrections; their spend shows under *by kind*.

## The planner counts

Every write through the MCP server carries `via: mcp` in its events (`mcp.md`,
*Attribution*): a write is `mcp` when its event says so (for an event without `via`, only signal files
named `planner-<stamp>-<nnnnnn>.signal` and requests named `…-mcp…` can be told), else
`bridge`. An item `approve:` moved into the queue counts as queued but on neither route:
the approve signal was the write. Reads (`status`, `read`) leave no trace. Proposed
and parked writes over the bridge log no event, so `bridge` misses them.

## Tokens

A `finish` (and a `staged`) carries `spend` (`spend.py`), from the result line Claude
Code ends the run with: `tokens` and `usd` by part (`input`, `output`, `cache_read`,
`cache_write`, 5-minute and 1-hour writes together), `sub_usd` (the subagents': the total
less the lead session's `usage` priced at the lead model; a lead model the run's
`modelUsage` lacks is taken as its costliest) and `unpriced_usd` (models `models.PRICES`
lacks: their dollars, unsplit). The result's `modelUsage` gives each model's tokens; the
prices (`models.PRICES`, $ per million: Opus 5.6 and 5.5 4 / 20 / 0.2 / 5 / 8, Fable 5.2 8 / 40 /
0.2 / 10 / 16 for input, output, cache read, 5 min and 1 h write) were fitted from 650
results with no residual (Opus 5.6: Anthropic's models page and two live results). A resume fork's parts are scaled to its own cost. A run that resumed its stage's session
already counts the stage (`spend.total`); only another session's stage is added. A new model
goes into `PRICES` when it ships; until then its share is `unpriced_usd`. Old finishes
have no `spend` and read as unrecorded.

## Yield

A finish carries `findings: [found, fixed]` from its report's header line `findings: N
found, M fixed` (bug hunts, cleanup, general and content cleanups ask for it), and `diff_review: [found, fixed, rejected]` from the
first body line starting `Diff review:` (`report_header.counts`): `N found` and `M fixed`
anywhere on it (`12 found (8 distinct), 7 fixed`), `K rejected` or `K not fixed`, else
found less fixed. 361 of the 365 such lines in three projects' reports read; the rest say
`none run` or `skipped`.

## Conductor's own prompts

`tools/prompts.py done <name> <report>` (and `stopped`) prices the Claude Code session it
runs in: `$CLAUDE_CODE_SESSION_ID`'s transcript under `~/.claude/projects/*/` (or
`$CLAUDE_CONFIG_DIR`) and its subagents' and workflow agents' (`<id>/subagents/**`), each
assistant message once, from the run's start (`start` lines carry `(at <iso time>)`; a cleanup pass's own start line, its clock time today). Checked against 174 executor
sessions' `total_cost_usd`: the median differs by 0.001%; the misses were sessions resumed
across processes and post audits (forks), neither of which a prompt session is. With no
session id, start or transcript, or a model without prices, the line says `[$?: <why>]`.
