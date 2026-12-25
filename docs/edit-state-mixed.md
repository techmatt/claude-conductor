# `edit_state`: several kinds of change in one call

One `edit_state` call may carry `sections`, `bullets`, `edits` and `append` together for one
`file`: one request, one commit, one receipt (`planner_edit.mixed_edits`). Each kind alone is in
`mcp.md`. `content` and `delete: true` each go alone, since they replace or remove the whole file.

- **Order**: `sections`, `bullets`, `edits`, `append` (`MIX_ORDER`), whatever order the call
  lists them in. Each operation sees the result of those before it, so a phrase held twice until
  a section goes is unique after it, and `append` can follow a section the call rewrote.
- **All or nothing**: every operation is tried, and one refusal names each that failed (`bullet
  op 1: …`, `edit 2: …`) with the lines near it; nothing is written. Line numbers are those
  after the parts that did apply, and the refusal says so. An operation that failed counts as
  not done for those after it.
- **The same text twice** is refused, naming both operations, never settled by the order: an
  operation of one kind may not name text (not blank lines) that another kind changed, removed or
  wrote. That is a bullet, the lines an `old` falls in, or the heading given as `section`. It is
  checked against the file as it was too, so a phrase whose bullet went with its section never
  lands on another bullet. A replaced section's heading is not changed text, and `append` only adds, so
  neither clashes. Operations of one kind build on each other, as in a call with one kind.
- **The request** is the ordinary one (`requests.md`, *Edits*): all the edit blocks for `file` in
  order, a move's destination whole. When the blocks would not apply the same way, `file` goes whole.

The file bridge's request form has only old/new blocks, any number for a file, and whole files.
`sections`, `bullets` and `append` are worked out in the MCP server, so the bridge doesn't take them.
