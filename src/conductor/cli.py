"""`conductor run | status | inbox | events | questions | audits | answer | tell | outline | amend | checkpoint | session | stats | open | open-path | run-target | pick | init | rename-repo | remote | prune | app | autostart | mcp`."""

from __future__ import annotations

import argparse
import faulthandler
import os
import sys
from pathlib import Path

from . import config as config_mod
from . import audits, desktop, items, memory, questions, state, waits
from .events import EventLog
from .inbox import describe, latest_outline, outline_line, progress_line, render
from .resume import label as resume_label
from .util import clock, duration, now, parse_since, parse_stamp, write_text


def _control(arg: str | None) -> Path:
    """Explicit argument, else $CONDUCTOR_CONTROL, else the current folder."""
    return Path(arg or os.environ.get("CONDUCTOR_CONTROL") or ".").resolve()


def _open(arg: str | None) -> tuple[config_mod.Config, EventLog]:
    cfg = config_mod.load(_control(arg))
    return cfg, EventLog(cfg.events_db)


AFTER_WAIT_SECONDS = 60


def wait_exit(pid: int, timeout: float) -> bool:
    """Wait for process `pid` to exit; False if it is still alive after `timeout`."""
    import time
    from .procs import alive
    end = time.monotonic() + timeout
    while alive(pid, None):
        if time.monotonic() >= end:
            return False
        time.sleep(0.2)
    return True


DETACH_WAIT_SECONDS = 60


def run_detached(cfg: config_mod.Config) -> int:
    """Start the daemon as the app's *Start daemon* does (`procs.spawn_daemon`): it
    outlives this shell and any Claude Code session that ran it. A live daemon is left alone."""
    import time
    from .procs import spawn_daemon
    if (d := state.daemon_info(cfg)).alive:
        print(f"conductor: {cfg.project} daemon already running (pid {d.pid})")
        return 0
    log = cfg.state_dir / "daemon.out.log"
    spawn_daemon(cfg.control, log)
    end = time.monotonic() + DETACH_WAIT_SECONDS     # the pid spawned is a shim; daemon.json has the daemon's
    while not (d := state.daemon_info(cfg)).alive:
        if time.monotonic() >= end:
            print(f"conductor: no daemon after {DETACH_WAIT_SECONDS}s; see {log}", file=sys.stderr)
            return 1
        time.sleep(0.5)
    print(f"conductor: {cfg.project} daemon started (pid {d.pid}); output in {log}")
    return 0


def cmd_run(args) -> int:
    from .daemon import Daemon, DaemonError
    cfg = config_mod.load(_control(args.control))
    if args.detach:
        return run_detached(cfg)
    if args.after:
        # The handshake: the daemon restarting itself hands over only once this file shows
        # the config loads and the code imports; the new daemon removes it under the lock.
        from .daemon_restart import READY_FILE
        write_text(cfg.state_dir / READY_FILE, f"{os.getpid()}\n")
    if args.after and not wait_exit(args.after, AFTER_WAIT_SECONDS):
        # A daemon restarting itself started this one first; the lock refuses while it lives.
        print(f"conductor: pid {args.after} still running after {AFTER_WAIT_SECONDS}s", file=sys.stderr)
    print(f"conductor: {cfg.project} at {cfg.control} — Ctrl+C stops the daemon, not the executors")
    try:            # a native crash (no Python exception) leaves its stack in daemon.out.log (daemon_crash)
        faulthandler.enable()
    except (RuntimeError, ValueError):      # no usable stderr
        pass
    try:
        Daemon(cfg).run_forever()
    except DaemonError as exc:
        print(f"conductor: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_status(args) -> int:
    cfg, log = _open(args.control)
    d = state.daemon_info(cfg)
    beat = clock(d.beat) if d.beat else "never"
    if d.alive:
        daemon = f"running (pid {d.pid}, since {clock(d.started)})" + (
            f" but not answering: last heartbeat {beat}" if d.stale else "")
    elif d.died:
        daemon = f"not running: it died (pid {d.pid}, last heartbeat {beat}; it never stopped cleanly)"
    else:
        daemon = "not running"
    print(f"{cfg.project} — daemon {daemon}")
    if ended := state.abnormal_end(d):
        print(f"  {ended}")
    print(memory.line(cfg)[0])
    if busy := memory.load_line(cfg):
        print(busy)
    view = state.scan(cfg, log)
    decisions = state.decide(cfg, view)
    open_qs = [q for q in questions.scan(cfg.control) if q.is_open]
    for repo in cfg.repos:
        print(f"\n{repo}  ({cfg.repos[repo]})")
        for item_id, rec in view.running.items():
            if rec["repo"] != repo:
                continue
            where = f", on {rec['branch']}" if rec.get("branch") else ""
            if rec.get("phase") == "merge":
                hold = log.last("hold", item=item_id)
                why = f" — {hold.detail.get('reason')}" if hold and hold.detail.get("merge") else ""
                print(f"  merging  {rec['name']}  {rec['outcome']['status']}{where}{why}")
                continue
            age = (now() - parse_stamp(rec["started"])).total_seconds()
            if rec.get("phase") == "setup":
                s = rec.get("setup") or {}
                print(f"  setup    {rec['name']}  {duration(age)}, pid {s.get('pid')}{where}: "
                      + "; ".join(s.get("commands") or []))
                continue
            blocked = [q.id for q in open_qs if q.item == item_id and q.block]
            kill = (f"blocked on {blocked[0]} (kill time moves)" if blocked
                    else f"kill at {clock(rec['deadline'])}")
            extra = (f", {resume_label(rec)}" if rec.get("resume_of") else ", readonly" if rec.get("readonly") else "")
            extra += f", port {rec['port']}" if rec.get("port") else ""
            extra += (", alongside" if rec.get("alongside") else "") + (
                f", beside {', '.join(rec['beside'])}" if rec.get("beside") else "")
            print(f"  running  {rec['name']}  {duration(age)}, pid {rec.get('pid')}{where}{extra}, {kill}")
            if (p := log.last("progress", item=item_id)) and p.detail.get("note"):
                print(f"           progress {clock(p.ts)}: {progress_line(p)}")
            if o := latest_outline(log, item_id):
                print(f"           {outline_line(o)}")
        for item_id, rec in view.staged.items():
            if rec["repo"] == repo:
                age = (now() - parse_stamp(rec["started"])).total_seconds()
                s = rec.get("setup") or {}
                what = (f"staging  {rec['name']}  {duration(age)}, setup pid {s.get('pid')}" if s.get("state") == "running"
                        else f"staging  {rec['name']}  {duration(age)}, pid {rec.get('pid')}" if rec["phase"] == "staging"
                        else f"staged   {rec['name']}  plan ready, resumes when it can run")
                print(f"  {what}")
        aside = [i for i in view.queued.get(repo, []) if i.id in view.set_aside]
        for i, item in enumerate(view.queue(repo) + aside):
            note = ""
            if why := view.set_aside.get(item.id):
                note = f"  — held (only this item): {why}"
            elif i == 0 and decisions[repo].action in ("hold", "wait", "run", "resume", "stage"):
                note = f"  — {decisions[repo].action}" + (f": {decisions[repo].reason}" if decisions[repo].reason else "")
            print(f"  queued   {item.name}" + (f" ({resume_label(item.meta())})" if item.resume_of else "") + note)
        if (ev := view.red_hold.get(repo)) and (er := view.emergency.get(repo)):
            print(f"  red      {ev.item} (#{ev.id}): emergency response {er} running; the queue moves on its verdict")
        elif ev:
            print(f"  held     after red {ev.item} (#{ev.id}); signal `clear: {repo}` to release")
        if not (view.queued.get(repo) or view.red_hold.get(repo)
                or any(r["repo"] == repo for r in [*view.running.values(), *view.staged.values()])):
            print("  idle")
        if notes := view.unused_notes(cfg, repo):
            print(f"  {audits.pending(len(notes), [n.item for n in notes])}")
    proposed = sorted(cfg.path("proposed").glob("*.md")) if cfg.path("proposed").is_dir() else []
    if proposed:
        print(f"\nproposed: {', '.join(p.stem for p in proposed)}")
    for ln in waits.lines(cfg, log, waiting=True):
        print(f"  {ln}")
    if open_qs:
        print(f"\nquestions open: {', '.join(q.id for q in open_qs)}")
    if line := state.unreviewed_line(cfg, view):
        print(f"\n{line}")
    if cp := view.checkpoint:
        print(f"\n{describe(cp)}, {clock(cp.ts)}; "
              f"{sum(1 for i in view.finishes if view.settled(i))} earlier item(s) settled and hidden")
    unread = log.max_id() - log.read_mark()
    print(f"\ninbox: {unread} event(s) since read mark #{log.read_mark()}")
    return 0


def cmd_questions(args) -> int:
    cfg = config_mod.load(_control(args.control))
    shown = [q for q in questions.scan(cfg.control) if args.all or q.is_open]
    if not shown:
        print("no open questions" if not args.all else "no questions")
    for q in shown:
        if q.is_open:
            how = (f"design, held for Matt; default applied: {q.default}" if q.design else "blocking" if q.block
                   else f"default at {clock(q.deadline)}: {q.default}")
        else:
            how = f"{q.result.get('outcome')} {clock(q.result['at'])}: {q.result.get('text') or q.result.get('reason')}"
        print(f"{q.id}  ({q.item}, asked {clock(q.asked)}) — {how}")
        for ln in q.body.rstrip().splitlines():
            print(f"    {ln}")
        print()
    return 0


def cmd_audits(args) -> int:
    cfg, log = _open(args.control)
    view = state.scan(cfg, log)
    claimed = view.claimed_notes()
    for repo in cfg.repos:
        notes = audits.notes(cfg, repo, view.finishes, view.audit_used, include_used=True)
        free = [n for n in notes if n.used_by is None and n.item not in claimed]
        print(f"{repo}: {len(free)} unused audit note(s)")
        for n in notes:
            if n in free or args.all:
                lines = len(n.path.read_text(encoding="utf-8", errors="replace").splitlines())
                how = (f"used by {n.used_by.item or n.used_by.detail.get('by')} (#{n.used_by.id})" if n.used_by else
                       "claimed by a running cleanup" if n.item in claimed else "unused")
                print(f"  {n.item}  finished {n.finish.detail.get('status')} {clock(n.finish.ts)} — "
                      f"{cfg.rel(n.path)} ({lines} lines) · {how}")
    return 0


def cmd_answer(args) -> int:
    cfg = config_mod.load(_control(args.control))
    q = questions.find(cfg.control, args.id)
    if q is None:
        print(f"conductor: no single question matches {args.id!r} (see `conductor questions --all`)",
              file=sys.stderr)
        return 1
    if q.answer_path.exists():
        print(f"conductor: {q.id} already has an answer file; not overwriting it", file=sys.stderr)
        return 1
    questions.write_answer(q, " ".join(args.text))
    if q.is_open:
        print(f"answered {q.id}; the executor gets it within a few seconds")
    else:
        print(f"{q.id} was already {q.result.get('outcome')}; the answer is logged as late and changes nothing")
    return 0


def _named(ids, ref: str) -> list[str]:
    """The ids `ref` names: `repo/NNN_name`, `repo/NNN`, `NNN_name` or `NNN`."""
    repo, slash, name = ref.rpartition("/")
    return [i for i in ids if (not slash or i.split("/", 1)[0] == repo)
            and items.number_matches(i.split("/", 1)[1], name)]


def cmd_tell(args) -> int:
    from .app import actions             # Qt-free: the app's signal writer
    cfg, log = _open(args.control)
    view = state.scan(cfg, log)
    hits = _named([i for i, rec in view.running.items() if rec.get("phase", "exec") == "exec"], args.item)
    if len(hits) != 1:
        what = "no running item" if not hits else f"{args.item!r} is ambiguous among"
        print(f"conductor: {what} {args.item!r}" if not hits else f"conductor: {what} {hits}", file=sys.stderr)
        return 1
    try:
        path = (actions.outline(cfg.control, hits[0], by="cli") if args.fn is cmd_outline
                else actions.tell(cfg.control, hits[0], " ".join(args.text), by="cli"))
    except ValueError as exc:
        print(f"conductor: {exc}", file=sys.stderr)
        return 1
    what = "the outline request" if args.fn is cmd_outline else "the message"
    print(f"wrote signals/{path.name}: the daemon logs `tell`, and the executor gets {what} "
          "after its next tool call (`delivered`)")
    return 0


def cmd_outline(args) -> int:
    return cmd_tell(args)


def cmd_amend(args) -> int:
    from .app import actions
    cfg, log = _open(args.control)
    view = state.scan(cfg, log)
    live = {*items.proposed(cfg), *view.running, *view.staged, *(it.id for q in view.queued.values() for it in q)}
    hits = sorted(set(_named(live, args.item)))
    if len(hits) != 1:
        done = _named(view.finishes, args.item)
        why = (f"{args.item!r} is ambiguous among {hits}" if hits else
               f"{done[0]} has finished; a correction to finished work is a new item" if done else
               f"no held, queued, staged or running item {args.item!r}")
        print(f"conductor: {why}", file=sys.stderr)
        return 1
    item_id = hits[0]
    if view.running.get(item_id, {}).get("phase", "exec") not in ("exec", "setup") or item_id in view.finishes:
        print(f"conductor: {item_id} has finished executing; a correction to finished work is a new item",
              file=sys.stderr)
        return 1
    text = " ".join(args.text)
    if len(args.text) == 1 and Path(args.text[0]).is_file():
        text = Path(args.text[0]).read_text(encoding="utf-8")
    try:
        path = actions.amend(cfg.control, item_id, text, by="cli", answers=args.answers)
    except ValueError as exc:
        print(f"conductor: {exc}", file=sys.stderr)
        return 1
    rec = view.running.get(item_id)
    setup = rec is not None and rec.get("phase") == "setup"     # not started yet: taken in when setup is done
    how = ("in the resume message when its setup finishes (the stage is kept)" if setup and rec.get("staged") else
           "in its prompt when its setup finishes" if setup else
           "after its next tool call" if rec is not None else
           "in the resume message (the stage is kept)" if item_id in view.staged else
           "in its prompt at launch, once it is approved" if item_id in items.proposed(cfg) else "in its prompt at launch")
    print(f"wrote {cfg.rel(path)}: the daemon logs `amended`, and the executor gets it {how}")
    return 0


def cmd_open(args) -> int:
    from .app import actions
    cfg, log = _open(args.control)
    view = state.scan(cfg, log)
    hits = _named(view.finishes, args.item)
    live = _named([*view.running, *view.staged], args.item)
    if live or len(hits) != 1:
        why = (f"{live[0]} is running or staged; resuming a live session would fork it" if live
               else f"no finished item {args.item!r}" if not hits else f"{args.item!r} is ambiguous among {hits}")
        print(f"conductor: {why}", file=sys.stderr)
        return 1
    sid = view.finishes[hits[0]].detail.get("session_id")
    if not sid:
        print(f"conductor: {hits[0]}'s finish event names no session", file=sys.stderr)
        return 1
    try:
        cwd, argv = actions.open_session(cfg, hits[0], sid, by="cli")
    except OSError as exc:
        print(f"conductor: {exc}", file=sys.stderr)
        return 1
    print(f"opened a console in {cwd}: {' '.join(argv)}")
    return 0


def cmd_run_target(args) -> int:
    """Start (or stop) a run target here and now, waiting until it is ready and opened;
    the same events as the `run:` signal, with `by: cli`. No daemon needed."""
    import time
    from .targets import Runner
    cfg, log = _open(args.control)
    runner = Runner(cfg, log)
    first = log.max_id()
    try:
        if args.stop:
            runner.stop(args.name, by="cli")
        else:
            runner.request(args.name, by="cli")
            while runner.pending:
                time.sleep(0.5)
                runner.poll()
    except ValueError as exc:
        print(f"conductor: {exc}", file=sys.stderr)
        return 1
    failed = False
    for ev in log.query(since_id=first):
        if ev.kind.startswith("run_") and ev.detail.get("target") == args.name:
            print(describe(ev))
            failed |= ev.kind == "run_failed"
    return 1 if failed else 0


def cmd_open_path(args) -> int:
    """One `open:` verb here and now, with the signal's checks and events (`by: cli`)."""
    cfg, log = _open(args.control)
    first = log.max_id()
    ok = desktop.Opener(cfg, log).open(args.verb, " ".join(args.target), by="cli")
    for ev in log.query(since_id=first):
        print(describe(ev))
    return 0 if ok else 1


def cmd_pick(args) -> int:
    """Open a picker. With the daemon running, a `pick:` signal (the daemon's server
    serves it); without one, serve it here until Ctrl+C, with the same events."""
    from . import picker, picks
    cfg = config_mod.load(_control(args.control))
    log = EventLog(cfg.events_db)

    def refuse(exc: ValueError) -> int:
        # Red like the signal's `invalid`, so the inbox and the app show it too (no toast:
        # only events the daemon appends raise one).
        log.append("pick_failed", manifest=args.ref, error=str(exc), by="cli")
        print(f"conductor: {exc}", file=sys.stderr)
        return 1

    try:
        try:
            manifest = picks.load_manifest(cfg, args.ref)
        except ValueError as exc:
            return refuse(exc)
        if state.daemon_info(cfg).alive and not args.until_saved:
            from .app import actions
            path = actions.write_signal(cfg.control, f"pick: {manifest.ref}", by="cli")
            print(f"wrote signals/{path.name}: the daemon opens the picker and logs pick_open")
            return 0
        log.on_append = lambda ev: print(f"{clock(ev.ts)} #{ev.id} {describe(ev)}")
        try:
            return picker.serve(cfg, log, manifest.ref, by="cli", until_saved=args.until_saved)
        except ValueError as exc:
            log.on_append = None
            return refuse(exc)
    finally:
        log.close()


def cmd_init(args) -> int:
    from .scaffold import InitError, init
    try:
        sha, notes = init(Path(args.folder), args.project, args.repo or [])
    except InitError as exc:
        print(f"conductor: {exc}", file=sys.stderr)
        return 1
    for note in notes:
        print(note)
    print(f"created {Path(args.folder).resolve()} ({sha[:10]}); start it with: conductor run {args.folder}")
    return 0


def cmd_rename_repo(args) -> int:
    from .rename import RenameError, rename
    try:
        lines = rename(_control(args.control), args.old, args.new, args.path)
    except RenameError as exc:
        print(f"conductor: {exc}", file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    print(f"{args.old} is now {args.new}; start the daemon when ready")
    return 0


def cmd_inbox(args) -> int:
    cfg, log = _open(args.control)
    sys.stdout.write(render(cfg, log, state.scan(cfg, log)))
    return 0


def cmd_checkpoint(args) -> int:
    from .app import actions
    cfg = config_mod.load(_control(args.control))
    path = actions.checkpoint(cfg.control, " ".join(args.label), by="cli")
    print(f"wrote signals/{path.name}: the daemon logs `checkpoint` (its event id is its number) "
          "and a warning for each report still unreviewed")
    return 0


def cmd_session(args) -> int:
    from .app import actions
    cfg = config_mod.load(_control(args.control))
    path = actions.session(cfg.control, " ".join(args.label) or "start", by="cli")
    print(f"wrote signals/{path.name}: the daemon logs a checkpoint, writes session.md and moves the read mark")
    return 0


def _since(log: EventLog, text: str) -> tuple[int | None, object]:
    """`parse_since`, plus `checkpoint` (the latest) and `checkpoint N`: from that
    checkpoint's own event on."""
    words = text.split()
    if words and words[0].lower() in ("checkpoint", "cp"):
        if len(words) == 1:
            if (cp := log.last("checkpoint")) is None:
                raise ValueError("no checkpoint yet")
            return cp.id - 1, None
        return int(words[1].lstrip("#")) - 1, None
    return parse_since(text)


def cmd_events(args) -> int:
    cfg, log = _open(args.control)
    try:
        since_id, since_ts = _since(log, args.since) if args.since else (None, None)
    except ValueError as exc:
        print(f"conductor: --since {args.since!r}: {exc}", file=sys.stderr)
        return 1
    for ev in log.query(since_id=since_id, since_ts=since_ts, item=args.item,
                        kinds=args.kind or None, repo=args.repo):
        paths = f"  [{', '.join(ev.paths)}]" if ev.paths and args.paths else ""
        print(f"#{ev.id:<5} {clock(ev.ts):>14}  {ev.kind:<14} {describe(ev)}{paths}")
    return 0


def stats_config(arg: str | None) -> config_mod.Config:
    """A project by name (`aicomplete`: one the app remembers, else a `*-control` beside this
    checkout) or by control folder; none: $CONDUCTOR_CONTROL or the current folder."""
    if arg and not (Path(arg) / config_mod.CONFIG_NAME).is_file():
        from . import planner_read
        cfgs, _ = planner_read.configs([])
        if cfg := planner_read.find_project(cfgs, arg):
            return cfg
        raise config_mod.ConfigError(planner_read.unknown(arg, cfgs))
    return config_mod.load(_control(arg))


def cmd_stats(args) -> int:
    from . import stats
    cfg = stats_config(args.project)
    log = EventLog(cfg.events_db)
    try:
        print(stats.report(log, cfg.project, args.weeks))
    finally:
        log.close()
    return 0


def cmd_remote(args) -> int:
    """`remote test`: the built-in worker test (docs/remote-status.md, *Worker test*)."""
    try:
        from .remote import selftest
    except ImportError:
        print("conductor: remote workers are not installed", file=sys.stderr)
        return 2
    return selftest.run(_control(args.control))


def cmd_prune(args) -> int:
    """`prune`: the daemon's hourly disk sweep, now (docs/retention.md)."""
    from . import disk
    cfg, log = _open(args.control)
    live = {f"{p.parent.name}/{p.stem}" for p in cfg.path("running").glob("*/*.md")}
    try:
        for line in disk.lines(disk.sweep(cfg, log, live, args.dry_run), args.dry_run):
            print(line)
    finally:
        log.close()
    return 0


def cmd_app(args) -> int:
    from .app import main as app_main     # PySide6 is imported only here
    folders = [_control(f) for f in args.folders]
    if not folders:
        # The usual default, but the current folder only when it is a control folder:
        # the app opens on its remembered projects either way.
        default = _control(None)
        if os.environ.get("CONDUCTOR_CONTROL") or (default / config_mod.CONFIG_NAME).is_file():
            folders = [default]
    return app_main([str(f) for f in folders])


def cmd_autostart(args) -> int:
    from . import autostart
    try:
        print(autostart.status() if args.state == "status" else autostart.set_on(args.state == "on"))
    except OSError as exc:
        print(f"conductor: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_mcp(args) -> int:
    if args.selftest:
        from .mcp_launcher import selftest
        sys.stdout.reconfigure(encoding="utf-8")
        return selftest(Path(args.control[0]) if args.control else None)
    if args.worker:
        from .planner_mcp import main as mcp_main
        return mcp_main(args.control)
    from .mcp_launcher import main as launcher_main
    return launcher_main(args.control)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # Redirected output on Windows defaults to the ANSI code page; under pythonw
        # there is no stream at all.
        if stream is not None:
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="conductor")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn, help_ in (("run", cmd_run, "run the daemon in the foreground"),
                            ("status", cmd_status, "queues, running items, holds"),
                            ("inbox", cmd_inbox, "print the inbox (does not move the read mark)"),
                            ("events", cmd_events, "query the event log")):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("control", nargs="?", help="control folder (default: $CONDUCTOR_CONTROL or .)")
        sp.set_defaults(fn=fn)
        if name == "run":
            sp.add_argument("--after", type=int, metavar="PID", help="wait (up to 60s) for this process to exit "
                                                                    "first: a daemon restarting itself")
            sp.add_argument("--detach", action="store_true", help="start it detached, as the app's Start daemon "
                                                                  "does, and return once it is up")
        if name == "events":
            sp.add_argument("--since", help="#id, 30m / 2h / 1d, 5:25pm, an ISO time, "
                                            "'checkpoint' (the latest) or 'checkpoint N'")
            sp.add_argument("--item", help="sandbox/001_x, 001_x or 001")
            sp.add_argument("--repo")
            sp.add_argument("--kind", action="append", help="repeatable")
            sp.add_argument("--paths", action="store_true", help="show the paths each event names")
    sp = sub.add_parser("questions", help="list open asks")
    sp.add_argument("control", nargs="?", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.add_argument("--all", action="store_true", help="include resolved questions")
    sp.set_defaults(fn=cmd_questions)
    sp = sub.add_parser("audits", help="audit notes per repo not yet used by a cleanup")
    sp.add_argument("control", nargs="?", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.add_argument("--all", action="store_true", help="include notes already used or claimed")
    sp.set_defaults(fn=cmd_audits)
    sp = sub.add_parser("answer", help="answer a question (writes its answer file)")
    sp.add_argument("id", help="question id, e.g. sandbox__001_x__1 or 001__1")
    sp.add_argument("text", nargs="+", help="the answer")
    sp.add_argument("--control", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.set_defaults(fn=cmd_answer)
    sp = sub.add_parser("tell", help="send a message to a running executor")
    sp.add_argument("item", help="sandbox/001_x, 001_x or 001")
    sp.add_argument("text", nargs="+", help="the message")
    sp.add_argument("--control", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.set_defaults(fn=cmd_tell)
    sp = sub.add_parser("outline", help="ask a running executor for an updated outline (sections and finish times)")
    sp.add_argument("item", help="sandbox/001_x, 001_x or 001")
    sp.add_argument("--control", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.set_defaults(fn=cmd_outline)
    sp = sub.add_parser("amend", help="add to a held, queued, staged or running item's instructions")
    sp.add_argument("item", help="sandbox/001_x, 001_x or 001")
    sp.add_argument("text", nargs="+", help="the amendment, or the path of a file holding it")
    sp.add_argument("--answers", help="the staging questions it answers: numbers (`2,3`) or `all`; only those close")
    sp.add_argument("--control", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.set_defaults(fn=cmd_amend)
    sp = sub.add_parser("checkpoint", help="start a new checkpoint (a session boundary) via a signal")
    sp.add_argument("label", nargs="*", help="e.g. session start")
    sp.add_argument("--control", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.set_defaults(fn=cmd_checkpoint)
    sp = sub.add_parser("session", help="start a planner session: a checkpoint, the session.md digest, read mark moved")
    sp.add_argument("label", nargs="*", help="default: start")
    sp.add_argument("--control", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.set_defaults(fn=cmd_session)
    sp = sub.add_parser("stats", help="a scoreboard from the event log: items per week and model, spend by kind, "
                                      "corrections, planner writes per session (docs/stats.md)")
    sp.add_argument("project", nargs="?", help="a project name or control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.add_argument("--weeks", type=int, default=4, help="weeks shown, this one included (default 4)")
    sp.set_defaults(fn=cmd_stats)
    sp = sub.add_parser("open", help="open a finished item's session in a new console (claude --resume)")
    sp.add_argument("item", help="sandbox/001_x, 001_x or 001")
    sp.add_argument("--control", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.set_defaults(fn=cmd_open)
    sp = sub.add_parser("run-target", help="start a [run.<name>] target if needed and open its URL")
    sp.add_argument("name")
    sp.add_argument("--stop", action="store_true", help="stop it instead")
    sp.add_argument("--control", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.set_defaults(fn=cmd_run_target)
    sp = sub.add_parser("open-path", help="open a folder, file or URL on the desktop (the `open:` verbs and checks)")
    sp.add_argument("verb", choices=desktop.VERBS)
    sp.add_argument("target", nargs="+", help="a path inside the project's folders, or a URL")
    sp.add_argument("--control", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.set_defaults(fn=cmd_open_path)
    sp = sub.add_parser("pick", help="open a picker manifest in the browser (via the daemon, or served here)")
    sp.add_argument("ref", help="<repo>/<manifest path>")
    sp.add_argument("--control", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.add_argument("--until-saved", action="store_true", help=argparse.SUPPRESS)
    sp.set_defaults(fn=cmd_pick)
    sp = sub.add_parser("init", help="create a new control folder and commit it")
    sp.add_argument("folder")
    sp.add_argument("--project", required=True)
    sp.add_argument("--repo", action="append", metavar="NAME=PATH", help="repeatable")
    sp.set_defaults(fn=cmd_init)
    sp = sub.add_parser("rename-repo", help="rename a repo key everywhere (daemon stopped), optionally moving its checkout")
    sp.add_argument("old")
    sp.add_argument("new")
    sp.add_argument("--path", help="the checkout's new folder; moved there if it is still at the old one")
    sp.add_argument("--control", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.set_defaults(fn=cmd_rename_repo)
    sp = sub.add_parser("remote", help="remote workers: `test` runs the built-in worker test on the broker")
    sp.add_argument("action", choices=["test"])
    sp.add_argument("control", nargs="?", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.set_defaults(fn=cmd_remote)
    sp = sub.add_parser("prune", help="remove reviewed kept worktrees' build output, week-old items' transcripts and "
                                      "old farm jobs, bundles, trees now (the daemon does it hourly)")
    sp.add_argument("control", nargs="?", help="control folder (default: $CONDUCTOR_CONTROL or .)")
    sp.add_argument("--dry-run", action="store_true", help="say what would go; remove nothing")
    sp.set_defaults(fn=cmd_prune)
    sp = sub.add_parser("app",help="the desktop app (tray icon, one tab per control folder)")
    sp.add_argument("folders", nargs="*", help="control folders to show (added to the remembered list)")
    sp.set_defaults(fn=cmd_app)
    sp = sub.add_parser("autostart", help="start the app at Windows logon; it restarts daemons a sign-out killed")
    sp.add_argument("state", choices=["on", "off", "status"], nargs="?", default="status")
    sp.set_defaults(fn=cmd_autostart)
    sp = sub.add_parser("mcp", help="the planner's stdio MCP server: status, reads and every planner write (docs/mcp.md)")
    sp.add_argument("--control", action="append", help="a control folder (repeatable; default: the app's projects)")
    sp.add_argument("--worker", action="store_true", help="the server itself (the launcher runs it fresh per code change)")
    sp.add_argument("--selftest", action="store_true",
                    help="call every tool through the launcher against the sandbox (or --control), a line each")
    sp.set_defaults(fn=cmd_mcp)
    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except config_mod.ConfigError as exc:
        print(f"conductor: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
