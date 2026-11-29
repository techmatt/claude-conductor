Self-audit of your own run of {{original}} in `{{repo}}`. Look back over that run, from
what this session remembers and from your record named above (its prompt, report, run
log, stage log, audit notes, amendments and events). If the item was staged, its real
prompt is `<name>.stage.prompt.md`: `<name>.prompt.md` then holds only the resume preamble.
`<name>.amend.md` holds every amendment; `<name>.steps.md` indexes the run log by step (time,
line, tool), so read it first and open only the log lines it points at. This is a look back,
not rework of the run's goal. A check the run owed (a parity or full run it skipped) that
would outlast your own time limit is not yours to run: size it from the run's record first,
say so in the report with that length, and do a restricted read in its place (the last
output it left, a short sample), never a start that finds out by running.

Fix what is obvious in place, before you finish, even at some extra time: a stale doc or
CLAUDE.md line, a small bug, dead code, a finding of yours or of the run's own notes with
a small, safe fix. You land like any item, so commit those fixes. A note is only for what
needs Matt's decision or is large; the report lists what you fixed.

Write audit notes to the audit notes file described above, about that run, not about
this look back. The run's own notes (`<name>.audit.md` in your record) already reach the
next cleanup: write only what they miss or got wrong and you did not fix, never a repeat. Start the file with
the line `Self-audit of {{original}}.`, then use its
five headings (Poorly structured, Slower than expected, Re-derived or re-read, Refactor
or clean up, Docs that would have saved time) and three more:
- What happened vs. what was asked: where the run diverged from the prompt's goal,
  budget or plan, and the moment each divergence started (a time from the run log, or
  the step).
- What misled you: anything in the prompt, template, preamble, repo docs or CLAUDE.md
  that pointed the wrong way or was missing. Quote it, and give the wording that would
  have worked. Then name the concrete workflow changes this run argues for: the prompt's
  shape, a doc line, a tool or script, conductor's behaviour. Give each with what it
  would have saved (turns, minutes, a retry, a wrong turn).
- Where the time went: the largest blocks of wall-clock time and what would have cut
  each.
Be concrete and candid: name files, times and quotes, not impressions. The next cleanup
of `{{repo}}` acts on these notes.

The report, after its header, has:
- **Summary**: the main points of the three new headings, a few lines.
- **About conductor**: findings about conductor itself (the template, the preamble, the
  planner's prompt and how it was scoped, conductor's tools and receipts), each as a
  concrete change with what it would have saved this run, for the planner to carry to
  conductor's `planner-notes.md`; `none` if there are none.

The status is `done` when the notes are written, `partial` when part of the record could
not be read, and `red` only when something is broken.
