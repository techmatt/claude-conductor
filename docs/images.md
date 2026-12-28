# Images for executors

Code: `images.py`; launch in `daemon_setup._start_exec`, amendments in
`daemon_messages.process_amends`, the prompt's text in `templates/preambles/blocks.md`
(`images`, `images_amend`).

**Why.** An image Matt pastes into the planner chat never reached an executor: the planner
could only describe it, and two items misread the description (geodes 021's source image,
035/036's "single crystal").

**Saving.** The planner first crops out browser tabs, the address bar and anything else
personal (helium-hustle 528's and 535's pictures showed Matt's tabs and email address), then commits the picture over the file bridge to the control folder's
`images/<name>` (`planner.md`, *Images*): `<item-or-date>_<n>.png`, png, jpg, webp or gif, a
plain file name. The daemon makes `images/` at start with a `.gitignore` of `*`, so the folder
ignores itself (as `receipts/` and `parked/` do): nothing there is tracked or guarded, and no
request is needed.

**The folder prompt stays (198).** A bridge commit needs folder access, which the desktop app
asks Matt for once per chat (it keeps grants per chat, `remoteChatFolderGrants` in its config).
The planner requests the control folder itself
(`C:\Code\<project>-control`, which the app's `remoteFolderConsentMemory` lists) and commits into
its `images\` subfolder, never requesting `images\`: in helium-hustle s47 three such requests
were granted at once (whether Matt saw a prompt is not known).
Conductor can't drop it: its MCP server runs on the box and can't see the chat's sandbox
(`/mnt/user-data/uploads/` is in the cloud), and a tool taking the bytes would make the model
emit a screenshot as base64 text, a 200 KB picture being some 270K characters. A grant that outlives a chat is the app's
to offer, not conductor's.

**Citing.** A queue item's front-matter `images: [021_1.png, 021_2.png]`, or `amend`'s
`images` (front-matter `images:` in the amend file), names them. The MCP server refuses a
name not saved yet, writing nothing; the daemon refuses an amendment naming one
(`amend_refused`).

**Placing.** At launch (and at a staged item's resume) conductor copies each into the item's
checkout under its repo's `images` folder (`[repos.<name>] images`, default
`references/feedback`), the item's own and those of amendments taken then; an amendment to a
running item copies its pictures at once. The prompt gains *Matt's images*: the paths, to
open each with Read before acting on the words, the picture outranking them, and to commit
them with the work (a readonly item: read only); an amendment's text gains a line naming its
pictures. The copies land with the item, so the repo keeps the reference. One missing at
launch is a `warning` and the prompt names it.
