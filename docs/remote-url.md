# One URL for good: remote workers across restarts

Open the worker page once, bookmark it, leave the tab open. The URL is
`http://<this PC's name>:<port>/w/<token>/`, and an open tab rides out everything below
with no action from Matt.

- **The name, not the IP.** Other machines resolve it through the router's DNS (it
  registers DHCP names: here `MattAurora2020` → `192.168.1.88` from `192.168.1.1`) or
  LLMNR/NetBIOS, so a new IP keeps the URL. Where a machine can't open it, set `host` to the
  IP in `[remote]` and reserve that IP in the router. `url_ip` in `broker.json` and
  `status.json` is the same URL by IP. A name that resolves to no LAN address here falls back
  to the IP.
- **The token is hidden.** It lives in `.conductor/remote/token` alone, untracked and generated
  once. Planners and executors don't read that file, and nothing else holds the token: URLs in
  `broker.json`, `status.json` and `broker.log` say `<token>` (`Remote.link` fills it in for
  a call or the app's **Copy worker link**, where Matt gets the link), the broker strips it
  from what a page posts, and the planner's MCP server masks one in any text it returns
  (`remote.hide_token`). To change it, delete the file: the daemon starts a broker on a new one within 10 s.
- **A `token` in `conductor.toml` is never used.** That file is tracked and read by planners and
  executors, so at the daemon's start or within 10 s (`remote.retire_token`) a new token
  replaces it if it was the one in effect, **which changes the worker link once**, and a
  request takes the line out (commit "remote: the worker token out of the tracked config…").
  The old one stays in git history and old events, where it opens nothing.
- **A broker restart** (killed, crashed, or a handover): the page and each core back off
  (2 s, 4, 8, 16, then every 30 s, jittered) and show `reconnecting`; a core's result is
  retried ~45 s so it lands on the new broker. The board (jobs, shards done and leased,
  workers and their gates) is saved to `board.json` every 2 s and taken up at start, so a
  gated worker goes straight on (one that failed its gate is gated again) and `farm-seeds` carries on after its wait (`remote-placement.md`, *Dropped shards and a broker that goes away*).
- **A daemon restart** leaves the broker alone (same settings).
- **A new commit**: the next job's key asks for the new bundle and a new gate; the tab
  loads it and re-gates (sandbox: `c46fe7d` re-gated, 44 of 60 shards on the tab).
- **A new page version** (the page's files as served, hashed: `page.version` in the hello
  reply): each core finishes its shard and takes no other, then the tab reloads. The core
  slider, pause and *Keep screen awake* are in the page's `localStorage`, its worker id in
  `sessionStorage`, so it comes back as the same worker on the same settings.
- **Conductor's own code changes**: the broker hands over as the daemon restarts itself
  (`CodeWatch`, every 10 s: a committed change to `src/` or `pyproject.toml`, a clean
  checkout, and the new code importing). It starts the next broker with `--after <pid>`,
  stops taking calls (503: callers retry) and waits for those inside, saves the board, names
  the new pid in `broker.json` and exits; the new one waits for it, then takes the port and
  board. Sandbox: a 3000-seed job ran through a handover in 42.9 s (tab 92 shards,
  main box 28, one re-run), byte-identical to a local run. A handover is not amber in the app
  (`status.json` `handover: true`).
