"""Stand-in for `claude -p` in tests. Reads the prompt on stdin and obeys `FAKE` lines:

    FAKE sleep <seconds>
    FAKE wait-for <path> <seconds>           # touch <path>.waiting, then wait until <path> exists
                                             # (at most <seconds>); not a tool call
    FAKE report <done|partial|red|none>      (default done)
    FAKE partial <text>                      the report's `partial:` line
    FAKE write <path> <text>                 write a file (absolute, or relative to cwd); its hooks
                                             see a `Write` call with `file_path` and `content`
    FAKE pre <tool> <json input>             run the PreToolUse hooks matching <tool> as Claude Code
                                             would; `ASK RESULT: PRE <tool>: deny <why> | allow | none`
    FAKE helper-pre <tool> <json input>      the same for a subagent's call (`agent_id` set)
    FAKE audit <text>                        append a line to the audit notes file the preamble names
    FAKE commit <file> <text>                write <file> in cwd and commit it
    FAKE append|prepend <file> <text>        add a line at the end or start of <file> and commit it
    FAKE check <path>                        the report is red unless <path> exists
    FAKE slow <text>                         add `slow: <text>` to the report header, after carry:
    FAKE pick <path>                         add `pick: <path>` to the report header, after carry:
                                             (and slow:)
    FAKE header <text>                       the report's whole header, as given (`\n` starts a new line)
    FAKE env <NAME>                          write `NAME=<its value>` into the report
    FAKE model                               write `MODEL=<its --model, or none>` into the report
    FAKE note <text>                         write <text> into the report (`\n` starts a new line)
    FAKE error                               emit an is_error result
    FAKE api-error <n>                       the session's first <n> runs exit 1 on a Cloudflare 403,
                                             as aicomplete 211 did (counted from its transcript)
    FAKE usage-limit <model> <reset>         every run on <model> (`fable`) exits 1 on its usage limit,
                                             `resets <reset>`, as aicomplete 297 did
    FAKE cost <usd>                          add to the session's `total_cost_usd`, which counts every
                                             prompt in its transcript, a fork's original's included
    FAKE usage <json>                        merge into the result (`usage`, `modelUsage`: a run's
                                             tokens as Claude Code reports them; the last one counts)
    FAKE ask <json arguments>                call the ask tool through --mcp-config;
                                             the result text goes into the report
    FAKE progress <json arguments>           call the progress tool; its text goes into the report
    FAKE wait <json arguments>               call the wait tool (a paused item); its text goes into the report
    FAKE wait-for-tool <json arguments>      call the wait_for tool; its text goes into the report
    FAKE writer <file> <seconds>             a child appending to <file> several times a second
    FAKE until-message <seconds>             "work" (a tool call every 0.2s) until a message
                                             arrives or the time is up; then answer it with progress
    FAKE reply-with <seconds> <json>         the same, answering with these progress arguments
                                             (an outline request's reply)
    FAKE leave <seconds>                     start a process in cwd that outlives the executor
                                             (`LEFT=<pid>` in the report)
    FAKE hog <MB> <seconds>                  a child process holding <MB> of touched memory
                                             (`HOG=<pid>` in the report)
    FAKE detach-hog <MB> <seconds>           the same, detached: an orphan in cwd
    FAKE subagent <tool>                     a helper subagent's tool call: its hooks get the
                                             `agent_id` / `agent_type` Claude Code adds
    FAKE subagent progress <json arguments>  a helper's progress call: the tool, then its hooks

After every FAKE line but `sleep` (each counts as a tool call), the PostToolUse hooks named in
--settings run as Claude Code runs them: input JSON on stdin, `additionalContext` from
their stdout JSON. Each context received is written to the report as `CONTEXT: ...`.

A merge executor's prompt resolves the conflicted files it lists by keeping both sides'
lines; `FAKE merge-fail` in the item leaves the markers, `FAKE merge-stray` also adds a file.

A staging prompt obeys only `FAKE stage-sleep <seconds>`, `FAKE stage-question <text>`
(a line of its plan's `Questions:`) and `FAKE stage-write <path> <text>`, remembers the prompt under its session id, and ends with a plan. `--resume`
recalls that prompt, runs its FAKE lines, and says so in the report.

Every session appends its prompt to a transcript under `$CLAUDE_CONFIG_DIR/projects/fake/`.
`--resume <orig> --fork-session --session-id <new>` starts <new> from <orig>'s transcript
(leaving <orig>'s alone) and writes `FORKED FROM <orig>` and a `FORK MEMORY: <line>` for
each `REMEMBER ...` line the original was sent; it never reruns the original's FAKE lines.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from conductor import git
from conductor.util import retry_io

args = sys.argv[1:]
# `--resume <orig> --fork-session --session-id <new>` (a resume item) is a new session that
# remembers the original's; plain `--resume` continues a staged session.
fork = args[args.index("--resume") + 1] if "--fork-session" in args else None
resume = "--resume" in args and not fork
session = args[args.index("--resume" if resume else "--session-id") + 1] if (
    resume or "--session-id" in args) else "none"
prompt = sys.stdin.read()
lines = prompt.splitlines()
# Under the test's own folder (`CLAUDE_CONFIG_DIR`, in `<repo>-pytest-tmp`), not %TEMP%: 103, Defender.
SCRATCH = Path(os.environ.get("CLAUDE_CONFIG_DIR") or tempfile.gettempdir())
store = SCRATCH / "conductor-fake-sessions" / f"{session}.txt"


def transcript(sid: str) -> Path | None:
    """Where Claude Code would keep the session (`CLAUDE_CONFIG_DIR`, set per test)."""
    root = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(root) / "projects" / "fake" / f"{sid}.jsonl" if root else None


if (mine := transcript(session)) is not None:
    # Every session leaves a transcript of the prompts it was sent; a fork starts from
    # its original's (when that is missing, the real CLI silently starts afresh).
    old = transcript(fork).read_text(encoding="utf-8") if fork and transcript(fork).is_file() else ""
    old = "" if mine.is_file() else old
    mine.parent.mkdir(parents=True, exist_ok=True)
    with open(mine, "a", encoding="utf-8") as fh:
        fh.write(old + json.dumps({"prompt": prompt}) + "\n")


def emit(obj):
    print(json.dumps(obj), flush=True)


# Every prompt this session was sent, a fork's original's first: what `--resume` remembers.
told = [json.loads(ln)["prompt"] for ln in mine.read_text(encoding="utf-8").splitlines()]     if mine is not None and mine.is_file() else [prompt]
told_lines = [ln for p in told for ln in p.splitlines()]
COST = sum(float(ln.split()[2]) for ln in told_lines if ln.startswith("FAKE cost "))
USAGE = [json.loads(ln.split(" ", 2)[2]) for ln in told_lines if ln.startswith("FAKE usage ")]


def result(text="ok", is_error=False):
    emit({"type": "result", "subtype": "error_during_execution" if is_error else "success",
          "is_error": is_error, "session_id": session, "result": text, "num_turns": 1, "total_cost_usd": COST,
          **(USAGE[-1] if USAGE else {})})


API_FAILS = max([int(ln.split()[2]) for ln in told_lines if ln.startswith("FAKE api-error ")] or [0])
if API_FAILS and sum(1 for p in told if p.startswith("Conductor: the Claude API dropped")) < API_FAILS:
    # What Claude Code printed when Cloudflare refused its call (aicomplete 211, 1:48am).
    line = "Failed to authenticate. API Error: 403 Attention Required! | Cloudflare"
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": line}]}, "session_id": session})
    result(line, is_error=True)
    print(line, file=sys.stderr)
    sys.exit(1)


LIMITED = [ln.split(" ", 3) for ln in told_lines if ln.startswith("FAKE usage-limit ")]
if LIMITED and "--model" in args and args[args.index("--model") + 1].startswith(f"claude-{LIMITED[-1][2]}-"):
    # What Claude Code printed at Fable's usage limit (aicomplete 297): every run on that model fails.
    line = (f"You've hit your {LIMITED[-1][2].title()} limit · resets {LIMITED[-1][3]}. Switch to another "
            "model, or manage usage credits at https://claude.ai/settings/usage, to continue.")
    emit({"type": "result", "subtype": "success", "is_error": True, "session_id": session, "result": line,
          "api_error_status": 429, "api_error_type": "rate_limit_error", "total_cost_usd": COST})
    sys.exit(1)


emit({"type": "system", "subtype": "init", "session_id": session})

if "conductor merge executor" in prompt:
    # Resolve every listed file by keeping both sides, unless the item says `FAKE merge-fail`
    # (markers left) or `FAKE merge-stray` (also edits a file not in conflict).
    if "FAKE merge-fail" not in prompt:
        files, at = [], lines.index(next(ln for ln in lines if "hold conflict markers" in ln)) + 1
        while lines[at].startswith("- "):
            files.append(lines[at][2:])
            at += 1
        for f in files:
            kept = [ln for ln in Path(f).read_text(encoding="utf-8").splitlines()
                    if not ln.startswith(("<<<<<<<", "=======", ">>>>>>>", "|||||||"))]
            Path(f).write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")
        if "FAKE merge-stray" in prompt:
            Path("stray.txt").write_text("stray\n", encoding="utf-8")
    result("Resolved by keeping both sides.")
    sys.exit(0)

if "in its staging phase" in prompt:
    for ln in lines:
        parts = ln.split(" ", 3)
        if ln.startswith("FAKE stage-sleep "):
            time.sleep(float(parts[2]))
        elif ln.startswith("FAKE stage-write "):
            Path(parts[2]).write_text(parts[3] + "\n", encoding="utf-8")
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(prompt, encoding="utf-8")
    asks = [ln.split(" ", 2)[2] for ln in lines if ln.startswith("FAKE stage-question ")]
    result(f"Plan: run the {sum(ln.startswith('FAKE ') for ln in lines)} FAKE lines."
           + ("\n\nQuestions:\n" + "".join(f"- {q}\n" for q in asks) if asks else ""))
    sys.exit(0)

report = Path(lines[lines.index(next(ln for ln in lines if "write your report to exactly this path" in ln.lower())) + 1].strip())
memory = ""
if resume:
    staged = store.read_text(encoding="utf-8") if store.is_file() else ""
    memory = "STAGED MEMORY: " + ("recalled the staged prompt" if staged else "none") + "\n"
    lines = lines + staged.splitlines()
if fork:
    # What the forked session remembers: the original's `REMEMBER` lines, never its FAKE lines.
    told = [json.loads(ln)["prompt"] for ln in transcript(session).read_text(encoding="utf-8").splitlines()[:-1]] \
        if transcript(session) else []
    kept = [ln for p in told for ln in p.splitlines() if ln.startswith("REMEMBER ")]
    memory += "FORKED FROM " + fork + "\n" + "".join(f"FORK MEMORY: {ln}\n" for ln in kept)

settings = json.loads(Path(args[args.index("--settings") + 1]).read_text(encoding="utf-8")) \
    if "--settings" in args else {}
contexts = []


def post_tool_use(tool: str, agent: bool = False, tool_input: dict | None = None) -> str | None:
    got = []
    event = {"hook_event_name": "PostToolUse", "tool_name": tool, "session_id": session}
    if agent:                           # what Claude Code 2.1.305 adds for a subagent's call
        event |= {"agent_id": "a0fake0subagent", "agent_type": "general-purpose"}
    if tool_input:
        event["tool_input"] = tool_input
    for group in settings.get("hooks", {}).get("PostToolUse", []):
        for h in group.get("hooks", []):
            # The hook is a whole Python process: run it only when a message waits for it
            # or the call wrote a file (it may note a control-folder touch); what it would
            # find otherwise is nothing. Tests that send messages still run the real hook.
            a = h.get("args", [])
            if "--control" in a and "--item" in a and not tool_input:
                from conductor import talk
                if not talk.pending(Path(a[a.index("--control") + 1]), a[a.index("--item") + 1]):
                    continue
            out = subprocess.run([h["command"], *h.get("args", [])], capture_output=True, text=True,
                                 input=json.dumps(event),
                                 encoding="utf-8", timeout=h.get("timeout", 60)).stdout
            if out.strip():
                got.append(json.loads(out)["hookSpecificOutput"]["additionalContext"])
    contexts.extend(got)
    return "\n".join(got) or None


def commit(rel: str, message: str) -> None:
    """Through conductor's own wrapper: it tries again when a loaded box holds the index."""
    git.run(Path.cwd(), "add", rel)
    git.run(Path.cwd(), "commit", "-q", "-m", message)


def progress(arguments: dict) -> str:
    from mcp_client import call_tool
    text, _ = call_tool(Path(args[args.index("--mcp-config") + 1]), "progress", arguments)
    answers.append(text)
    return text


status, is_error, pick, slow, friction, warnings, partial = "done", False, None, None, None, None, None
header = None
answers = []
hogs = []
for ln in lines:
    if not ln.startswith("FAKE ") or ln.startswith("FAKE stage-"):
        continue
    parts = ln.split(" ", 3)
    match parts[1]:
        case "ask":
            from mcp_client import call_ask
            text, _ = call_ask(Path(args[args.index("--mcp-config") + 1]), json.loads(ln.split(" ", 2)[2]))
            answers.append(text)
            # A message cut the wait short: take it through the hook, then wait on, as told.
            while (cut := re.search(r'`resume: "([^"]+)"`', text)):
                post_tool_use("mcp__conductor__ask")
                text, _ = call_ask(Path(args[args.index("--mcp-config") + 1]), {"resume": cut.group(1)})
                answers.append(text)
        case "sleep":
            time.sleep(float(parts[2]))
        case "wait-for":
            # `<path>.waiting` says every earlier tool call (and its hooks) is over.
            Path(parts[2] + ".waiting").touch()
            end = time.time() + float(parts[3])
            while not Path(parts[2]).exists() and time.time() < end:
                time.sleep(0.05)
        case "progress":
            progress(json.loads(ln.split(" ", 2)[2]))
        case "wait":
            from mcp_client import call_tool
            text, _ = call_tool(Path(args[args.index("--mcp-config") + 1]), "wait", json.loads(ln.split(" ", 2)[2]))
            answers.append(text)
        case "wait-for-tool":
            from mcp_client import call_tool
            text, _ = call_tool(Path(args[args.index("--mcp-config") + 1]), "wait_for", json.loads(ln.split(" ", 2)[2]))
            answers.append(text)
        case "writer":
            hogs.append(subprocess.Popen([sys.executable, "-c",
                                          f"import time\nend = time.time() + {float(parts[3])}\n"
                                          f"with open({parts[2]!r}, 'a', buffering=1) as fh:\n"
                                          "    while time.time() < end:\n        fh.write('x' * 500 + '\\n')\n"
                                          "        time.sleep(0.1)\n"]))
        case "until-message" | "reply-with":
            end = time.time() + float(parts[2])
            # A message may already have come with the previous line's hook.
            while contexts or time.time() < end:
                if contexts or post_tool_use("Bash"):
                    progress(json.loads(parts[3]) if parts[1] == "reply-with"
                             else {"note": f"got it: {contexts[-1].splitlines()[1]}"})
                    break
                time.sleep(0.2)
        case "report":
            status = parts[2]
        case "pre" | "helper-pre":                          # `FAKE pre <tool> <json input>`
            event = {"hook_event_name": "PreToolUse", "tool_name": parts[2], "session_id": session,
                     "cwd": os.getcwd(), "tool_input": json.loads(parts[3])}
            if parts[1] == "helper-pre":
                event |= {"agent_id": "a0fake0subagent", "agent_type": "general-purpose"}
            verdict = "none"
            for group in settings.get("hooks", {}).get("PreToolUse", []):
                if not re.fullmatch(group.get("matcher") or ".*", parts[2]):
                    continue
                for h in group.get("hooks", []):
                    out = subprocess.run([h["command"], *h.get("args", [])], capture_output=True, text=True,
                                         input=json.dumps(event), encoding="utf-8",
                                         timeout=h.get("timeout", 60)).stdout
                    if out.strip():
                        hs = json.loads(out)["hookSpecificOutput"]
                        verdict = f"{hs['permissionDecision']} {hs.get('permissionDecisionReason', '')}".strip()
            answers.append(f"PRE {parts[2]}: {verdict}")
        case "write":                                       # as Write: it makes the folders
            Path(parts[2]).parent.mkdir(parents=True, exist_ok=True)
            Path(parts[2]).write_text(parts[3] + "\n", encoding="utf-8")
        case "audit":
            notes = Path(lines[lines.index(next(ln for ln in lines if "running notes file at exactly" in ln)) + 1].strip())
            with open(notes, "a", encoding="utf-8", newline="\n") as fh:
                fh.write(ln.split(" ", 2)[2] + "\n")
        case "commit":
            Path(parts[2]).parent.mkdir(parents=True, exist_ok=True)
            Path(parts[2]).write_text(parts[3] + "\n", encoding="utf-8")
            commit(parts[2], f"fake: {parts[2]}")
        case "append" | "prepend":
            old = Path(parts[2]).read_text(encoding="utf-8") if Path(parts[2]).is_file() else ""
            new = old + parts[3] + "\n" if parts[1] == "append" else parts[3] + "\n" + old
            Path(parts[2]).write_text(new, encoding="utf-8", newline="\n")
            commit(parts[2], f"fake: {parts[1]} {parts[2]}")
        case "check":
            if not Path(parts[2]).exists():
                status = "red"
                memory += f"MISSING: {parts[2]}\n"
        case "error":
            is_error = True
        case "leave":
            # A leftover: a process in cwd that outlives the executor, as a dev server does.
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            left = subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({float(parts[2])})"],
                                    creationflags=flags, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            memory += f"LEFT={left.pid}\n"
        case "hog":
            # A child holding <MB> of touched memory for <seconds>, in the executor's tree.
            mb, secs = int(parts[2]), float(parts[3])
            hogs.append(subprocess.Popen([sys.executable, "-c",
                                          f"import time; b = bytearray({mb} << 20); b[::4096] = b'x' * len(b[::4096]); "
                                          f"open({str(Path.cwd() / '.hog')!r}, 'w').close(); time.sleep({secs})"]))
            while not (Path.cwd() / ".hog").exists():
                time.sleep(0.05)
            retry_io((Path.cwd() / ".hog").unlink)     # the child may still have it open
            memory += f"HOG={hogs[-1].pid}\n"
        case "detach-hog":
            # The same, with no live parent: an orphan in cwd, as `( cmd & )` in a shell
            # makes one. Through conductor's own launcher: a venv's python.exe holds its
            # child in a kill-on-close job, so a hand-rolled launcher takes the hog with it.
            from conductor import procs
            mb, secs = int(parts[2]), float(parts[3])
            hog = (f"import time; b = bytearray({mb} << 20); b[::4096] = b'x' * len(b[::4096]); "
                   f"open({str(Path.cwd() / '.hog')!r}, 'w').close(); time.sleep({secs})")
            left = procs.spawn_detached([sys.executable, "-c", hog], Path.cwd(),
                                        SCRATCH / "conductor-fake-hog.log")
            while not (Path.cwd() / ".hog").exists():
                time.sleep(0.05)
            retry_io((Path.cwd() / ".hog").unlink)     # the child may still have it open
            memory += f"HOG={left.pid}\n"
        case "pick":
            pick = parts[2]
        case "slow":
            slow = ln.split(" ", 2)[2]
        case "header":
            header = ln.split(" ", 2)[2].replace("\\n", "\n")
        case "friction":
            friction = ln.split(" ", 2)[2]
        case "partial":
            partial = ln.split(" ", 2)[2]
        case "warnings":
            warnings = ln.split(" ", 2)[2]
        case "subagent":
            if parts[2] == "progress":          # a helper's progress call: the tool, then its hook
                progress(json.loads(parts[3]))
            post_tool_use("mcp__conductor__progress" if parts[2] == "progress" else parts[2], agent=True)
        case "env":
            memory += f"{parts[2]}={os.environ.get(parts[2])}\n"
        case "model":
            memory += f"MODEL={args[args.index('--model') + 1] if '--model' in args else 'none'}\n"
        case "note":
            memory += ln.split(" ", 2)[2].replace("\\n", "\n") + "\n"
    if parts[1] == "write":                                 # Claude Code's Write tool, with its input
        post_tool_use("Write", tool_input={"file_path": str(Path(parts[2]).resolve()), "content": parts[3]})
    elif parts[1] not in ("sleep", "wait-for", "subagent"):   # waiting is thinking, not a tool call
        post_tool_use(parts[1])
if status != "none":
    report.write_text((header + "\n" if header else f"status: {status}\nblocks: none\ncarry: none\n"
                       + (f"slow: {slow}\n" if slow else "") + (f"friction: {friction}\n" if friction else "")
                       + (f"warnings: {warnings}\n" if warnings else "")
                       + (f"partial: {partial}\n" if partial else "")
                       + (f"pick: {pick}\n" if pick else "")) + "\nFake report.\n" + memory
                      + "".join(f"\nASK RESULT: {a}\n" for a in answers)
                      + "".join(f"\nCONTEXT: {c}\n" for c in contexts), encoding="utf-8")
result(is_error=is_error)
