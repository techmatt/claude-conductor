# A hung wait

A lead's `wait` or `wait_for` that never returns. On Windows a child process holding a pipe that
another thread is blocked reading stalls at startup until a line arrives, and Claude Code sends
none while it waits for the reply, so a `git` started from a call's thread would hang if it
inherited the server's stdin pipe. `serve_stdio` (both MCP servers) reads a private copy of stdin with fd 0 on the null device, and `git.py` passes
`stdin=DEVNULL`. Three guards stand on top. **Supervisor** (`Server._supervised`): a `wait` or
`wait_for` body runs on its own thread; if it hasn't handed back by its `minutes` plus 60 s
(`HARD_GRACE`), or 10 s (`STUCK_SECONDS`) after a message lands, the supervisor replies for it:
*conductor ended it*, or the message line. **Escalation** (`daemon_hung.py`, every minute): a
lead's `wait`/`wait_for` still open after 30 min (`runlog.open_wait`, from Claude Code's
heartbeats in the run log) is hung, since no healthy wait passes ~21. Of several in one message the
first still open counts, since Claude Code runs them one after another: timing the last from when it was
written cut a healthy wait on a farm (helium-hustle 545). The daemon first sends the item a message,
which ends a wait within seconds and leaves the tools alone (`nudge`). Still open 2 min later, it stops the item's
conductor MCP server, which ends the call at once with `Error: Connection closed` (probed), and
posts it a message saying its conductor tools are gone, to check with short commands and
finish. If the same call is still open 5 min later, it kills the executor, which finishes red
(`killed: hung in `wait_for` for N min; …`). Each step is a `hung_wait` event (`action`
`nudge`, `interrupt` or `kill`).
