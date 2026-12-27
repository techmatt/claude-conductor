# Held items

An item Matt says to hold sits in `proposed/NNN_name.md` (`queue_item` with `held: true`) until
`approve:` moves it into its queue (`signals.md`). It never starts, stages or approves itself.
Code: `waits.py`, `daemon_queue.check_waits`, `daemon_messages.process_amends`.

**Amending one.** `amend` (the tool, `conductor amend`, or an amend file in `queue/<repo>/` as for
any item, never in `proposed/`) takes a held item: `amended` carries `state: held`, and the
amendment waits in the mailbox of the id the item takes when approved, so its prompt has it at launch (and a stage
reads it: `progress.md`, *Amendments*). `read` `item` shows it. A `reorder: proposed` carries it to
the new number.

**Waiting for another project's item.** `waits_for: <project>/<repo>/<NNN_name>` in a held item's
front-matter names one item, by its full name, in another project (its `conductor.toml`
`project`; found beside this control folder, else among the app's remembered projects):

```
---
repo: wordwarriors
waits_for: mathwarriors/mathwarriors/045_escape_menu
---
```

- **Written**: a name matching no held, queued, running or finished item there is refused, naming what
  has that number (the tool writes nothing; a file written over the bridge gets a `refused` receipt). The tool also
  refuses `waits_for` on an item that isn't held; one queued over the bridge starts in its
  turn, with a `warning`.
- **Finished**: when that item ends `done`, `partial` or `red`, this project's daemon logs `held_ready`
  once (looked for every `CHECK_SECONDS`, 30; one already finished counts) and toasts once. A
  daemon that was down says it at its next start. A later finish of the same item (a `retry:`) is not announced again.
- **Until it is approved or cancelled**, `status`, the inbox and the digest (*Held items*, brief inbox
  too) say `<repo>/<name> is ready to approve: <item> finished **<status>** <time>`, whatever the
  read mark. `status` also names those still waiting. The planner checks the held prompt against the
  other report before `approve:`; approving earlier is allowed.
- **Gone**: a named item since cancelled or renumbered is said in the same places; rewrite or drop
  the key. A changed `waits_for` is a new wait, announced in its turn; a rewrite or
  renumbering of the held item is not.
