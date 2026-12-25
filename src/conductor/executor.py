"""Executors: the preamble, the `claude -p` command line, and reading what a run left.

The preamble text lives in `templates/preambles/` (`preambles.py`); this module picks the
texts an item gets and fills them in."""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import audits, docbudget, git, kept, load, questions, repo_config, worktrees
from . import images as images_mod
from . import parked as parked_mod
from .config import Config
from .items import Item
from .preambles import fill, texts
from .runlog import DROPPED, compact_log, gz_path, gzip_log, open_log, read_result, stored_log  # noqa: F401 - callers' names
from .report_header import (HEADER_KEYS, HEADER_WARNING_KIND, KEY_LINE, MAX_PICKS, OPTIONAL_KEYS,  # noqa: F401
                            STATUSES, TEXT_KEYS, header_block, header_end, header_warning, read_header)
from .util import clock, read_text

# A declared `max_hours` is a target to use; none is no limit, the kill only `backstop_hours`.
# With a time target, or a body that talks of spare time, the spare time is planned up front.
SPARE_RE = re.compile(r"\bspare (?:time|hours)\b|\btarget, not a (?:cap|ceiling)\b|\baim for about \d", re.IGNORECASE)


def _hours(max_hours: float, deadline: datetime) -> dict[str, str]:
    return {"max_hours": f"{max_hours:g}", "deadline": clock(deadline)}


def time_aim(t: dict[str, str] | None = None) -> str:
    """A prompt's own time line is the outline's target: the stage and the full preamble say so."""
    return " " + (t or texts())["time_aim"]


def time_stop(t: dict[str, str] | None = None) -> str:
    t = t or texts()
    return time_aim(t) + " " + t["time_stop"]


def time_text(item: Item, max_hours: float, deadline: datetime, light: bool = False) -> str:
    """The preamble's time sentence: a declared `max_hours` as a target, none as no limit."""
    t, declared = texts(), item.max_hours is not None
    if light:
        return fill(t["time_light" if declared else "time_light_none"], **_hours(max_hours, deadline))
    spare = (" " + fill(t["spare"], cap="the kill time" if declared else "the prompt's time")
             if declared or SPARE_RE.search(item.body) else "")
    return fill(t["time_budget" if declared else "time_none"], **_hours(max_hours, deadline)) + time_stop(t) + spare


# A repo's standing rulings: named first among the locked rulings when the repo has the file.
RULINGS = "docs/rulings.md"

# The calibration line, for an item that names a gate, band, target or seed count, or bumps the rules.
CALIBRATE_RE = re.compile(r"\b(gates?|gated|bands?|targets?|seeds?|seed count)\b", re.IGNORECASE)

# When an item gets the picker section: its body could produce candidates.
PICK_RE = re.compile(r"\bpicker|\bpick:|\bcandidates?\b|\balternatives?\b|\bart:\w|\bart (pipeline|template)",
                     re.IGNORECASE)

WATCH_TEMPLATE, EMERGENCY_TEMPLATE = "watch", "emergency"     # the lookers (`items.LOOKERS`)

SCRATCH = "out"     # the preambles' scratch folder; conductor git-ignores it at each launch

LIGHT_WORDS = 150   # a body under this many words, with none of the flags below, gets the light preamble

PROMPT_FOLLOWS = "The prompt follows.\n\n---\n\n"

HUNT_TEMPLATE = "bug_hunt"     # stops on yield: no leftover-budget line

PORT_VAR = "CONDUCTOR_PORT"

# Subagents on Opus (forced) and the 5-minute cache (the lead keeps 1 hour), by env since a stage and a merge
# executor get no --settings (docs/executors.md, *Subagents*).
SUBAGENT_ENV = {"CLAUDE_CODE_SUBAGENT_MODEL": "opus", "CLAUDE_CODE_SUBAGENT_MODEL_FORCE": "1",
                "CLAUDE_CODE_SUBAGENT_PROMPT_CACHE_TTL": "5m"}


def launch_env(port: str | None = None) -> dict[str, str]:
    """A launched session's variables over `procs.child_env`: `SUBAGENT_ENV`, `PORT_VAR` if given."""
    return {**SUBAGENT_ENV, **({PORT_VAR: port} if port is not None else {})}


def beside_tell(item: Item) -> str:
    """The message to each item already running when `item` starts beside it (the `tell:` path)."""
    return fill(texts()["beside_tell"], item=item.id, gist=item.gist())


STAGE_LANDED_SHOWN = 8


def landed_lines(cfg, item, old: str, new: str) -> str:
    """The commits that landed on `item`'s repo between staging and launch, for the stale-stage note."""
    try:
        got = git.commits_between(cfg.repos[item.repo], old, new)
    except (git.GitError, KeyError, OSError):
        got = []
    more = [f"- … {len(got) - STAGE_LANDED_SHOWN} more"] if len(got) > STAGE_LANDED_SHOWN else []
    lines = [f"- `{sha[:9]}` {subject}" for sha, subject in got[:STAGE_LANDED_SHOWN]] + more
    return "\n" + fill(texts()["stage_landed"], lines="\n".join(lines)) if lines else ""


def _ticks(names: list[str]) -> str:
    return ", ".join(f"`{n}`" for n in names)


def _where(cfg: Config, item: Item, run: dict, light: bool = False, watch: bool = False) -> str:
    """The preamble's working-directory lines. A readonly item in a worktree gets only the
    readonly line: the commit and merge rules are for work that lands. An emergency response's
    template says where it works. A readonly item doing real work (not a watch) may be told to
    record or commit something: that goes in `carry:`."""
    if not item.readonly or item.template == EMERGENCY_TEMPLATE:
        return "" if item.readonly else _workdir(cfg, item, run, light)
    t = texts()
    ledger = not watch and kept.seed_ledger(cfg, item.repo)
    carry = "" if watch else " " + fill(t["readonly_carry"], ledger="seed-ledger entries and " if ledger else "",
                                        es="" if ledger else "es") + (
        " " + fill(t["readonly_light"], item_name=item.name, papers=kept.papers(cfg, item, run).as_posix())
        if light else "")
    if not run.get("worktree"):
        return _workdir(cfg, item, run, light) + "\n" + t["readonly"] + carry
    return t["readonly"] + carry + worktrees.notes(run)


def _workdir(cfg: Config, item: Item, run: dict, light: bool = False) -> str:
    t = texts()
    if not run.get("worktree"):
        return fill(t["workdir_main"], repo=item.repo, repo_path=cfg.repos[item.repo])
    return fill(t["workdir_tree_light" if light else "workdir_tree"], repo=item.repo, cwd=run["worktree"],
                branch=run["branch"], main=cfg.opts(item.repo).main, base=run["base"][:10],
                repo_path=cfg.repos[item.repo], shared=worktrees.notes(run))

# Per-server tool timeout for the ask server: Claude Code otherwise aborts a call silent
# for 30 minutes. Seven days in ms, under 2**31 ms where a JavaScript timer would wrap.
# The ask server's progress notifications cover the same limit independently.
ASK_TIMEOUT_MS = 7 * 24 * 3600 * 1000


@dataclass
class RunPaths:
    report: Path
    log: Path          # stream-json stdout, the raw output
    stderr: Path
    prompt: Path       # exactly what was sent on stdin
    mcp: Path          # the --mcp-config naming the ask server
    settings: Path     # the --settings holding the message hook
    setup: Path        # output of the repo's setup commands
    stage_log: Path    # the staging phase's stream-json, stderr and prompt
    stage_stderr: Path
    stage_prompt: Path
    merge_log: Path    # a merge executor resolving a prose conflict: stream-json, stderr, prompt
    merge_stderr: Path
    merge_prompt: Path
    audit: Path        # the audit notes an `audit: true` or general-audit item keeps
    amend: Path        # every amendment delivered to the item, in order, with times
    original: Path     # a resume item's extract of its original's events

    @classmethod
    def for_item(cls, cfg: Config, item: Item) -> "RunPaths":
        return cls.for_name(cfg, item.repo, item.name)

    @classmethod
    def for_name(cls, cfg: Config, repo: str, name: str) -> "RunPaths":
        report = cfg.report_path(repo, name)
        base = report.with_suffix("")
        def sib(suffix: str) -> Path:
            return base.with_name(base.name + suffix)
        return cls(report, sib(".log"), sib(".stderr.log"), sib(".prompt.md"), sib(".mcp.json"),
                   sib(".settings.json"), sib(".setup.log"), sib(".stage.log"), sib(".stage.stderr.log"), sib(".stage.prompt.md"),
                   sib(".merge.log"), sib(".merge.stderr.log"), sib(".merge.prompt.md"), sib(".audit.md"),
                   sib(".amend.md"), sib(".original.md"))


def build_prompt(cfg: Config, item: Item, paths: RunPaths, max_hours: float, deadline: datetime,
                 run: dict | None = None, resume: dict | None = None, notes: str = "", usage: str = "",
                 amends: list[dict] = (), beside: list[tuple[str, str]] = (), resumed: str = "",
                 parked: list[dict] = (), choices: str = "", defaults: list[str] = ()) -> str:
    """The execution preamble and the item body; with `resume` (old/new base, landed count), the
    message that resumes a staged session instead. `notes`: a cleanup's audit notes, inlined;
    `usage`: a disk cleanup's control-folder sizes and worktrees; `amends`: amendments written
    before the launch, appended in order; `beside`: the (id, gist) of each item it is warned
    about starting beside (the *Beside you* paragraph); `resumed`: a resume item's paragraph on
    its original (`resume.paragraph`); `parked`: the parked edits it carries (`parked.section`);
    `choices`: a `needs_pick` item's saved choices (`picks.section`); `defaults`: its stage's
    unanswered questions."""
    run = run or {}
    t = texts()
    prose = cfg.opts(item.repo).prose
    keeps = audits.writes_notes(item.meta())
    watch = item.template in (WATCH_TEMPLATE, EMERGENCY_TEMPLATE)
    light = is_light(item)
    pick = not light and not watch and wants_pick(item)
    running = run.get("running_beside")
    serves = not watch and bool(run.get("port")) and has_servers(cfg, item, run)
    writes = ("\n" + fill(t["writes_light" if light else "writes"],
                          roots=", ".join(f"`{p.as_posix()}`" for p in cfg.write_roots))
              if cfg.write_roots and not item.readonly and not watch else "")
    only = t["only_two"] if keeps else t["only_light"] if light else t["only_one"]
    rulings = not watch and has_rulings(cfg, item, run)
    if writes:
        too = " " + t["roots_too"]
        only = only[:-1] + too + "." if only.endswith(".") else only + too
    papers = ("papers_readonly" if item.readonly else "papers_kept"
              if not (watch or light) and kept.no_results(cfg, item.repo) else "papers")
    ledger = wants_calibrate(item) and not kept.farms_cases(cfg) and kept.seed_ledger(cfg, item.repo)
    text = fill(t["watch" if watch else "light" if light else "full"],
        item_id=item.id, item_name=item.name, project=cfg.project,
        role="emergency response" if item.template == EMERGENCY_TEMPLATE else "watch",
        workdir=_where(cfg, item, run, light or watch, watch),
        threads=load.run_threads(),
        papers=fill(t[papers], item_name=item.name, kept=kept.where(cfg, item, run).as_posix(),
                    papers=kept.papers(cfg, item, run).as_posix(), results=cfg.opts(item.repo).results),
        run_checks=t["run_checks_readonly" if item.readonly else "run_checks"],
        paths="\n" + fill(t["paths"], globs=_ticks(item.paths),
                          prose=" " + fill(t["prose"], globs=_ticks(prose)) if prose else "") if item.paths else "",
        writes=writes,
        port="\n" + fill(t["port_light"], port=run["port"], port_var=PORT_VAR) if light and serves else "",
        calibrate=" " + t["calibrate"] + (" " + fill(t["calibrate_ledger"], ledger=ledger) if ledger else "")
        if wants_calibrate(item) else "",
        now="\n" + fill(t["running_now"], items=", ".join(running) or "nothing") if running is not None else "",
        leftover="" if item.readonly or item.template == HUNT_TEMPLATE
        else " " + t["leftover_light" if light else "leftover_full"],
        beside="\n" + fill(t["beside"], items="\n".join(f"- {i}: {g}" for i, g in beside)) if beside else "",
        resumed=resumed,
        audit="\n" + audits.fill(audits.template_text("audit"), notes_path=str(paths.audit.resolve()))
        + ("\n" + t["audit_fix"] + "\n" if item.audit and not item.readonly and not item.template else "")
        if keeps else "",
        only=only,
        numbers="" if item.readonly or item.template else "\n" + t["numbers_only_light" if light else "numbers_only"],
        review=review_text(item, run, light or watch, rulings),
        rulings=t["rulings_full"] + " " if rulings else "",
        rulings_light=" " + t["rulings_light"] if rulings else "",
        calls=calls_text(cfg, item.repo, light or watch),
        servers="\n" + fill(t["servers"], port=run["port"]) + "\n" if not light and serves else "",
        max_hours=f"{max_hours:g}", ask_minutes=f"{cfg.ask_default_minutes:g}",
        deadline=clock(deadline), report=paths.report.resolve(),
        time="" if watch else time_text(item, max_hours, deadline, light),
        pick="\n" + t["pick"] + "\n" if pick else "", pick_line=t["pick_line"] + "\n" if pick else "",
        checks=checks_text(cfg.opts(item.repo).warning_checks),
        tail="" if resume else PROMPT_FOLLOWS,
    )
    gb = memory_budget(cfg, item)
    extra = (choices + images_text(item, run.get("images") or [], run.get("images_missing") or [])
             + ("\n\n" + fill(t["memory_budget"], gb=f"{gb:g}") + "\n" if gb and not watch else "")
             + parked_mod.settled_section(cfg.control, item) + parked_mod.section(list(parked)) + ("\n\n" + t["external"] + "\n" if item.external_data else "")
             + ("\n\n" + fill(t["config"], lines="\n".join(repo_config.lines(item.repo, item.config))) + "\n"
                if item.config else "")
             + ("" if watch else kept.section(cfg, item.repo))
             + ("" if watch or item.readonly else docbudget.section(
                 cfg, item.repo, item.body + (audits.template_text(item.template) if item.template else ""))))
    if not resume:
        return text + body(cfg, item, notes, usage) + extra + "".join(amend_text(m, staged=False) for m in amends)
    n = resume["landed"]
    landed = fill(t["landed"], n=n, old=resume["old"][:10]) if n else t["landed_none"]
    head = fill(t["resume"], old=resume["old"][:10], new=resume["new"][:10], main=cfg.opts(item.repo).main,
                landed=landed, resume_time=fill(t["resume_time_none" if item.max_hours is None else "resume_time"],
                                                **_hours(max_hours, deadline))) + "\n\n"
    if defaults:
        stale = fill(t["stage_stale"], n=n, commits=landed_lines(cfg, item, resume["old"], resume["new"])) + "\n"
        head += fill(t["stage_defaults"], lines="\n".join(questions.default_lines(list(defaults), "")),
                     stale=stale if n else "") + "\n"
    tail = "\n" + t["resume_amends"] + "\n" + "".join(amend_text(m) for m in amends) if amends else ""
    return head + text.rstrip() + "\n" + t["staged_prompt"] + "\n" + extra + tail


def review_text(item: Item, run: dict, short: bool = False, rulings: bool = False) -> str:
    """The full preamble's *Diff review*: only a writable item that isn't a template, against
    the commit it started from (its worktree's base, or the main checkout's head); with
    `rulings`, the brief carries the repo's `docs/rulings.md`."""
    if short or item.template or item.readonly:
        return ""
    t = texts()
    base = (run.get("base") or run.get("repo_head") or "")[:10] or "<the commit you started from>"
    if item.ultracode:
        return "\n" + fill(t["review_ultra"], base=base, rulings=t["review_ultra_rulings"] if rulings else "") + "\n"
    return "\n" + fill(t["review"], base=base, rulings=" " + t["review_rulings"] if rulings else "") + "\n"


def has_rulings(cfg: Config, item: Item, run: dict) -> bool:
    """The repo keeps its standing rulings in `docs/rulings.md`: in the item's worktree, else
    its main checkout."""
    root = Path(run.get("worktree") or cfg.repos[item.repo])
    return (root / RULINGS).is_file()


def checks_text(commands: list[str]) -> str:
    """The repo's `warning_checks` (conductor.toml) for the preamble's `warnings:` line:
    `` and `a`; `b` ``, or nothing."""
    return " and " + "; ".join(f"`{c}`" for c in commands) if commands else ""


def amend_text(msg: dict, staged: bool = True) -> str:
    """One amendment: to a staged session (its stage or resume message), else appended to a
    fresh prompt, where it says it wins over the prompt above."""
    by = f", via {msg['by']}" if msg.get("by") and msg["by"] != "unknown" else ""
    text = fill(texts()["resume_amend" if staged else "amend"], id=msg.get("id"), by=by,
                when=clock(msg["sent"]) if msg.get("sent") else "?", text=str(msg.get("text", "")).strip())
    return ("\n" if staged else "\n\n") + text + "\n"


def calls_text(cfg: Config, repo: str, light: bool = False) -> str:
    """The preamble's *Short calls* paragraph, or nothing when the cap is off."""
    cap, bg = cfg.foreground_seconds, cfg.opts(repo).background
    if cap <= 0:
        return ""
    t, values = texts(), {"cap": f"{cap:g}", "cap_ms": round(cap * 1000)}
    if light:
        return "\n" + fill(t["calls_light"], **values) + "\n"
    return "\n" + fill(t["calls"], **values, bg=fill(t["calls_bg"], globs=_ticks(bg)) if bg else "") + "\n"


def is_light(item: Item) -> bool:
    """A small item gets the light preamble: a body under `LIGHT_WORDS` words, none of `ultracode`,
    `template`, `resume`, `audit` or an explicit `max_hours`, and nothing that could produce
    candidates (a short art round still needs the picker schema)."""
    return (len(item.body.split()) < LIGHT_WORDS and not item.ultracode and not item.template
            and not item.resume_of and not item.audit and item.max_hours is None and not wants_pick(item))


def wants_pick(item: Item) -> bool:
    """The full preamble's picker section goes in when the item could produce candidates."""
    return bool(PICK_RE.search(item.body))


DEV_SCRIPT_RE = re.compile(r"^(dev|preview)\b")


def has_servers(cfg: Config, item: Item, run: dict) -> bool:
    """The *Servers* paragraph (and with it the port) goes in when the repo has a run target,
    or a `package.json` at its root or one folder down (a `web/` folder) has a dev or
    preview script (`dev`, `dev:web`, `preview`)."""
    repo = cfg.repos[item.repo]
    if any(Path(t.cwd).resolve().is_relative_to(Path(repo).resolve()) for t in cfg.targets.values()):
        return True
    root = Path(run.get("worktree") or repo)
    return any(_dev_scripts(p) for p in (root / "package.json", *root.glob("*/package.json"))
               if "node_modules" not in p.parts)


def _dev_scripts(path: Path) -> bool:
    try:
        scripts = json.loads(read_text(path)).get("scripts") or {}
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(scripts, dict) and any(DEV_SCRIPT_RE.match(k) for k in scripts)


def wants_calibrate(item: Item) -> bool:
    """The calibration line goes in for a `rules: true` item or a body naming a gate, band,
    target or seed count."""
    return item.rules or bool(CALIBRATE_RE.search(item.body))


def memory_budget(cfg: Config, item: Item) -> float:
    """The item's memory budget in GB (`memory_gb`, else `[defaults] memory_budget_gb`); 0: none."""
    return item.memory_gb if item.memory_gb is not None else cfg.memory_budget_gb


def _commit_line(readonly: bool) -> str:
    return " (read them; a readonly item commits nothing)" if readonly else "; commit them with your work"


def images_text(item: Item, rels: list[str], gone: list[str]) -> str:
    """The prompt's *Matt's images* block: the pictures placed in the worktree (`images.place`)."""
    if not rels and not gone:
        return ""
    lost = (f"\nNot found in the control folder's images/, so not placed: {', '.join(gone)}. Say so in your "
            "report's first lines." if gone else "")
    return "\n\n" + fill(texts()["images"], commit=_commit_line(item.readonly), list=images_mod.listing(rels),
                         missing=lost) + "\n"


def amend_images_text(rels: list[str], readonly: bool) -> str:
    return fill(texts()["images_amend"], commit=_commit_line(readonly), list=images_mod.listing(rels))


def build_stage_prompt(cfg: Config, item: Item, run: dict, choices: str = "", amends: list[dict] = ()) -> str:
    """`amends`: amendments still waiting (a rewrite discarded the stage they were sent to)."""
    t = texts()
    tail = "\n" + t["stage_amends"] + "\n" + "".join(amend_text(m) for m in amends) if amends else ""
    stage_time = fill(t["stage_time_none" if item.max_hours is None else "stage_time"],
                      max_hours=f"{item.max_hours or 0:g}") + time_aim(t)
    return fill(t["stage"], item_id=item.id, project=cfg.project, workdir=_workdir(cfg, item, run),
                stage_minutes=f"{cfg.stage_minutes:g}", main=cfg.opts(item.repo).main, stage_time=stage_time,
                ) + "\n\n" + PROMPT_FOLLOWS + body(cfg, item) + choices + tail


def body(cfg: Config, item: Item, notes: str = "", usage: str = "") -> str:
    """What follows the preamble: the item body, or for a `template:` item the template's text (a
    cleanup's with its audit notes inlined, a disk cleanup's with conductor's measurements) and
    then whatever the planner (or conductor, for a watch or an emergency response) wrote."""
    if not item.template:
        return item.body
    text = audits.fill(audits.template_text(item.template), repo=item.repo, project=cfg.project,
                       notes=notes.strip(), usage=usage.strip(), original=item.resume_of or "",
                       stuck_minutes=f"{cfg.watch_stuck_minutes:g}").rstrip() + "\n"
    t = texts()
    if item.template == "self_audit":
        text += "\n" + t["leftover_audit"] + "\n"
    elif item.template not in (WATCH_TEMPLATE, HUNT_TEMPLATE, EMERGENCY_TEMPLATE) and not item.readonly:
        # a watch never has an hour left; a bug hunt stops on yield
        text += "\n" + t["leftover"] + "\n"
    if item.body.strip():
        who = t[{WATCH_TEMPLATE: "who_watch", EMERGENCY_TEMPLATE: "who_emergency"}.get(item.template, "who_planner")]
        text += f"\n---\n\n{who}:\n\n{item.body}"
    return text


def mcp_config(cfg: Config, item: Item, session_id: str, workdir: Path | str) -> str:
    """The executor's --mcp-config: the ask server, run by the daemon's own interpreter."""
    from .ask_server import SERVER_NAME
    return json.dumps({"mcpServers": {SERVER_NAME: {
        "type": "stdio", "command": sys.executable, "timeout": ASK_TIMEOUT_MS, "alwaysLoad": True,
        "args": ["-m", "conductor.ask_server", "--control", str(cfg.control), "--item", item.id,
                 "--default-minutes", f"{cfg.ask_default_minutes:g}", "--session-id", session_id,
                 "--workdir", str(workdir)],
    }}}, indent=1)


def hook_settings(cfg: Config, item: Item) -> str:
    """The executor's --settings: the PostToolUse hook that delivers messages and the PreToolUse
    hook that keeps shell calls short (`foreground_seconds`, the repo's `background` globs), run
    by the daemon's console interpreter, and `"ultracode": true` for an `ultracode` item. The
    settings key is what turns ultracode on in `-p`: the keyword in the prompt does not, and
    neither does a message (hook context) or a later edit of this file."""
    from .procs import console_python
    from .talk import hook_settings as settings
    names, flags = [], []
    try:
        from . import remote             # optional (docs/remote-workers.md): a `remote` item's farm reminder
        if remote.wants(cfg.control, item):
            names, flags = remote.native_hint(cfg.control)
    except ImportError:
        pass
    data = json.loads(settings(console_python(), cfg.control, item.id, cfg.foreground_seconds,
                               cfg.opts(item.repo).background, native=names, flags=flags,
                               # an emergency response commits a fix, so it is never readonly here
                               readonly=item.readonly and item.template != EMERGENCY_TEMPLATE,
                               # no design grace for a watch or an emergency response (they never ask)
                               grace=None if item.template in ("watch", EMERGENCY_TEMPLATE) else
                               (cfg.design_grace_minutes, cfg.planner_active_minutes,
                                cfg.night_start_hour, cfg.night_end_hour)))
    if item.ultracode:
        data["ultracode"] = True
    return json.dumps(data, indent=1)


def command(cfg: Config, session_id: str, mcp: Path | None, resume: bool = False,
            settings: Path | None = None, fork_of: str | None = None, model: str | None = None) -> list[str]:
    """`--session-id` for a new session; `--resume` continues a staged one; `fork_of`
    (a resume item) resumes that finished session as a fork under `session_id`, leaving
    the original as it was. A stage gets no --mcp-config (it may not ask) and no
    --settings (nobody messages a stage). `model`: the full id (`models.py`); a resume
    passes the one its session was launched with, None (a run that recorded none) passes none."""
    from .procs import resolve
    session = (["--resume", fork_of, "--fork-session", "--session-id", session_id] if fork_of
               else ["--resume" if resume else "--session-id", session_id])
    return [resolve(cfg.command[0]), *cfg.command[1:], "-p", "--dangerously-skip-permissions",
            "--output-format", "stream-json", "--verbose", *session, *(["--model", model] if model else []),
            *(["--mcp-config", str(mcp)] if mcp else []), *(["--settings", str(settings)] if settings else []),
            *cfg.args]
