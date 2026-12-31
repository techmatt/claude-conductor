# Questions

An executor reaches Matt with the `ask` tool (`mcp__conductor__ask`):

```
ask(question, options?, default?, block?, design?)     # block and design default to false
ask(resume=<id>)                              # wait on a question a message cut short
```

A call writes `questions/<repo>__<NNN_name>__<n>.md` (`n` counts from 1 per item) and
holds the tool call open until the question resolves. That holds the whole session (054 sat
10 minutes with a run queued behind it), so the preamble says to start background work first:

```
---
item: sandbox/012_ask_block
asked: '2026-10-15T14:31:31-07:00'
block: false
default: notes/default-taken.md
deadline: '2026-10-15T14:41:31-07:00'   # asked + ask_default_minutes; null when blocking
session_id: a6874e17-…
---
What should the notes file be called?

Options:
- notes/default-taken.md
- notes/answered.md
```

- **Answer.** The planner (or `conductor answer <id> <text>`) writes
  `questions/<id>.answer.md`: the answer as plain text (front-matter, if any, is
  dropped; a `by:` field in it — the app writes `by: app` — goes on the `answer` or
  `late` event). It is read once it has been unchanged for 1 second; its receipt is
  `receipts/questions/<id>.answer.md` (`receipts.md`). The tool returns
  `Answer to <id>:` and the text.
- **Default.** With a default and `block: false`, an unanswered question returns the
  default at its `deadline`; the tool result says nobody answered and the default was
  taken. An answer file written after that is logged `late` and does nothing else.
- **A default over the prompt**. A default may not contradict a prompt line unless
  the question's first line says `default overrides prompt: <line>`. A flagged question with a default
  is marked: `overrides_prompt` on its `ask` and later events, bold on its inbox line and
  its `ask` and `default` lines, and in an answer's receipt (a question with a default never toasts). Conductor can't
  judge a contradiction: the mark is the executor's to make, and a skip still binds. So
  a question or default naming an amendment (`amendment`, `amended`, by number or
  in words), with a default it could take and no flag, is refused once with a reminder to
  check; the same call again goes through.
- **Block.** `block: true`, or no default at all: the call waits until answered,
  however long. That time does not count toward `max_hours`.
- **Design**. `design: true`, which needs a default and refuses `block`, is for any default safe to
  carry on with, and always for a
  question touching a stated design principle: Matt's call, not a planner's turn-around.
  So is a lever that reverses a direction the brief or an amendment states, however clear the
  data. In both preambles, so are a ruling that puts over ~30% of a pass's items on one side (asked
  before acting on them all) and a fix that changes rules or play beyond its bug, that fix the
  default. In the full preamble only, so is a reading of a prompt
  line, amendment, message or answer that removes or reverses what it names.
  The call returns at once and the executor carries on with its default, so the item is never
  blocked. Its `ask` raises a toast (`design question from <item> (on its default)`,
  `toasts.md`), so Matt can answer while the item still runs. The question has no deadline: it stays open, marked `design`, in the app and the
  inbox (never counted as `asking`, needing Matt or a watch flag), and outlives its item until
  its report is reviewed (below). When
  an answer file comes the daemon resolves it (`answer`, not `late`) and a running item gets
  the answer as a message (a `tell` with `answers: <id>`), an answer rather than an amendment;
  a finished item's stands in the log and inbox for the planner. Once its item has finished
  (a `finish` at or after the ask), the Questions tab and the inbox mark it "item finished:
  into paged.md with its default; an answer takes effect only through a parked edit or a new
  item" and sort it below live questions (`questions.item_done`), and the item's
  *Unreviewed reports* line, `done` or `partial`, says `commit rests on open design default:
  <id>` (`inbox.md`), which the planner records in `paged.md` and tells Matt only if the
  default left work undone or blocks the next step (a question ends with its item's
  report, `planner.md`); answering it works as before.
  Matt's ruling given in chat still goes to `<id>.answer.md` (planner.md, *Questions*): it
  records the ruling and clears the question.
- **Design grace**. An item that stops with a
  design question of this run still open on its default holds its finish, never its work: its
  `Stop` hook (`grace.stop_hook`, `talk.hook_settings`) waits up to `design_grace_minutes` (10;
  0 off, `[defaults]`), ending 2 min before its kill at the latest. Only while the planner chat is
  active: a planner MCP call or a planner write or request within `planner_active_minutes` (5),
  marked by `.conductor/planner_seen`. Never in the night hours, nor for a watch or emergency
  response. An answer landing in the window (its `tell` with `answers: <id>`) is handed back
  through the hook (`delivered` via `stop`) with a note to apply it in-item and say in the report
  that it landed inside the window; otherwise the finish goes ahead on the default as before.
  Each question holds once. Progress lines mark it (`grace`: `held`, then `landed` or `passed`).
- **Settled by review**. A `reviewed:` of a finished item closes each of its questions still
  open (`questions.settled_by_review`): outcome `reviewed`, its default as the `text`, reason
  "settled by review: its default stands", logged `question_closed`. So it leaves the inbox
  and `session.md` *Questions*, `status` and the app's Questions tab. The `reviewed` event
  carries `questions_closed` (`[]`: none), and its receipt says `questions closed: <ids>` or
  `none open`, then a `question_closed` line each. A question already answered keeps its
  answer, as does one with an answer file on disk not yet settled; one asked after the item's
  last finish, or of an item running again, is untouched. Each tick closes any open question
  of an already-reviewed item the same way (`close_reviewed_questions`). An answer written afterwards is `late`.
- **Revisit**. The lead's first Write or Edit of its report with over an hour of its time
  limit left, while a design question it asked holds a taken default, gets one hook message
  (`talk.revisit_note`, marker `.conductor/touch/<item>.revisit`): take the next in-scope step
  on what that default deferred, then update the report. A default that overrides the prompt draws
  none: that bar is held for Matt. A staged "revisit at
  <time> if ahead" on the ask was weighed and not built: the report-time nudge covers it.
- **Closed.** An item that ends with a question still open (killed, crashed) has it
  closed by the daemon (`question_closed`).
- **A message never answers it**. Only an answer file answers a question. A
  message hook can't reach an executor waiting in `ask`, so the ask server watches the
  item's mailbox: a `tell:` (planner, app, cli, a watch; `pause:` / `resume:` text too)
  arriving while the call waits hands it back early, saying the question is still open
  and to call `ask` with `resume: "<id>"` once the message is dealt with. The hook after
  the call delivers the message as usual. The `tell` event carries `waiting_on: <id>`,
  and its receipt says the question stays open. While the call is out, the server keeps
  `<id>.away`: the item is working, not blocked (stall checks apply as usual), and
  its `away_seconds` (in the result) don't count as blocked time. A default whose
  deadline passed meanwhile is taken at `resume`. Each mailbox file cuts a wait short
  once, so a helper's `ask` (the hook never delivers to one) can't spin.
- **A message that answers it closes it**: the executor calls `progress` with `answered: "<id>"` (the full preamble's
  *Messages* says so). The server resolves it `by_message`, its reason the note; the daemon
  logs `question_closed`, shown as "closed: answered by a message". Only an open question
  of the same item; the executor judges, so a message is still never taken as an answer.
- **The watch answers.** A watch's `answer:` action (`night-shift.md`) writes an answer
  only from one Matt or the planner already gave, naming its source; `watch_answer` logs it.

**A stage has no ask tool**, so its questions go in its plan under a `Questions:` line or a
`## Questions` heading, one bullet each ending `(default: …)` (`questions.plan_questions`). With nothing
to ask the list stays empty; a bullet that only says so (`none`, `1. No questions.`, `None; the prompt is
self-contained.`) is no question anywhere (`questions.is_none`, also for older events), while one that goes on to
a `?`, a default or an assumption counts. They ride the
`staged` event (`questions`, and `questions_parsed`, whose 0 the inbox line shows as *no
questions parsed from its plan*), and the inbox, `session.md` and `review.md` list them
under *Staging questions: open rulings*, each numbered from 1 with its default
(`questions.split_default`; "none named" without one); an amendment answers them. Once amendments since it staged
have answered all of them, its entry is one line, "its N questions answered by amendment #id",
the questions no longer quoted.

**An amendment closes only what it names**. An
amend file's `answers:` front-matter (the `amend` tool's `answers`, `conductor amend --answers`)
lists the question numbers it rules on, `[2, 3]`, `"2, 3"` or `all`, whatever extra quotes come along (`'"all"'`,
`"[2, 3]"`); only those close
(`questions.stage_status`). Without it, none close. The `amended` event carries `answers` (`[]`
none) and, for an item with staging questions, `stage_questions`, `open_numbers` and
`open_questions`; its receipt says what it closed and lists those still open ("its 3 staging
questions remain open (no `answers` named): 1. …; 2. …"). A number past the item's questions,
or `answers` on an item with none staged, is an `amend_refused`, nothing delivered. A partly
answered entry says "K of N answered by amendment #id" and quotes only the open ones; the
launch's `stage_defaults` holds only those. An older `amended` event with no
`answers` counts as answering them all.

**Unanswered at launch**: a staged item launching with no amendment since it staged
gets *Staging questions unanswered: defaults stand* in its resume message, listing each with
its default, and its `start` event carries them (`stage_defaults`). The digests keep them
under the same heading, "launched on its defaults", quoted while it runs (answer: an
amendment, delivered as a message). Once it finishes, the digests give one line, "its N questions settle when its report is
reviewed", and `review.md` quotes them in that item's own section, not under the heading;
`reviewed:` drops them (a ruling against one is a follow-up). An amendment after the launch answers them too, those its `answers` names: once all are,
the entry becomes one line, "its N questions answered by amendment #a, #b".

**On a write's receipt** (`open_rulings.py`): the planner's MCP server ends an accepted `signal`,
`queue_item`, `amend`, `edit_state`, `answer` or `park` with one line while a ruling is open:
`open staging questions: app/602_x (4, staged 2:12pm) · read(what="item", name="602")`, or
`(3, running on defaults)` once launched, until it merges; a running item's open `design` questions as
`open design questions: app/602_x (1, running on defaults) · read(what="question", name=…)`; several joined by `; `.
Each is named once to a planner session, again when the item asks something new or launches on
its defaults, never because some were answered. Text that already lists them (an amendment's
receipt, the review after `review:`) counts as naming them. What was named is kept in
`.conductor/rulings_named.json`, for the last 5 sessions. Receipt files and bridge writes don't carry it.

**Main moved under a stage**. The launch's `start` carries `landed` (commits since the stage); with any, the resume
message's defaults paragraph adds *Main moved since you staged (N commit(s))*: re-check each
question's premise on the current tree, and follow the tree over a default it answers. The
digests mark such an entry "N commit(s) landed between staging and launch: a premise (a file
it calls missing) may be stale, check main", and a still-staged one with merges in its repo
since it staged "N merges since it staged: …". Re-checking premises in code was weighed and
not taken: a question's premise is prose.

The ask server resolves the question by creating `<id>.result.json` exclusively
(`outcome`: `answered` | `default` | `cancelled` | `by_message`, `text`, `at`, `by`); the daemon only
creates one for `closed`. So a question resolves exactly once, and an executor gets its
answer even while the daemon is down. The daemon observes the folder each tick and logs
`ask`, `answer`, `default`, `late` and `question_closed`, each naming the question
in `detail.question`. Open questions lead the inbox under **Questions** whatever the
read mark says, each with the answer file to write. `conductor questions` lists them;
`conductor answer` takes the full id or an unambiguous short form (`012_ask_block__1`,
`012__1`).
