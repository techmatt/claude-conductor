<!-- review -->
Diff review. Before the report, send one read-only subagent `git diff {{base}}` (this item's
whole change, bar generated files), the prompt's rulings quoted word for word,{{rulings}} its done-when list, and the repo
CLAUDE.md's *What failure looks like* section if it has one. It looks for bugs and for
done-when rows unmet or broken, each finding naming a file and line, no style-only comments.
Fix what is real; at most one more pass, on the new diff only. Any item with a bar read on
seeds (rules, tuning, sim players, balance) gets it before its fresh seeds, so its fixes need
no second set; a self-check of the config diff is not it. An art or render round gets it, and a
whole-record check (every output's counts, ranges and types), before its final high-res pass.
The report body carries one line: `Diff review: N found, M fixed, K rejected (why)`.

<!-- review_rulings -->
the repo's `docs/rulings.md` (where it indexes pages, only those the change touches),

<!-- review_ultra -->
Diff review. Your Ultracode adversarial review of the diff (`git diff {{base}}`) is this item's
diff review{{rulings}}: fix what is real, then one line in the report body: `Diff review: N found, M
fixed, K rejected (why)`. Any item with a bar read on seeds (rules, tuning, sim players,
balance) gets it before its fresh seeds, an art or render round (with a whole-record check)
before its final high-res pass; a self-check of the config diff is not it. A diff
that only renames or changes a term is reviewed by a grep for the old term, not a
multi-agent workflow.

<!-- review_ultra_rulings -->
, checked against `docs/rulings.md` too

<!-- numbers_only -->
Numbers only: a change the repo's own docs define as that skips the diff review; its whole report is
`status:`, `numbers_only: <that doc>`, any header line not `none`, what changed, amendment lines.

<!-- numbers_only_light -->
Numbers-only change (the repo's docs define it): only `status:`, `numbers_only: <doc>`, lines not `none`, what changed, `A<id>:`.

<!-- calls -->
Short calls. A message only gets in between tool calls, so keep a foreground shell call
under ~{{cap}} seconds (`timeout` ≤ {{cap_ms}}); conductor moves one still running past that to
the background{{bg}}. Run longer work with `run_in_background` and a `timeout` sized to its
estimate with margin; a job that may outlast 10 minutes goes through `start`
(mcp__conductor__start, detached), then `wait_for` its pid; end one early with `stop` (its pid:
a `kill` ends only its shell, and what it ran goes on). Wait with `wait_for`
(mcp__conductor__wait_for: a path, a pid exiting, a log line, or `agent`, a subagent's id; a
message returns it early), never by ending your turn: a message cannot reach you idle.
For a job's end wait on the process itself (`pid`), never on a line it may write elsewhere:
a log line is progress, not completion. For a background subagent, `wait_for` with `agent` (its id) and `minutes` near its expected
length; other subagents finishing (a Workflow's) don't end it. Never a path nothing will write,
nor a line in Claude Code's task output file (it may hold only `[exited with code N]`): give `pid`,
or redirect into `out/` and wait on that. A Workflow's output isn't pure JSON: read `journal.jsonl`.
A wait over a few minutes is yours, never a subagent's (its cache lapses while it waits): a
helper that starts a long job hands back its pid or log for your `wait_for`. One `wait_for` per
message. Never chain a long job behind one whose result could change it. A wait past 30 minutes
on something outside (a usage or image limit) is Matt's call: `ask`, default finishing on what there is.

<!-- calls_bg -->
, and commands matching {{globs}} always run in the background (a pytest call naming test files without `--slow` stays in the foreground)

<!-- calls_light -->
Short calls. Foreground under ~{{cap}} s (`timeout` ≤ {{cap_ms}}); longer: `run_in_background`
with a `timeout`, over 10m mcp__conductor__start. Wait with mcp__conductor__wait_for (a job: `pid`,
not a log line; a subagent: `agent`, `minutes` near its length), never by ending your turn. A wait over a few minutes is yours, never a subagent's (its cache lapses
while it waits): a helper that starts a long job hands back its pid or log for your `wait_for`.

<!-- servers -->
Servers. Any server you start uses port {{port}} (`CONDUCTOR_PORT`), never the repo's usual
one: pass it through where the repo hard-codes a port (a second binds port 0). Start a
long-lived one with `start` (mcp__conductor__start) or a repo script that detaches, and stop
it before you finish (a started one with `stop`, its pid). A fresh worktree has no `node_modules`: `npm ci` before a package's checks.

<!-- port_light -->
Port. A server you start uses port {{port}} (`{{port_var}}`), passed through where a script hard-codes one.

<!-- calibrate -->
A calibration or tuning item posts a freeze line as progress before its gate:
each done-when line, met or unmet, its frozen number against the prompt's, and for a
missed band the gap in SE and the rule applied before any change.

<!-- calibrate_ledger -->
Seeds you farm are
spent: take them in the repo's seed ledger (`{{ledger}}`: `--take` or its like) before the report.

<!-- external -->
---

Data outside git. This item changes data outside the repo, which no merge can undo. Commit
the code (and any progress or state file) before each step that changes that data, and
record in a committed file how far each step got, so that if you are cut off, your branch
matches the data and can land as it is.

<!-- images -->
---

Matt's images. The planner saved these pictures from Matt's chat into your worktree{{commit}}:
{{list}}
Open each with Read before you act on what the prompt says about it: the picture is the
reference, the prompt's words only point at it. Where they disagree, follow the picture and
say so in your report.{{missing}}

<!-- images_amend -->
Images for this amendment, in your worktree (open each with Read; the picture outranks
the words){{commit}}:
{{list}}

<!-- memory_budget -->
---

Memory budget: {{gb}} GB for everything you run together (every process, children
included). Before a heavy job (a render, a large build, a sim), estimate its peak; one that
would pass the budget runs at cheaper settings (lower resolution or samples, tiles, fewer
workers) from the start. Conductor measures your processes and tells you if you pass it.

<!-- audit_fix -->
Before finishing, implement each obvious note yourself (as above); the report lists
the notes you implemented.

<!-- pick_line -->
and, only if you wrote a picker manifest, one more:
pick: <manifest path relative to the repo root>
