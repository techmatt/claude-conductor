# A hung wait

A lead's `wait` or `wait_for` that never returns (155: fractals 124 and 125 each sat two hours in `wait_for` after their work
finished, killed at max_hours with nothing committed). The cause: a `git` started from a call's
thread (153's *Landed beside you* line) inherited the server's stdin pipe, and on Windows a
child holding a pipe that another thread is blocked reading stalls at startup until a line
arrives; Claude Code sends none while it waits for the reply. `serve_stdio` (both MCP servers)
now reads a private copy of stdin with fd 0 on the null device, and `git.py` passes
`stdin=DEVNULL`. Three guards stand on top. **Supervisor** (`Server._supervised`): a `wait` or
`wait_for` body runs on its own thread; if it hasn't handed back by its `minutes` plus 60 s
(`HARD_GRACE`), or 10 s (`STUCK_SECONDS`) after a message lands, the supervisor replies for it:
*conductor ended it*, or the message line. **Escalation** (`daemon_hung.py`, every minute): a
lead's `wait`/`wait_for` still open after 30 min (`runlog.open_wait`, from Claude Code's
heartbeats in the run log) is hung, since no healthy wait passes ~21. The daemon stops the item's
conductor MCP server, which ends the call at once with `Error: Connection closed` (probed), and
posts it a message saying its conductor tools are gone, to check with short commands and
finish. If the same call is still open 5 min later, it kills the executor, which finishes red
(`killed: hung in `wait_for` for N min; …`). Each step is a `hung_wait` event (`action`
`interrupt` or `kill`).
