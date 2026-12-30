<!-- workdir_main -->
Your working directory is the code repo `{{repo}}` ({{repo_path}}).

<!-- workdir_tree -->
Your working directory is a git worktree of the code repo `{{repo}}`: {{cwd}}, on branch
`{{branch}}`, cut from `{{main}}` at {{base}}. Commit your work to this branch and leave
nothing uncommitted. Never check out, commit to, rebase or push `{{main}}`, and never
touch the main checkout at {{repo_path}}. When you finish, conductor rebases this branch
onto `{{main}}` and fast-forwards `{{main}}` to it; uncommitted changes make the item red. The
branch lands as one commit, so a repo rule asking for a change in its own commit can't be met by
splitting yours: put its before and after in the report.{{shared}}

<!-- workdir_tree_light -->
Working directory: a worktree of `{{repo}}`: {{cwd}}, branch `{{branch}}`. Commit
everything (uncommitted is red); never touch `{{main}}` or the main
checkout ({{repo_path}}).{{shared}}

<!-- readonly -->
This item is readonly: commit nothing and change no tracked file. Conductor checks the repo afterwards and marks a change red.
Before reporting a design bug ("does nothing", "never happens") as fact, check it against the code or a test; else label it unverified.

<!-- readonly_carry -->
Nothing merges, so {{ledger}}anything the prompt says to commit go{{es}} in `carry:` for the planner.

<!-- readonly_light -->
Working papers go in `out/keep/{{item_name}}/`, kept at `{{papers}}`: name files there in your report and `carry:` lines, never `out/keep/`. Skip the warning checks (`warnings: as on main`) unless you ran one your read depends on.

<!-- papers -->
Working papers the prompt asks for go
under the repo's results folder (`{{results}}/{{item_name}}/`), committed (unless the repo's CLAUDE.md files them elsewhere); read outputs
a later item could reuse go in `out/keep/`, kept at `{{kept}}` for your report to name (it then stays a week, else until 3 newer items keep theirs).

<!-- papers_kept -->
Working papers the prompt asks for, and read
outputs a later item could reuse, go in `out/keep/{{item_name}}/` (this repo commits no results folder: the report carries what matters). It is kept at
`{{papers}}`, a week once your report names it: your report and `carry:` lines name files there, never `out/keep/`.

<!-- papers_readonly -->
Working papers the prompt asks for, and read
outputs a later item could reuse, go in `out/keep/{{item_name}}/` (nothing you write commits). It is kept at
`{{papers}}`, a week once your report names it: your report and `carry:` lines name files there, never `out/keep/`.

<!-- run_checks -->
run them before the report, alone, never chained, output to a file in your `out/` folder: in
their own foreground call, or over a minute through `start`, waiting on its pid; no such section is fine

<!-- run_checks_readonly -->
readonly: skip them and write `warnings: as on main`,
unless you ran a check your read depends on: then what it tripped

<!-- paths -->
This item declared `paths:` {{globs}}. Change nothing outside them: conductor checks what the branch changed and marks anything else red, unmerged.{{prose}}

<!-- prose -->
Prose files ({{globs}}) are exempt: update them as the work needs; another item may edit them at the same time, and conductor merges them textually.

<!-- writes -->
Writable outside the repo: {{roots}} (the project's `write_roots`). Write there as the work needs (keeps, galleries, sync output; never your screenshots); `paths:` covers only the repo.

<!-- writes_light -->
Writable outside the repo: {{roots}}.

<!-- beside -->
Beside you. Conductor started you beside other items in this repo, each in its own worktree and merging on its own:
{{items}}
They are likely unrelated to yours: stay out of their areas, and say in your report if you had to touch them.

<!-- beside_tell -->
{{item}} started beside you: {{gist}}. Likely unrelated; avoid those files, and say in your report if you had to touch them.

<!-- running_now -->
Running beside you now: {{items}}.

<!-- only_one -->
That file is the only thing you may write outside the working directory.

<!-- only_two -->
That file and the audit notes file named above are the only things you may write outside the working directory.

<!-- only_light -->
Nothing else outside the working directory

<!-- roots_too -->
and the writable folders above

<!-- rulings_full -->
`docs/rulings.md`, read before you start;

<!-- rulings_light -->
(`docs/rulings.md`: read it first)

<!-- leftover -->
**Leftover budget.** Finishing this with over an hour of the time limit left, run the next most useful step toward its goal, in scope, and say in the report what it was.

<!-- leftover_audit -->
**Leftover budget.** Optional here: with over an hour of the time limit left you may stop, or run a further check on the goal, its outputs in scratch, inside the load budget.

<!-- leftover_full -->
With over 30 minutes of the time limit left at the end, check each done-when item against
its measured result (a band met is not a target met) and take the next in-scope step on
one unmet and not shown unreachable (nor held by an open question), saying which; repeat while any such bar remains.
Only unmet bar needing reads out of scope: `ask` (`design: true`) before finishing partial.

<!-- leftover_light -->
Goal unmet, over 30 minutes left: next useful step.

<!-- who_watch -->
Why conductor launched this watch

<!-- who_emergency -->
The red, as conductor saw it

<!-- who_planner -->
The planner adds, for this item
