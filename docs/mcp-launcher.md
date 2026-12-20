# The MCP launcher

The app starts the server once and keeps it, so `conductor mcp` is a thin launcher
(`mcp_launcher.py`) holding no tool code: it relays each line to a worker (`conductor
mcp --worker`, the server itself, `planner_mcp.main`) and, before an `initialize` or
`tools/call`, starts a fresh worker when any `.py` under `src/conductor` changed (path,
mtime, size) since the running one started, or it died, replaying the client's
`initialize`. So a prompt that changes a tool's behaviour is live at the next call. A
new or renamed tool, a changed description or schema: the worker's `initialize` answer
carries the tool list's fingerprint (`serverInfo.version`, `planner_mcp.TOOLS_VERSION`) and
declares `tools.listChanged`, so when a fresh worker's differs from what the client was given,
the launcher sends `notifications/tools/list_changed` and the client may list again. A client
that ignores it, and any change to the launcher itself, still takes a full quit and restart
of the app. A write's refusal for a missing `session` says it is a top-level argument, never
inside `meta` (helium s44 sent it there, from a tool list read before 193).

**Calls sent together**. A chat sends several calls in one turn by default. The
launcher relays each as it arrives and routes each reply by its id (a thread per worker
reads its output); a worker started on a code change takes the new calls while the one
before it finishes its own. In the worker (`PlannerServer.submit`), `status` and `read` run
at once on a pool; every write runs on its project's lane, one thread, so writes to one
project apply in the order they came; conductor's own notes share a lane. A call never ends
unanswered: a worker that exits answers each call it had with an error (a write may have
landed: `status`, a receipt), and a call over `CALL_SECONDS` (75) gets an error and its late
reply is dropped. A JSON-RPC batch (an array) is answered as one array; values run together
on a line are split. The worker reads the protocol from private copies of its pipes, fds 0
and 1 pointed at NUL: on Windows a child (git) started on a call's thread blocks while
another thread reads an inheritable stdin pipe.

**The traffic log**: every message in and out, a line each (time, launcher pid, `in` /
`out`, id, tool and `what`, seconds taken, `ERROR`), never arguments or results, in
`out/mcp-traffic.log` (git-ignored; past 1 MB it moves to `.1`). It shows what the app
actually sent when a call goes unanswered.

**Time limits.**

- **A call budget.** The bridge gives up at 80 s, and an answer after it is lost. The worker
  answers every call within `CALL_BUDGET` (65 s) of its arrival: a receipt wait shrinks to
  what is left, and a write still queued behind its project's other writes with under
  `CALL_MIN_LEFT` (8 s) left is refused with "not written: … Nothing was written; send it
  again", never written late. The launcher's own limit (`CALL_SECONDS`, 75) stays under 80.
  Three writes sent together, each waiting 30 s for a slow daemon, would otherwise pass 80.
- **Writes findable afterwards.** `read(what="receipt")` with no `name` lists the server's
  writes to the project in the last 2 h, newest first (`planner_read.recent_writes`): each
  receipt marked `via: mcp` with its outcome, and each mark no receipt has taken yet
  ("written, no receipt yet").

**Two chats on one project**. One launcher serves every linked chat, so the server can't
say whose a write was. Instead `status` names the planner writes since the newest `session:` checkpoint
(`planner_read.session_writes`: requests, queued and rewritten items, the planner's
amendments, answers and reviews, `planner_write`s, memory notes; not conductor's own queue
writes or an `approve:`'s move), and every write's receipt ends with their count.
A `reorder:` (not the app's) is one write, `reorder <repo>: N renamed`, by its own route;
the renamed items' `enqueue`s (`reordered_from`) are not counted.
`status` lists only the bridge's (the newest 4). A count past a chat's own writes, a bridge line, or a session
number past its digest's means another chat is writing beside it.
