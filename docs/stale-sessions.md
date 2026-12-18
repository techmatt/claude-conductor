# Stale planner sessions

A planner session that has closed out, or that a later session of the same project has
superseded, does not act: its writes are refused. Reads stay open (`src/conductor/stale.py`).

## How a write is tied to its session

One `conductor mcp` launcher serves every linked chat, so the server cannot tell chats apart.
The tie is a number the chat carries: every write tool but `start_session` and `note`
takes a required `session` argument, the N of the `# <Project> session N` heading its
`start_session` returned (the tool schema says so; planner.md needs no line).

- **Checked**: `queue_item`, `amend`, `signal`, `edit_state`, `answer`, `park` and
  `memory_note` (bar `op: read`): queue items, amendments, signals (reviewed marks,
  cancels, pauses, …), state edits, parks, answers.
- **Missing or not a number**: refused, `not written: \`session\` is missing …`, an
  ordinary refusal whose retry is the same call with the number. A project that has never
  had a `session:` checkpoint checks nothing.
- **Superseded**: a later `session:` checkpoint exists. **Closed**: a `closeout:` request
  was logged after the session's checkpoint and before the next one. A number no session
  has had is refused as not started.
- **Not covered**: the file bridge's writes carry no session and are never checked, nor
  is anything the app or Matt writes. A chat that sends another session's number passes;
  the number is a declaration, not a credential. `start_session("conductor")` and `note`
  have no project session to supersede.

## The refusal

It does the teaching, since planner.md has no room. For session 1 after session 2 started:

```
REFUSED, not written: session 1 was superseded: Geodes session 2 started 10:15am and is the
current session. A closed or superseded session does not act. This is not a refusal to retry
with another form: do not send this write again, in any form. Tell Matt in one line that this
chat is session 1, no longer the current one, so its writes were refused, and stop. Only if
Matt's latest message in this chat explicitly authorizes an exception, send `signal` with the
line `exception: <Matt's words>`: it opens 30 minutes of writes for session 1, logged and
shown in the current session's digest. Never send it on your own judgment or as a retry.
```

A closed session's reads `session N closed out at <time> (#id); no later session has
started, so the next chat's start_session opens the current one`.

## The exception

`exception: <Matt's words>`, sent by the older session through `signal`, is always
accepted. The server writes the sender's number into the line (`exception: session 1:
<words>`); the daemon logs an `exception` event (session, words, minutes) and appends a
bold line to `session.md`: `exception: session 1 writes until 10:45am on Matt's word:
"…"` with the event id, so the current chat sees it on its next digest read; the inbox shows
the same line. For `EXCEPTION_MINUTES` (30) from that event, session 1's writes are
accepted; after that they are refused again, and a new exception is needed. An
`exception:` with no words is refused. Sent over the bridge it logs with no session and
opens nothing.
