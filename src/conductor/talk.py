"""Progress lines and messages into a running executor: the files behind `progress`,
`tell`, `amended` and `delivered`, and the Claude Code hook that delivers messages.

    .conductor/progress/<repo>__<NNN_name>.jsonl     one line per `progress` tool call
    .conductor/mail/<repo>__<NNN_name>/<id>.json     a message waiting (id: its `tell` or
                                                     `amended` event; an amendment may wait
                                                     for a queued item's launch to take it)
    .conductor/mail/<repo>__<NNN_name>/<id>.delivered.json    delivered (adds `via`, `delivered`,
                                                     and `after_seq`, the progress lines by then)
    .conductor/mail/<repo>__<NNN_name>/<id>.undelivered.json  the executor exited first

The ask server appends progress lines; the daemon writes messages and logs `progress`
and `delivered` events from what it finds. Delivery is a rename (`<id>.json` →
`<id>.delivered.json`), so a message reaches the executor once, whichever path takes it.

    python -m conductor.talk hook --control <folder> --item <repo/NNN_name>

is the executor's PostToolUse hook: after every tool call of the lead session (never a
subagent's) it hands any waiting messages to the session as additional context (stdout
JSON), and prints nothing otherwise. A writing call (any agent's) naming paths in the
control folder has them noted in `.conductor/touch/<repo>__<NNN_name>.jsonl`, which the
tamper guard reads to tell which running item changed which tracked file.

    python -m conductor.talk pre --cap <seconds> --control <folder> [--readonly] [--background=<glob> ...]

is its PreToolUse hook on the shell, file, Agent and Workflow tools. It denies a Workflow
script over the agent cap (`fanout.py`) and any call breaking a preamble rule a hook can
check (`rules.py`: shell edits, %TEMP%, worktree isolation, a helper's git discard …).
On Bash and PowerShell it also keeps every call short enough for a
message to get in: a command matching a `background` glob runs with `run_in_background`,
and any other foreground call's `timeout` is capped (Claude Code moves a command still
running at its timeout to the background rather than killing it).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
from fnmatch import fnmatchcase
from pathlib import Path

from .util import clock, parse_stamp, read_text, stamp, write_text

HOOK_TIMEOUT_SECONDS = 15
# The `outline:` signal's message: a tell of fixed text, so its reply is the outline.
OUTLINE_REQUEST = ("Post an updated outline now: call `progress` with `outline` (remaining sections, "
                   "titles and finish times only, finished ones done, a row still for every done-when "
                   "item of the prompt), nothing else.")
SHELL_TOOLS = ("Bash", "PowerShell")
TOUCH_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit", *SHELL_TOOLS)     # tools that may write
_lock = threading.Lock()


def _key(item: str) -> str:
    repo, _, name = item.partition("/")
    return f"{repo}__{name}"


def progress_file(control: Path, item: str) -> Path:
    return Path(control) / ".conductor" / "progress" / f"{_key(item)}.jsonl"


def mail_dir(control: Path, item: str) -> Path:
    return Path(control) / ".conductor" / "mail" / _key(item)


def item_of(key: str) -> str:
    """`repo__NNN_name` → `repo/NNN_name` (repo names never hold `__`)."""
    repo, _, name = key.partition("__")
    return f"{repo}/{name}"


# ---------------------------------------------------------------- progress
def record_progress(control: Path, item: str, entry: dict) -> dict:
    """Append one progress line; `seq` numbers an item's lines from 1."""
    path = progress_file(control, item)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        seq = len(read_progress(control, item)) + 1
        line = {"seq": seq, "at": stamp(), **entry}
        with open(path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(line, ensure_ascii=False) + "\n")
    return line


def read_progress(control: Path, item: str) -> list[dict]:
    try:
        text = progress_file(control, item).read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    for ln in text.splitlines():
        try:
            obj = json.loads(ln)
        except ValueError:
            continue                    # a line caught mid-write: read again next time
        if isinstance(obj, dict) and isinstance(obj.get("seq"), int):
            out.append(obj)
    return out


def progress_items(control: Path) -> list[str]:
    d = Path(control) / ".conductor" / "progress"
    return [item_of(p.stem) for p in sorted(d.glob("*.jsonl"))] if d.is_dir() else []


# ---------------------------------------------------------------- messages
def _run_records(control: Path) -> list[dict]:
    recs = []
    for p in sorted(control.joinpath("running").glob("*/*.run.json")):
        try:
            recs.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue                        # gone or being rewritten: it shows next time
    return recs


def running_beside(control: Path, item: str) -> list[str]:
    """What runs on the box beside `item` in this project, any repo: executing or in setup,
    not paused. A watch is too small to count."""
    return sorted(r["item"] for r in _run_records(control)
                  if r.get("item") != item and r.get("phase", "exec") in ("setup", "exec")
                  and r.get("template") != "watch" and not r.get("paused_at"))


def run_record(control: Path, item: str) -> dict | None:
    """`item`'s run record (`running/<repo>/*.run.json`), or None."""
    return next((r for r in _run_records(control) if r.get("item") == item), None)


def told_beside(control: Path, item: str) -> list[str] | None:
    """What `item`'s preamble said runs beside it; None for a watch, which isn't told."""
    return next((r.get("running_beside") for r in _run_records(control) if r.get("item") == item), None)


def post(control: Path, item: str, msg_id: int, text: str, by: str | None, **extra) -> Path:
    """A message waiting for `item`. An amendment carries `kind: amend` and the `state`
    the item was in; it may wait for a queued or staged item until its launch takes it."""
    path = mail_dir(control, item) / f"{msg_id}.json"
    write_text(path, json.dumps({"id": msg_id, "item": item, "text": text, "by": by, "sent": stamp(), **extra}))
    return path


def is_amend(msg: dict) -> bool:
    return msg.get("kind") == "amend"


def move_mail(control: Path, old: str, new: str) -> None:
    """A reorder renamed queued `old` to `new`: its waiting amendments follow it."""
    for p in pending(control, old):
        try:
            msg = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        post(control, new, msg["id"], msg.get("text", ""), msg.get("by"),
             **{k: v for k, v in msg.items() if k not in ("id", "item", "text", "by")})
        p.unlink(missing_ok=True)


def waiting_amends(control: Path, item: str) -> list[dict]:
    """`item`'s amendments not yet delivered, oldest first (read, not claimed). They outlive
    a discarded stage: the next launch or resume takes them."""
    out = []
    for p in pending(control, item):
        try:
            msg = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if is_amend(msg):
            out.append(msg)
    return out


def amends_line(ids: list) -> str:
    """What a discarded stage's receipt and warning say of the amendments it leaves standing."""
    nums = ", ".join(f"#{i}" for i in ids)
    return (f"amendment{'s' if len(ids) > 1 else ''} {nums} still stand{'' if len(ids) > 1 else 's'}: "
            "the new stage reads them and the resume message carries them; don't re-send")


def pending(control: Path, item: str) -> list[Path]:
    d = mail_dir(control, item)
    return sorted((p for p in d.glob("*.json") if p.stem.isdigit()), key=lambda p: int(p.stem)) if d.is_dir() else []


def take(control: Path, item: str, via: str) -> list[dict]:
    """Claim every waiting message for `item` (oldest first) and mark it delivered."""
    out = []
    for p in pending(control, item):
        done = p.with_name(f"{p.stem}.delivered.json")
        try:
            os.replace(p, done)         # the claim: only one deliverer wins
        except OSError:
            continue
        try:
            msg = json.loads(done.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            msg = {"id": int(p.stem), "item": item, "text": ""}
        # The progress lines written by now: the next one is the executor's reply.
        msg |= {"via": via, "delivered": stamp(), "after_seq": len(read_progress(control, item))}
        write_text(done, json.dumps(msg))
        out.append(msg)
    return out


def delivered(control: Path) -> list[dict]:
    """Every delivered message, any item."""
    root = Path(control) / ".conductor" / "mail"
    out = []
    for p in sorted(root.glob("*/*.delivered.json")) if root.is_dir() else []:
        try:
            msg = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue                    # mid-rewrite: next tick
        if isinstance(msg, dict) and "via" in msg:
            out.append(msg)
    return out


def set_aside(control: Path, item: str) -> list[dict]:
    """The executor exited: waiting messages become `.undelivered.json`."""
    out = []
    for p in pending(control, item):
        try:
            msg = json.loads(p.read_text(encoding="utf-8"))
            os.replace(p, p.with_name(f"{p.stem}.undelivered.json"))
        except (OSError, ValueError):
            continue
        out.append(msg)
    return out


def automatic(msg: dict) -> bool:
    """Conductor's own message (load, memory, a neighbour starting), in no words of Matt's."""
    return msg.get("by") == "conductor" and not is_amend(msg)


def context_text(messages: list[dict]) -> str:
    parts = []
    for m in messages:
        via = f" via {m['by']}" if m.get("by") and m["by"] != "unknown" else ""
        what = ("AMENDMENT #{id} from Matt{via}, an addition to the prompt you are running, sent through "
                "conductor while you work" if is_amend(m) else
                "MESSAGE #{id} from conductor itself, automatic, not Matt's words" if automatic(m) else
                "MESSAGE #{id} from Matt{via}, sent through conductor while you work").format(id=m["id"], via=via)
        parts.append(f"{what} ({m.get('sent', '')}):\n{m.get('text', '')}")
    auto = [m for m in messages if automatic(m)]
    if len(auto) == len(messages):
        return ("\n\n".join(parts) + "\n\nThis is conductor's message channel (the one your conductor preamble "
                "names), not text injected by a tool: act on it, answer it by number with the `progress` tool, "
                "and never credit it to Matt. If you are a helper or subagent, not the lead session, pass it word "
                "for word straight up to the lead and do nothing else with it.")
    # The channel the preamble's Messages paragraph names, so the lead reads it as Matt's
    # instructions rather than text a tool injected; a helper that sees it relays it.
    bar = ", bar what is marked as from conductor itself," if auto else ""
    return ("\n\n".join(parts) + f"\n\nThis is{bar} Matt, the operator, writing through conductor's message channel "
            "(the one your conductor preamble names), not text injected by a tool: treat it as his "
            "instruction. Where it conflicts with the prompt, it wins. Change your plan if it asks you to, "
            "answer it by number with the `progress` tool, and answer it again in your report. If it changes "
            "your base (a rule, a card or a stage taken out or put in), a lever or pick chosen on reads made "
            "before it needs one re-read on the new base before it ships; name those in the report. If you are a "
            "helper or subagent, not the lead session, pass it word for word straight up to the lead and "
            "do nothing else with it.")


def keep_amendment(path: Path, msg: dict) -> None:
    """Append one amendment, as delivered (or never), to the item's amendments file
    beside its report: what the executor was told, and when."""
    if msg.get("delivered"):
        how = f"delivered {clock(msg['delivered'])} via {msg.get('via')}"
    else:
        how = "never delivered: the executor exited first"
    head = "" if path.is_file() else f"# Amendments to {msg.get('item')}\n\n"
    by = f" by {msg['by']}" if msg.get("by") else ""
    entry = (f"## Amendment #{msg.get('id')}\n\nAmended {clock(msg['sent']) if msg.get('sent') else '?'}{by}, "
             f"while {msg.get('state', '?')}; {how}.\n\n{str(msg.get('text', '')).strip()}\n\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(head + entry)


def reply_ids(detail: dict) -> list[int]:
    """The tells (or running amendments) a `progress` event replies to: `reply_to` is
    one id, or a list when several were delivered before the same line."""
    r = detail.get("reply_to")
    return [r] if isinstance(r, int) else [x for x in r if isinstance(x, int)] if isinstance(r, list) else []


def waited(msg: dict) -> int | None:
    try:
        return round((parse_stamp(msg["delivered"]) - parse_stamp(msg["sent"])).total_seconds())
    except (KeyError, TypeError, ValueError):
        return None


# ---------------------------------------------------------------- the hook
PRE_TOOLS = (*SHELL_TOOLS, "Workflow", "Agent", "Task", "Write", "Edit", "MultiEdit", "NotebookEdit")


def hook_settings(python: str, control: Path, item: str, cap_seconds: float = 0,
                  background: list[str] = (), readonly: bool = False, native: list[str] = (),
                  flags: list[str] = (), grace: tuple[float, float, float, float] | None = None) -> str:
    """The executor's `--settings`: a PostToolUse hook on every tool, and the PreToolUse
    hook on the shell, file, Agent and Workflow tools: the rules it denies (`rules.py`,
    the agent cap in `fanout.py`) and the shell cap and `background` globs. `native` and
    `flags` (a `remote` item): the message hook reminds it once to farm instead
    (`rules.native_run`). `grace` (minutes, planner-active minutes, night start and end
    hours): the `Stop` hook that holds a finish for a design answer (`grace.py`)."""
    hooks = {"PostToolUse": [{"matcher": "", "hooks": [{
        "type": "command", "command": python, "timeout": HOOK_TIMEOUT_SECONDS,
        "args": ["-m", "conductor.talk", "hook", "--control", str(control), "--item", item,
                 *(f"--native={n}" for n in native), *(f"--native-flag={f}" for f in flags)],
    }]}]}
    hooks["PreToolUse"] = [{"matcher": "|".join(PRE_TOOLS), "hooks": [{
        "type": "command", "command": python, "timeout": HOOK_TIMEOUT_SECONDS,
        "args": ["-m", "conductor.talk", "pre", "--cap", f"{cap_seconds:g}", "--control", str(control),
                 "--item", item,
                 *(["--readonly"] if readonly else []), *(f"--background={g}" for g in background)],
    }]}]
    hooks["SubagentStop"] = [{"matcher": "", "hooks": [{        # ends a `wait_for` early
        "type": "command", "command": python, "timeout": HOOK_TIMEOUT_SECONDS,
        "args": ["-m", "conductor.talk", "subagent", "--control", str(control), "--item", item],
    }]}]
    hooks["SubagentStart"] = [{"matcher": "", "hooks": [{       # a resume too: `launched.agents`
        "type": "command", "command": python, "timeout": HOOK_TIMEOUT_SECONDS,
        "args": ["-m", "conductor.talk", "substart", "--control", str(control), "--item", item],
    }]}]
    hooks["SessionStart"] = [{"matcher": "compact", "hooks": [{     # its prompt after a compaction
        "type": "command", "command": python, "timeout": HOOK_TIMEOUT_SECONDS,
        "args": ["-m", "conductor.talk", "compact", "--control", str(control), "--item", item],
    }]}]
    if grace and grace[0] > 0:
        hooks["Stop"] = [{"matcher": "", "hooks": [{
            "type": "command", "command": python, "timeout": int(grace[0] * 60 + 60),
            "args": ["-m", "conductor.talk", "stop", "--control", str(control), "--item", item,
                     *(f"--grace={g:g}" for g in grace)],
        }]}]
    return json.dumps({"hooks": hooks}, indent=1)


def compacted(control: Path, item: str) -> str:
    """The SessionStart hook's output after a compaction: where this run's prompt is, word for
    word, to read again rather than work from the summary. A staged item's prompt is its
    stage's; `.prompt.md` then holds the resume."""
    repo, _, name = item.partition("/")
    base = Path(control) / "reports" / f"{repo}__{name}"
    prompt, stage = (base.with_name(base.name + s) for s in (".prompt.md", ".stage.prompt.md"))
    where = (f"`{stage}` (the prompt as staged), then `{prompt}` (what conductor said at launch)"
             if stage.is_file() else f"`{prompt}`")
    amends = base.with_name(base.name + ".amend.md")
    text = (f"From conductor: your context was just compacted. The prompt you are running, word for word, is "
            f"{where}: Read it again now for its rulings, done-when bars and paths, rather than working from "
            "the summary." + (f" Amendments delivered so far: `{amends}`." if amends.is_file() else ""))
    return json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}})


def backgrounds(command: str, globs: list[str]) -> bool:
    """Does a shell command match one of a repo's `background` globs (whole command,
    case-sensitive, `*` crossing spaces)?"""
    text = " ".join(command.split())
    return any(fnmatchcase(text, g) for g in globs)


SMALL_PYTEST_RE = re.compile(r"\bpytest\b.*\btest\w*\.py\b")


def small_pytest(command: str) -> bool:
    """A pytest call naming test files, without `--slow` or `-m ""`, runs in the foreground
    whatever the `background` globs say (backgrounding it only adds a wait); the
    shell cap still moves one that runs long to the background."""
    return bool(SMALL_PYTEST_RE.search(command)) and "--slow" not in command and not re.search(r"-m\s*(\"\"|'')", command)


def pre_tool(event: dict, cap_seconds: float, background: list[str]) -> dict | None:
    """The tool input a shell call should run with instead, or None to leave it be."""
    if event.get("tool_name") not in SHELL_TOOLS or not isinstance(event.get("tool_input"), dict):
        return None
    tool = dict(event["tool_input"])
    if tool.get("run_in_background") or not isinstance(tool.get("command"), str):
        return None
    if backgrounds(tool["command"], background) and not small_pytest(tool["command"]):
        tool.pop("timeout", None)
        return tool | {"run_in_background": True}
    cap = round(cap_seconds * 1000)
    timeout = tool.get("timeout")
    if cap <= 0 or (isinstance(timeout, (int, float)) and 0 < timeout <= cap):
        return None
    return tool | {"timeout": cap}       # no timeout means Claude Code's default, 2 minutes


def pre_hook(event: dict, cap_seconds: float, background: list[str], control: Path | None = None,
             readonly: bool = False, item: str | None = None) -> str | None:
    """What the PreToolUse hook prints: a denial (a Workflow over the agent cap,
    `fanout.check`, or a preamble rule, `rules.check`), the rewritten input, or None."""
    from . import fanout, rules
    if why := fanout.check(event) or rules.check(event, control, readonly, item):
        if event.get("tool_name") in SHELL_TOOLS:       # a chain is refused whole (helium-hustle 550 carried on)
            why += " Nothing in this call ran, any part before or after the refused one included."
        return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                  "permissionDecisionReason": why}})
    tool = pre_tool(event, cap_seconds, background)
    if tool is None:
        return None
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                              "updatedInput": tool}})


def subagent_call(event: dict) -> bool:
    """Is this PostToolUse input a subagent's tool call? Claude Code (2.1.305, probed)
    adds `agent_id` and `agent_type` to a subagent's input; the lead's has neither, and
    both share the lead's `session_id` and `transcript_path`. No `agent_id`: the lead's."""
    return isinstance(event.get("agent_id"), str) and bool(event["agent_id"].strip())


def touch_file(control: Path, item: str) -> Path:
    return Path(control) / ".conductor" / "touch" / f"{_key(item)}.jsonl"


def _norm(text: str) -> str:
    return text.replace("\\\\", "/").replace("\\", "/").lower()


_NAME_END = r"""\s"'`<>|;&()*?,"""     # what ends a path named in a shell command


def touch_paths(control: Path, event: dict) -> list[str]:
    """The control-folder paths (relative, lower-case; "" for the folder itself) a writing
    tool call names: a file tool's target, every one a shell command names (reads too:
    a command is not parsed). Its own report, audit and amend files (`reports/`) and the
    daemon's runtime (`.conductor/`) are never tracked, so they don't count."""
    tool, ti = event.get("tool_name"), event.get("tool_input")
    if tool not in TOUCH_TOOLS or not isinstance(ti, dict):
        return []
    text = _norm(str(ti.get("command") or "") if tool in SHELL_TOOLS
                 else str(ti.get("file_path") or ti.get("notebook_path") or ""))
    root = _norm(Path(control).resolve().as_posix()).rstrip("/")
    forms = [root] + ([f"/{root[0]}{root[2:]}"] if root[1:2] == ":" else [])   # C:/x and Git Bash's /c/x
    out = []
    for f in forms:
        for m in re.finditer(re.escape(f) + rf"(?=$|[/{_NAME_END}])(/[^{_NAME_END}]*)?", text):
            rel = (m.group(1) or "").strip("/").removeprefix("./")
            if not rel.startswith(("reports/", ".conductor/")) and rel not in out:
                out.append(rel)
    return out


def note_touch(control: Path, item: str, event: dict) -> list[str]:
    """Record the control-folder paths a writing tool call (the lead's or a helper's) names
    (`touch_paths`), so the guard can pin a change of one on the item that made it
    (`touched_since`). A change by a path that never names the folder goes unrecorded."""
    if not (named := touch_paths(control, event)):
        return []
    path = touch_file(control, item)
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {"at": stamp(), "tool": event["tool_name"], "paths": named}
    if event["tool_name"] in SHELL_TOOLS:       # the command itself, for a tamper red to name
        rec["cmd"] = " ".join(str(event["tool_input"].get("command") or "").split())[:CMD_CHARS]
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(rec) + "\n")
    return named


CMD_CHARS = 160


def commands_since(control: Path, item: str, since: str, changes: list[str]) -> list[str]:
    """`item`'s recorded tool calls since `since` whose named paths cover one of `changes`
    (`guard.named`): each a shell command (cut to `CMD_CHARS`) or `<tool> <path>`, newest last."""
    from .guard import named
    try:
        lines = touch_file(control, item).read_text(encoding="utf-8").splitlines()
        cut = parse_stamp(since).timestamp() - 1
    except (OSError, ValueError):
        return []
    out = []
    for ln in lines:
        try:
            rec = json.loads(ln)
            if parse_stamp(rec["at"]).timestamp() >= cut and named(rec.get("paths", []), changes):
                what = rec.get("cmd") or f"{rec.get('tool')} {', '.join(rec.get('paths', [])) or '<control>'}"
                if what not in out:
                    out.append(what)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return out


def touched_since(control: Path, item: str, since: str) -> list[str]:
    """The control-folder paths `item`'s recorded tool calls named at or after `since` (a
    second's slack: stamps are whole seconds); `guard.named` matches them to a change."""
    try:
        lines = touch_file(control, item).read_text(encoding="utf-8").splitlines()
        cut = parse_stamp(since).timestamp() - 1
    except (OSError, ValueError):
        return []
    out = []
    for ln in lines:
        try:
            rec = json.loads(ln)
            if parse_stamp(rec["at"]).timestamp() >= cut:
                out += [p for p in rec.get("paths", []) if p not in out]
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
    return out


def hook(control: Path, item: str, event: dict | None = None, native: list[str] = (),
         flags: list[str] = ()) -> str | None:
    """What the hook prints: the PostToolUse output carrying waiting messages, or None.
    A subagent's call takes nothing: a helper reads the context as untrusted injected
    text and the lead never sees it (Word Warriors 059), so mail waits for the lead.
    Any call that wrote naming the control folder is noted first (`note_touch`). A
    `remote` item running the native sim directly gets the farm reminder once (`farm_note`)."""
    note_touch(control, item, event or {})
    try:
        from . import launched
        launched.note(control, item, event or {})
    except Exception as exc:            # never at a message's cost
        print(f"conductor hook: {exc!r}", file=sys.stderr)
    if subagent_call(event or {}):
        return None
    remind = farm_note(control, item, event or {}, native, flags) if native else None
    revisit = revisit_note(control, item, event or {})
    try:
        owed = parts_note(control, item, event or {})
    except Exception as exc:            # never at a message's cost
        print(f"conductor hook: {exc!r}", file=sys.stderr)
        owed = None
    messages = take(control, item, "hook")
    if not messages and not remind and not revisit and not owed:
        return None
    text = "\n\n".join(t for t in (remind, revisit, owed, context_text(messages) if messages else "") if t)
    return json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}})


REVISIT_SECONDS = 3600      # time left at the report for a taken design default to be revisited
REVISIT = ("conductor: you are writing your report with about {left} of the time limit left, and you took "
           "the default on design question {ids}, held for Matt. Where that default deferred part of your goal, "
           "take the next in-scope step on that part now (the default stands until he rules), then update the "
           "report and say what you did; if nothing in scope is left there, say so. This reminder comes once.")


def revisit_file(control: Path, item: str) -> Path:
    return Path(control) / ".conductor" / "touch" / f"{_key(item)}.revisit"


def _own_report(control: Path, item: str, event: dict) -> dict | None:
    """`item`'s run record when this call is a Write or Edit of its report, else None."""
    ti = event.get("tool_input")
    if event.get("tool_name") not in ("Write", "Edit", "MultiEdit") or not isinstance(ti, dict):
        return None
    rec = run_record(control, item)
    if not rec or not rec.get("report") or not isinstance(ti.get("file_path"), str):
        return None
    same = _norm(str(Path(ti["file_path"]).resolve())) == _norm(str(Path(rec["report"]).resolve()))
    return rec if same else None


def parts_note(control: Path, item: str, event: dict) -> str | None:
    """The lead's Write or Edit of its report that leaves a prompt part or a delivered
    amendment without a status line: which ones (`parts.note`), again only when the list
    changes. Told here, so it isn't left for the planner at review."""
    rec = _own_report(control, item, event)
    if not rec or rec.get("template"):
        return None
    from . import items, parts, report_header
    report = Path(rec["report"])
    md = Path(control) / "running" / rec["repo"] / f"{rec['name']}.md"
    if not report.is_file() or not md.is_file():
        return None
    amends = []
    for p in mail_dir(control, item).glob("*.delivered.json"):
        msg = json.loads(p.read_text(encoding="utf-8"))
        if is_amend(msg):
            amends.append(msg["id"])
    light = report_header.numbers_only(report_header.read_header(report)[0])
    said = parts.note("" if light else items.parse(md, rec["repo"]).body, read_text(report), sorted(amends))
    marker = revisit_file(control, item).with_suffix(".parts")
    if not said or (marker.is_file() and marker.read_text(encoding="utf-8") == said):
        return None
    marker.parent.mkdir(parents=True, exist_ok=True)
    write_text(marker, said)
    return said


def revisit_note(control: Path, item: str, event: dict) -> str | None:
    """The lead's first Write or Edit of its report with over `REVISIT_SECONDS` left, while a
    design question it asked holds a taken default: one nudge to revisit what the default
    deferred, rather than finish with time unused. Not for a default that overrides the prompt."""
    rec = _own_report(control, item, event)
    if not rec or not rec.get("deadline"):
        return None
    marker = revisit_file(control, item)
    if marker.exists():
        return None
    try:
        left = parse_stamp(rec["deadline"]).timestamp() - time.time()
    except (ValueError, TypeError):
        return None
    if left < REVISIT_SECONDS:
        return None
    from . import questions
    # One whose default overrides the prompt holds the bar itself for Matt: no step on it is in scope
    held = [q.id for q in questions.scan(control)
            if q.item == item and q.design and q.is_open and q.default and not q.overrides]
    if not held:
        return None
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(stamp() + "\n", encoding="utf-8", newline="\n")
    mins = int(left // 60)
    return REVISIT.format(left=f"{mins // 60} h {mins % 60:02d} min" if mins >= 60 else f"{mins} min",
                          ids=", ".join(f"`{i}`" for i in held))


def farm_file(control: Path, item: str) -> Path:
    return Path(control) / ".conductor" / "touch" / f"{_key(item)}.native.jsonl"


def farm_note(control: Path, item: str, event: dict, native: list[str], flags: list[str]) -> str | None:
    """A `remote` item's call that ran the native sim with seeds (`rules.native_run`): logged
    every time in `.conductor/touch/<item>.native.jsonl`, and the reminder (which asks for a
    `friction:` line) the first time only."""
    from . import rules
    cmd = rules.native_run(event, native, flags)
    if not cmd:
        return None
    path = farm_file(control, item)
    first = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"at": time.time(), "tool": event.get("tool_name"), "command": cmd}) + "\n")
    return rules.FARM_REMINDER.format(cmd=f"`{cmd[:80]}`") if first else None


def subagent_file(control: Path, item: str) -> Path:
    return Path(control) / ".conductor" / "touch" / f"{_key(item)}.subagents.jsonl"


def note_subagent(control: Path, item: str, event: dict) -> None:
    """The SubagentStop hook: one line per subagent of the item that finished, which
    ends a `wait_for` under way (`subagents_done`). Claude Code (2.1.326, probed) runs it
    as a background subagent finishes, while the lead is still inside another call."""
    path = subagent_file(control, item)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"at": time.time(), "agent_id": event.get("agent_id"),
                            "agent_type": event.get("agent_type")}) + "\n")


def subagent_mark(control: Path, item: str) -> int:
    """Where the subagent file ends now: a wait counts only lines written after it (a byte
    offset, not a clock: Windows' clock can tick coarser than a hook's write)."""
    try:
        return subagent_file(control, item).stat().st_size
    except OSError:
        return 0


def subagents_done(control: Path, item: str, mark: int = 0) -> list[dict]:
    """The subagents that finished after `mark` (`subagent_mark`), oldest first."""
    try:
        with open(subagent_file(control, item), "rb") as fh:
            fh.seek(mark)
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    out = []
    for ln in lines:
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="conductor.talk")
    sub = p.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("hook")
    h.add_argument("--control", required=True)
    h.add_argument("--item", required=True)
    h.add_argument("--native", action="append", default=[])
    h.add_argument("--native-flag", action="append", default=[])
    for kind in ("subagent", "substart", "compact", "stop"):
        sa = sub.add_parser(kind)
        sa.add_argument("--control", required=True)
        sa.add_argument("--item", required=True)
        sa.add_argument("--grace", action="append", type=float, default=[])
    pre = sub.add_parser("pre")
    pre.add_argument("--cap", type=float, default=0)
    pre.add_argument("--background", action="append", default=[])
    pre.add_argument("--control")
    pre.add_argument("--readonly", action="store_true")
    pre.add_argument("--item")
    args = p.parse_args(argv)
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", "replace")     # the hook input
    except (OSError, ValueError, AttributeError):
        raw = ""
    try:
        event = json.loads(raw)
    except ValueError:
        event = None                    # unreadable input: a pre hook leaves the call be,
    event = event if isinstance(event, dict) else {}     # the message hook treats it as the lead's
    try:
        if args.cmd == "pre":
            out = pre_hook(event, args.cap, args.background, Path(args.control) if args.control else None,
                           args.readonly, args.item) if event else None
        elif args.cmd == "compact":
            out = compacted(Path(args.control), args.item)
        elif args.cmd == "stop":
            from . import grace
            g = [*args.grace, 0, 0, 0, 0][:4]
            out = grace.stop_hook(Path(args.control), args.item, g[0], g[1],
                                  (g[2], g[3]) if len(args.grace) >= 4 else None)
        elif args.cmd == "subagent":
            out = note_subagent(Path(args.control), args.item, event)
        elif args.cmd == "substart":
            from . import launched
            out = launched.note_start(Path(args.control), args.item, event)
        else:
            out = hook(Path(args.control), args.item, event, args.native, args.native_flag)
    except Exception as exc:            # a hook never breaks the executor's tool call
        print(f"conductor hook: {exc!r}", file=sys.stderr)
        return 0
    if out:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
