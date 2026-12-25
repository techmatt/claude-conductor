# Ultracode

Claude Code's ultracode is a session setting: once it is on, the session
is told "Ultracode is on" and uses the Workflow tool (multi-agent orchestration) on
every substantive task. In 2.1.302, probed with headless `-p` runs in the sandbox
(Opus 5.5) that quoted their own context:

| route | ultracode on? |
|---|---|
| `"ultracode": true` in the `--settings` file | **yes** |
| `--effort ultracode` | **yes** (also sets effort `xhigh`) |
| the word `ultracode` in the `-p` prompt | no: the keyword triggers only in typed input, never in `-p` |
| a message (`tell:`) saying "use ultracode", delivered by the PostToolUse hook | no: hook context is not the user's prompt |
| the `--settings` file rewritten mid-run to add the key | no: read once at launch |

So conductor uses the first route. Proven through conductor in the sandbox: an
`ultracode: true` item's session carried the "Ultracode is on" notice. Ultracode does
not force a workflow: the notice leaves trivial turns solo, and the executor judges
what counts. A 23-file doc audit (`sandbox/043`) was done solo, without a workflow.
So `ultracode: true` pays off on genuinely large work. Nor on sim-heavy work: a sim is one
process to wait on, not parts to fan out; `planner.md` says to leave it off such items.
An item with `ultracode: true` front-matter
launches (or resumes, after staging) with the key in its `--settings` file; a stage
or merge executor never has it. Switching *mid-run* has no route (a `tell:` is an
ordinary message): queue the work, or a follow-up, with `ultracode: true`. A
Workflow call needs no approval in an executor (`--dangerously-skip-permissions`), and
the Workflow tool is present in every `-p` session; only the opt-in differs.

**Fan-out.** The preamble's subagent rule wins over Workflow's and Ultracode's own notes: at most
2 heavy subagents at once, light reviewers batched, and at most 10 agents per Workflow, finders and
verifiers both, unless the prompt gives another number (`hooks.md`, `preamble-rules.md`). "Every
substantive task" decides when to use a workflow, never how big one is. A diff review of a rename or term change is a grep
for the old term, not a workflow (`review_ultra` in `templates/preambles/blocks.md`). Conductor enforces what it can see before a
Workflow runs (`fanout.py`): a script that declares `const MAX_AGENTS = <n>` over 10, or makes more
than 10 `agent(` calls with no fan-out, is denied with the reason; a fan-out with no
declaration is taken as 10. Slicing a fan-out to fit is the executor's; the run itself isn't counted.
Ten is a ceiling, not a target: a report-only part gets at most 3 readers and only its major
findings are checked, unless its template sets its own counts. A helper's brief quotes the prompt's rulings word for word, never a paraphrase.

**No `isolation: worktree`.** Claude Code puts an Agent or Workflow helper's worktree in
the main checkout's `.claude/worktrees`, even from an item's worktree,
and the preamble forbids touching the main checkout. The hook refuses it (`hooks.md`), naming the way round for a helper in the lead's own crate (a `git archive HEAD <paths> | tar -x -C out/<item>/<helper>` copy that hands back a patch for `git apply --3way`, or after the lead; the full preamble says the same);
there is no setting for the folder, only a `WorktreeCreate` hook that would take over
creating the worktree.

**Diff review.** Every writable full item reviews its diff before its report (`preambles.md`); an ultracode item's adversarial review counts as that review, and its
report carries the same `Diff review: N found, M fixed, K rejected (why)` line.
