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
- **A default over the prompt** (61). A default may not contradict a prompt line unless
  the question's first line says `default overrides prompt: <line>` (aicomplete 009's
  unanswered 1am ask reversed the prompt's "skip it"). A flagged question with a default
  is marked: `overrides_prompt` on its `ask` and later events, bold on its inbox line and
  its `ask` and `default` lines, and in an answer's receipt (a question with a default never toasts since 115). Conductor can't
  judge a contradiction: the mark is the executor's to make, and a skip still binds. So
  since 68 a question or default naming an amendment (`amendment`, `amended`, by number or
  in words), with a default it could take and no flag, is refused once with a reminder to
  check; the same call again goes through (aicomplete 068's default crossed an amendment
  unflagged and the planner corrected it at 12:14am).
- **Block.** `block: true`, or no default at all: the call waits until answered,
  however long. That time does not count toward `max_hours`.
- **Design** (67). `design: true`, which needs a default and refuses `block`, is for a
  question touching a stated design principle: Matt's call, not a planner's turn-around.
  So is a lever that reverses a direction the brief or an amendment states, however clear the
  data (72; aicomplete 075 froze a cheaper card against its brief and amendment). Since 79,
  in both preambles, so are a ruling that puts over ~30% of a pass's items on one side (asked
  before acting on them all: aicomplete 111 cut 76 card prices on a misread ceiling, 112
  reverted them) and a fix that changes rules or play beyond its bug, that fix the default
  (111's "a draw never reshuffles"). Since 110, full preamble only, so is a reading of a prompt
  line, amendment, message or answer that removes or reverses what it names (aicomplete 201
  read "early troops are fine … report the band" with "fewer troops" as leave to remove every
  stage-I Muster, unflagged).
  The call returns at once and the executor carries on with its default, so the item is never
  blocked. Since 146 its `ask` raises a toast (`design question from <item> (on its default)`,
  `toasts.md`), so Matt can answer while the item still runs (helium-hustle 031 and 037
  each needed a follow-up item). The question has no deadline: it stays open, marked `design`, in the app and the
  inbox (never counted as `asking`, needing Matt or a watch flag), and outlives its item until
  its report is reviewed (below). When
  an answer file comes the daemon resolves it (`answer`, not `late`) and a running item gets
  the answer as a message (a `tell` with `answers: <id>`), an answer rather than an amendment;
  a finished item's stands in the log and inbox for the planner. Once its item has finished
  (a `finish` at or after the ask), the Questions tab and the inbox mark it "item finished:
  into paged.md with its default; an answer takes effect only through a parked edit or a new
  item" and sort it below live questions (83, 156, `questions.item_done`), and the item's
  *Unreviewed reports* line, `done` or `partial`, says `commit rests on open design default:
  <id>` (84, `inbox.md`), which the planner records in `paged.md` and tells Matt only if the
  default left work undone or blocks the next step (156: a question ends with its item's
  report, `planner.md`); answering it works as before. Before 83, aicomplete 128's two read as blocking with 128 done.
  Matt's ruling given in chat still goes to `<id>.answer.md` (planner.md, *Questions*): it
  records the ruling and clears the question (aicomplete 271's lingered ~2 h on "no action needed").
- **Design grace** (182: helium-hustle 349 took its design default, finished at 8:36am, and
  Matt's answer came at 8:44; a parked edit undid the default's work). An item that stops with a
  design question of this run still open on its default holds its finish, never its work: its
  `Stop` hook (`grace.stop_hook`, `talk.hook_settings`) waits up to `design_grace_minutes` (10;
  0 off, `[defaults]`), ending 2 min before its kill at the latest. Only while the planner chat is
  active: a planner MCP call or a planner write or request within `planner_active_minutes` (5),
  marked by `.conductor/planner_seen`. Never in the night hours, nor for a watch or emergency
  response. An answer landing in the window (its `tell` with `answers: <id>`) is handed back
  through the hook (`delivered` via `stop`) with a note to apply it in-item and say in the report
  that it landed inside the window; otherwise the finish goes ahead on the default as before.
  Each question holds once. Progress lines mark it (`grace`: `held`, then `landed` or `passed`).
- **Settled by review** (158: helium-hustle 170's sat in the inbox after 170 was processed
  until answered by hand). A `reviewed:` of a finished item closes each of its questions still
  open (`questions.settled_by_review`): outcome `reviewed`, its default as the `text`, reason
  "settled by review: its default stands", logged `question_closed`. So it leaves the inbox
  and `session.md` *Questions*, `status` and the app's Questions tab. The `reviewed` event
  carries `questions_closed` (`[]`: none), and its receipt says `questions closed: <ids>` or
  `none open`, then a `question_closed` line each. A question already answered keeps its
  answer, as does one with an answer file on disk not yet settled; one asked after the item's
  last finish, or of an item running again, is untouched. Each tick closes any open question
  of an already-reviewed item the same way (`close_reviewed_questions`), which swept those left
  open before 158. An answer written afterwards is `late`.
- **Revisit** (133). The lead's first Write or Edit of its report with over an hour of its time
  limit left, while a design question it asked holds a taken default, gets one hook message
  (`talk.revisit_note`, marker `.conductor/touch/<item>.revisit`): take the next in-scope step
  on what that default deferred, then update the report (aicomplete 271 deferred part of its
  goal two minutes in and finished with an hour of its 2 h unused). A staged "revisit at
  <time> if ahead" on the ask was weighed and not built: the report-time nudge covers it.
- **Closed.** An item that ends with a question still open (killed, crashed) has it
  closed by the daemon (`question_closed`).
- **A message never answers it** (58; before, a tell became the answer, and aicomplete's
  #619 overrode 016's own defaults that way). Only an answer file answers a question. A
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
- **A message that answers it closes it** (103; aicomplete 167's sat open 54 min after
  one did): the executor calls `progress` with `answered: "<id>"` (the full preamble's
  *Messages* says so). The server resolves it `by_message`, its reason the note; the daemon
  logs `question_closed`, shown as "closed: answered by a message". Only an open question
  of the same item; the executor judges, so a message is still never taken as an answer.
- **The watch answers.** A watch's `answer:` action (`night-shift.md`) writes an answer
  only from one Matt or the planner already gave, naming its source; `watch_answer` logs it.

**A stage has no ask tool**, so its questions go in its plan under a `Questions:` line or a
`## Questions` heading, one bullet each ending `(default: …)` (`questions.plan_questions`;
the heading since 75, after aicomplete 090's four were lost under one). They ride the
`staged` event (`questions`, and `questions_parsed`, whose 0 the inbox line shows as *no
questions parsed from its plan*), and the inbox, `session.md` and `review.md` list them
under *Staging questions: open rulings*, each numbered from 1 with its default
(`questions.split_default`; "none named" without one); an amendment answers them (066's "96
games or 96 a cell?" sat unread through a 48-minute lock wait). Once amendments since it staged
have answered all of them, its entry is one line, "its N questions answered by amendment #id",
the questions no longer quoted (118: 237's were relayed to Matt as open after the answer was sent).

**An amendment closes only what it names** (178: helium-hustle 317's four were marked answered
by an amendment that only added a fourth player, and launched on defaults Matt never saw). An
amend file's `answers:` front-matter (the `amend` tool's `answers`, `conductor amend --answers`)
lists the question numbers it rules on, `[2, 3]`, `"2, 3"` or `all`; only those close
(`questions.stage_status`). Without it, none close. The `amended` event carries `answers` (`[]`
none) and, for an item with staging questions, `stage_questions`, `open_numbers` and
`open_questions`; its receipt says what it closed and lists those still open ("its 3 staging
questions remain open (no `answers` named): 1. …; 2. …"). A number past the item's questions,
or `answers` on an item with none staged, is an `amend_refused`, nothing delivered. A partly
answered entry says "K of N answered by amendment #id" and quotes only the open ones; the
launch's `stage_defaults` holds only those. An `amended` event logged before 178 has no
`answers` and counts as answering them all, as it was taken then.

**Unanswered at launch** (120: helium 011 and aicomplete 234 shipped on defaults unseen,
one costing 20 min a ladder run): a staged item launching with no amendment since it staged
gets *Staging questions unanswered: defaults stand* in its resume message, listing each with
its default, and its `start` event carries them (`stage_defaults`). The digests keep them
under the same heading, "launched on its defaults", quoted while it runs (answer: an
amendment, delivered as a message). Once it finishes (145: aicomplete 305's six re-quoted
beside its report), the digests give one line, "its N questions settle when its report is
reviewed", and `review.md` quotes them in that item's own section, not under the heading;
`reviewed:` drops them (a ruling against one is a follow-up). An amendment after the launch answers them too, those its `answers` names (142:
aicomplete 292's six were listed as open after two amendments ruled on them): once all are,
the entry becomes one line, "its N questions answered by amendment #a, #b".

**Main moved under a stage** (142: 292 staged before 291 merged, asked whether
`docs/rulings.md` existed, and launched on the default "it does not" with the file on main).
The launch's `start` carries `landed` (commits since the stage); with any, the resume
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
