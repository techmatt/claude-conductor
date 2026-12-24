"""The daemon's signal files: parsing and the verbs (reorder's rename journal: `daemon_reorder`)."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path

from typing import TYPE_CHECKING

from . import audits, daemon_api, desktop, executor, items, models, parked, picks, procs, questions, stale, state, talk
from .daemon_push import CONTROL
from . import review as review_mod
from . import session as session_mod
from .events import Event, live_invalids
from .util import clock, read_text, retry_io, write_text

if TYPE_CHECKING:
    from .daemon import Run


SIGNAL_SETTLE_SECONDS = 1.0     # a signal or amend file younger than this may still be being written
# The planner's bridge writes a signal whole in one call, so a `planner-*` signal is taken once
# it reads and is this old: its receipt lands as fast as a request's (docs/receipts.md).
PLANNER_SIGNAL_SETTLE_SECONDS = 0.25


def signal_settle(name: str) -> float:
    return PLANNER_SIGNAL_SETTLE_SECONDS if name.startswith("planner-") else SIGNAL_SETTLE_SECONDS
AUDIT_LATE = "From conductor: this item now keeps audit notes, for the rest of its run.\n\n"   # `audit:`


# The accepted form of each verb, ending a refusal that doesn't already name one, so a
# retry is one step and never a guess.
ITEM = "<repo>/<NNN_name>"
FORMS = {
    "read": "`read: <event id>`, `read: latest` or `read: all`",
    "clear": "`clear: <repo>`",
    "land": f"`land: {ITEM}` (a finished red item)",
    "retry": f"`retry: {ITEM}` or `retry: {ITEM} model: opus|fable` (a finished red item)",
    "approve": "`approve: <NNN>` (a file in proposed/)",
    "cancel": f"`cancel: {ITEM}` (a queued or proposed item)",
    "reorder": "`reorder: <repo|proposed> <item> <item> ...`",
    "review": f"`review: all`, `review: next` or `review: {ITEM}` (a finished item)",
    "reviewed": f"`reviewed: {ITEM}[, ...]` (finished items)",
    "session_opened": f"`session_opened: {ITEM}` (a finished item)",
    "tell": f"`tell: {ITEM} <message>` (a running item)",
    "outline": f"`outline: {ITEM}` (a running item)",
    "audit": f"`audit: {ITEM}` (a running item)",
    "extend": f"`extend: {ITEM} <hours>` (a running item with `max_hours`; the hours replace its limit)",
    "audit_used": f"`audit_used: {ITEM}[, ...]` or `audit_used: <repo>/all`",
    "checkpoint": "`checkpoint: <label>`",
    "session": "`session: <label>`",
    "exception": "`exception: <Matt's words>` (only on Matt's explicit word in the chat's latest message)",
    "run": "`run: <target>` or `run: <target> stop`",
    "tool": "`tool: <name>` or `tool: <name> stop`",
    "pick": "`pick: <repo>/<manifest path>`",
    "retire": "`retire: <picker name>`",
    "open": "`open: folder|reveal|file|text <path>` or `open: url <URL>` (a local page with a query: "
            "`open: file <path>?<query>`)",
    "notify": "`notify: <text>`",
    "stop": "`stop: daemon`",
    "restart": "`restart: daemon`",
    "watch": "`watch: now`",
    "push": "`push: <repo>` or `push: control`",
    "model": "`model: opus|fable`",
    "ack": "`ack: invalid` or `ack: invalid #<event> ...`",
    "pause": "`pause: <repo>`",
    "resume": "`resume: <repo>`",
    "park": "`park: <repo> <line>`, `park: <repo> remove <piece>` or `park: <repo> replace <piece> => <new line>`",
}


def extend_parts(value: str) -> tuple[str, float] | None:
    """`extend:`'s (item ref, hours), `24` or `24h`; None when it isn't that."""
    parts = value.split()
    try:
        hours = float(parts[1].lower().removesuffix("h")) if len(parts) == 2 else 0.0
    except ValueError:
        return None
    return (parts[0], hours) if 0 < hours < 1000 else None


def with_form(key: str | None, error: str) -> str:
    """`error`, ending with the form conductor would accept: `key`'s, or for an unknown key
    the nearest known ones."""
    if "; use `" in error or "; use one of" in error:
        return error
    if key in FORMS:
        return f"{error}; use {FORMS[key]}"
    near = difflib.get_close_matches(key or "", list(FORMS), n=2, cutoff=0.5)
    return f"{error}; use " + (" or ".join(FORMS[k] for k in near) if near else
                               "one of the known keys (docs/signals.md): " + ", ".join(FORMS))


def _strip_comment(value: str) -> str:
    """`42   # note` → `42`; `#42` stays (a `#` only starts a comment after whitespace)."""
    return re.split(r"\s+#", value.strip(), maxsplit=1)[0].strip()


def _signal_by(text: str) -> str | None:
    """The `by:` of a signal file (the first one), so even an invalid file is attributed."""
    for ln in text.splitlines():
        key, sep, value = ln.strip().partition(":")
        if sep and key.strip().lower() == "by" and _strip_comment(value):
            return _strip_comment(value)
    return None


def review_paths(cfg, item_id: str) -> dict[str, Path]:
    """What a review covers: the report and the audit notes beside it."""
    from .executor import RunPaths
    p = RunPaths.for_name(cfg, *item_id.split("/", 1))
    return {"report": p.report, "audit": p.audit}


def report_hashes(cfg, item_id: str) -> dict[str, str | None]:
    """{"report": sha256 or None, "audit": ...}: None for a file that does not exist. A file
    that exists but can't be read raises OSError: unreadable is not the same as gone."""
    out: dict[str, str | None] = {}
    for k, p in review_paths(cfg, item_id).items():
        try:
            out[k] = hashlib.sha256(p.read_bytes()).hexdigest()
        except FileNotFoundError:
            out[k] = None
    return out


def _stat(path: Path) -> tuple | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


class SignalsMixin:
    def process_signals(self) -> None:
        sdir = self.cfg.path("signals")
        if not sdir.is_dir():
            return
        for f in sorted(p for p in sdir.iterdir() if p.is_file()):
            if f.suffix in (".bad", ".tmp") or time.time() - f.stat().st_mtime < signal_settle(f.name):
                continue
            try:
                f.read_bytes()                          # its writer still holds it: a later tick
            except OSError:
                continue
            rel = f"signals/{f.name}"
            by, applied, key = None, [], None
            with self._receipt(rel, always=True):       # every event its lines log, or why it was refused
                try:
                    text = read_text(f)
                    by = _signal_by(text)
                    lines = self._parse_signal(text)    # every line checked before any applies
                    with self._attributed(by):
                        for key, value in lines:
                            # Journalled before each line: a crash from here until the file
                            # is gone must never apply its lines a second time.
                            write_text(self._signal_journal, json.dumps({"rel": rel, "applied": applied}))
                            self._apply_signal(key, value, rel)
                            applied.append(f"{key}: {value}")
                    retry_io(f.unlink)
                except (ValueError, UnicodeDecodeError, OSError) as exc:
                    # a verb's refusal ends with its accepted form (the parse adds its own)
                    error = with_form(key, str(exc)) if key and isinstance(exc, ValueError) else str(exc)
                    with self._attributed(by):
                        extra = {"applied": applied} if applied else {}
                        self.log.append("invalid", paths=[rel], path=rel, error=error, **extra)
                    try:
                        os.replace(f, f.with_name(f.name + ".bad"))
                    except OSError:
                        pass
            self._signal_journal.unlink(missing_ok=True)

    @property
    def _signal_journal(self) -> Path:
        return self.cfg.state_dir / "signal.json"

    def _recover_signal(self) -> None:
        """A signal file the daemon was applying when it died: some of its lines may
        have applied, so it is set aside as `.bad` (never applied again)."""
        if not self._signal_journal.is_file():
            return
        try:
            j = json.loads(self._signal_journal.read_text(encoding="utf-8"))
            sig = self.cfg.path(*j["rel"].split("/"))
            if sig.is_file():
                os.replace(sig, sig.with_name(sig.name + ".bad"))
                self.log.append("warning", paths=[j["rel"]], applied=j.get("applied", []),
                                note=f"{j['rel']} was interrupted part-way by a crash; set aside as .bad. Lines "
                                     f"applied before the line that was running: {j.get('applied') or 'none'}; "
                                     "that line and the ones after it may not have applied")
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self.log.append("warning", note=f"could not read {self.cfg.rel(self._signal_journal)}: {exc!r}")
        self._signal_journal.unlink(missing_ok=True)

    @contextmanager
    def _attributed(self, by: str | None):
        """Every event appended inside carries `detail.by` (side effects included)."""
        if not by:
            yield
            return
        plain = self.log.append

        def append(kind, item=None, repo=None, paths=(), **detail):
            detail.setdefault("by", by)
            return plain(kind, item, repo, paths, **detail)

        self.log.append, self._by = append, by
        try:
            yield
        finally:
            del self.log.append         # back to the class method
            self._by = None

    def _parse_signal(self, text: str) -> list[tuple[str, str]]:
        """`_parse_lines`, a refusal ending with the failing key's accepted form."""
        self._line_key = None
        try:
            return self._parse_lines(text)
        except ValueError as exc:
            raise ValueError(with_form(self._line_key, str(exc))) from None

    def _parse_lines(self, text: str) -> list[tuple[str, str]]:
        """`key: value` lines (blank lines, `#` lines and trailing ` # comments` ignored),
        syntax-checked as a whole; `by:` is taken out. What a verb acts on is checked when
        it applies."""
        out: list[tuple[str, str]] = []
        for n, ln in enumerate(text.splitlines(), 1):
            s = ln.strip()
            if not s or s.startswith("#"):
                continue
            key, sep, value = s.partition(":")
            key = key.strip().lower()
            # A message is free text: a ` # ` in it is part of it, not a comment.
            # So is `ack:`'s, whose `#<event>` ids would otherwise read as one.
            value = (value.strip() if key in ("tell", "checkpoint", "session", "notify", "ack", "park", "exception")
                     else _strip_comment(value))
            if not sep or not key:
                raise ValueError(f"line {n}: expected `key: value`, got {s!r}; use `<key>: <value>`, one per line")
            self._line_key = key
            if key == "by":
                continue
            if key == "read":
                if value.lower() not in ("latest", "all") and not value.lstrip("#").isdigit():
                    raise ValueError(f"line {n}: read: expects an event id or `latest`, got {value!r}")
            elif key in ("clear", "push", "pause", "resume"):
                if value not in self.cfg.repos and not (key == "push" and value == "control"):
                    raise ValueError(f"line {n}: {key}: {value!r} is not a repo")
            elif key in ("retry", "park"):
                try:
                    repo = (daemon_api.retry_parts if key == "retry" else parked.signal_parts)(value)[0]
                except ValueError as exc:
                    raise ValueError(f"line {n}: {exc}, got {value!r}") from None
                if key == "park" and repo not in self.cfg.repos:
                    raise ValueError(f"line {n}: park: {repo!r} is not a repo")
            elif key in ("approve", "cancel", "outline", "review", "session_opened", "audit", "land"):
                if not value or len(value.split()) != 1:
                    raise ValueError(f"line {n}: {key}: expects one item, got {value!r}")
            elif key == "reviewed":
                if not all(len(ref.split()) == 1 for ref in value.split(",")):
                    raise ValueError(f"line {n}: reviewed: expects `<item>[, <item> ...]`, got {value!r}")
            elif key == "audit_used":
                if not all(len(ref.split()) == 1 for ref in value.split(",")):
                    raise ValueError(f"line {n}: audit_used: expects `<repo>/<NNN_name>[, ...]` or `<repo>/all`, "
                                     f"got {value!r}")
            elif key == "reorder":
                parts = value.split()
                if len(parts) < 2 or (parts[0] != "proposed" and parts[0] not in self.cfg.repos):
                    raise ValueError(f"line {n}: reorder: expects `<repo|proposed> <item> <item> ...`, got {value!r}")
            elif key == "extend":
                if extend_parts(value) is None:
                    raise ValueError(f"line {n}: extend: expects `<item> <hours>`, hours a number over 0, got {value!r}")
            elif key == "tell":
                if len(value.split(None, 1)) != 2:
                    raise ValueError(f"line {n}: tell: expects `<item> <message>`, got {value!r}")
            elif key == "run":
                parts = value.split()
                if not 1 <= len(parts) <= 2 or (len(parts) == 2 and parts[1].lower() != "stop"):
                    raise ValueError(f"line {n}: run: expects `<target>` or `<target> stop`, got {value!r}")
            elif key == "tool":
                parts = value.split()
                if not 1 <= len(parts) <= 2 or (len(parts) == 2 and parts[1].lower() != "stop"):
                    raise ValueError(f"line {n}: tool: expects `<name>` or `<name> stop`, got {value!r}")
            elif key in ("checkpoint", "session"):
                pass                                  # any label, or none
            elif key == "pick":
                repo, sep, path = value.partition("/")
                if len(value.split()) != 1 or not sep or not path or repo not in self.cfg.repos:
                    raise ValueError(f"line {n}: pick: expects `<repo>/<manifest path>`, got {value!r}")
            elif key == "retire":
                if not picks.NAME_RE.fullmatch(value):
                    raise ValueError(f"line {n}: retire: expects a picker's name, got {value!r}")
            elif key == "open":
                if len(value.split(None, 1)) != 2 or value.split()[0].lower() not in desktop.VERBS:
                    raise ValueError(f"line {n}: open: expects `<{'|'.join(desktop.VERBS)}> <path or URL>`, "
                                     f"got {value!r}")
            elif key == "exception":
                if not stale.parts(value)[1]:
                    raise ValueError(f"line {n}: exception: expects Matt's words")
            elif key == "notify":
                if not value:
                    raise ValueError(f"line {n}: notify: expects a line of text")
            elif key in ("stop", "restart"):
                if value.lower() != "daemon":
                    raise ValueError(f"line {n}: {key}: only `{key}: daemon` is known, got {value!r}")
            elif key == "watch":
                if value.lower() != "now":
                    raise ValueError(f"line {n}: watch: only `watch: now` is known, got {value!r}")
            elif key == "ack":
                what, *ids = value.split() or [""]
                if what.lower() != "invalid" or not all(i.lstrip("#").isdigit() for i in ids):
                    raise ValueError(f"line {n}: ack: expects `invalid` or `invalid #<event> ...`, got {value!r}")
            elif key == "model":
                value = value.lower()
                if value not in models.MODELS:
                    raise ValueError(f"line {n}: model: expects {' or '.join(f'`{m}`' for m in models.MODELS)}, "
                                     f"got {value!r}")
            else:
                raise ValueError(f"line {n}: unknown signal key {key!r}")
            out.append((key, value))
        if not out:
            raise ValueError("empty signal; use one `<key>: <value>` line or more")
        return out

    def _apply_signal(self, key: str, value: str, rel: str) -> None:
        """One verb. Each checks everything it needs before it changes anything."""
        if key == "read":
            top = self.log.max_id()
            through = top if value.lower() in ("latest", "all") else int(value.lstrip("#"))
            through = max(min(through, top), self.log.read_mark())
            self.log.append("read", paths=[rel], through=through)
        elif key == "clear":
            self.log.append("clear", repo=value, paths=[rel])
        elif key == "pause":
            self._pause(value, rel)                     # daemon_messages
        elif key == "resume":
            self._resume(value, rel)
        elif key == "push":
            # its `push` or `push_failed` follows (daemon_push); `control` is the control folder
            self.want_push(CONTROL if value == "control" and value not in self.cfg.repos else value, "signal")
        elif key == "approve":
            self._approve(value, rel)
        elif key == "cancel":
            self._cancel(value, rel)
        elif key == "reviewed":
            self._reviewed(value, rel)
        elif key == "session_opened":
            self._session_opened(value, rel)
        elif key == "review":
            self._review(value, rel)
        elif key == "tell":
            self._tell(value, rel)
        elif key == "outline":
            self._tell(f"{value} {talk.OUTLINE_REQUEST}", rel, outline_request=True)
        elif key == "land":
            self._land(value, rel)                      # daemon_merge
        elif key == "retry":
            self._retry(*daemon_api.retry_parts(value), rel)
        elif key == "park":
            self._park(*parked.signal_parts(value), rel)
        elif key == "audit":
            self._audit(value, rel)
        elif key == "extend":
            self._extend(*extend_parts(value), rel)          # daemon_messages
        elif key == "audit_used":
            self._audit_used(value, rel)
        elif key == "checkpoint":
            self._checkpoint(value, rel)
        elif key == "session":
            self._session(value, rel)
        elif key == "exception":
            self._exception(value, rel)
        elif key == "run":
            name, *stop = value.split()
            (self.runner.stop if stop else self.runner.request)(name, self._by)
        elif key == "tool":
            name, *stop = value.split()
            (self.tools.stop if stop else self.tools.request)(name, self._by)
        elif key == "reorder":
            where, *refs = value.split()
            self._reorder(where, refs, rel)
        elif key == "pick":
            self.picker.open(value, self._by, rel)
        elif key == "retire":
            if value in picks.retired(self.log):
                self._noop(f"picker {value} is already retired; nothing changed")
                return
            if (ref := picks.known(self.cfg, self.log).get(value)) is None:
                raise ValueError(f"retire: no picker named {value!r}")
            self._retire_picker(value, ref, [rel], by=self._by or "unknown")
        elif key == "open":
            # A refusal is an `open_refused` event, not a rejected file: later lines still apply.
            verb, target = value.split(None, 1)
            self.opener.open(verb.lower(), target, self._by, rel)
        elif key == "notify":
            self.log.append("notify", paths=[rel], text=value, by=self._by or "unknown")
        elif key == "stop":
            self.stop_requested = {"paths": [rel], **({"by": self._by} if self._by else {})}
        elif key == "restart":
            self.ask_restart(rel, self._by)             # daemon_restart: taken at the next safe point
        elif key == "watch":
            # Asked for: the planner rule and memory don't hold it back (daemon_watch).
            if why := self._launch_watch(f"asked for by {self._by or 'unknown'} (`watch: now`)", [], force=True):
                raise ValueError(f"watch: {why}")
        elif key == "ack":
            self._ack([int(i.lstrip("#")) for i in value.split()[1:]], rel)
        elif key == "model":
            # Machine-wide (models.py): every project's next new session, nothing running.
            if models.current() == value:
                self._noop(f"model is already {models.describe(value)}; nothing changed")
                return
            was = models.set_model(value, self._by or "unknown")
            self.log.append("model", paths=[rel], model=value, model_id=models.MODELS[value], was=was,
                            by=self._by or "unknown")

    def _park(self, repo: str, op: str, piece: str, new: str | None, rel: str) -> None:
        """`park:`: add a line, or remove / replace the one waiting line holding `piece`;
        its `parked_edit` event lists what waits after."""
        try:
            was, line, after = parked.apply(self.cfg.control, repo, op, piece, new)
        except parked.Unmatched as exc:
            raise ValueError(f"park: {exc}") from None
        self.log.append("parked_edit", repo=repo, paths=[rel], op=op, was=was, line=line,
                        waiting=[e.text for e in after], by=self._by or "unknown")

    def _one(self, found: list[Path], verb: str, ref: str, where: str) -> Path:
        if not found:
            raise ValueError(f"{verb}: no item {ref!r} in {where}")
        if len(found) > 1:
            raise ValueError(f"{verb}: {ref!r} is ambiguous in {where}: {[p.stem for p in found]}")
        return found[0]

    def _running_file(self, repo: str, ref: str) -> Path | None:
        """`running/<repo>/NNN_name.md` named by `ref` while its run record exists."""
        for p in items.find(self.cfg.path("running", repo), ref):
            if p.with_name(p.stem + ".run.json").exists():
                return p
        return None

    def _approve(self, ref: str, rel: str) -> None:
        src = self._one(items.find(self.cfg.path("proposed"), ref), "approve", ref, "proposed/")
        repo = items.front_repo(src)
        if repo not in self.cfg.repos:
            raise ValueError(f"approve: {src.name}: `repo: {repo}` is not a configured repo")
        item = items.parse(src, repo)
        if item.errors:
            raise ValueError(f"approve: {src.name}: {'; '.join(item.errors)}")
        dest = self.cfg.path("queue", repo, src.name)
        if dest.exists() or item.id in state.scan(self.cfg, self.log).known():
            raise ValueError(f"approve: {item.id} already exists (queued, running or done); "
                             "give the proposal a new number")
        dest.parent.mkdir(parents=True, exist_ok=True)
        retry_io(os.rename, src, dest)     # refuses to overwrite on Windows; checked above anyway
        self._forget(item.id)
        self.log.append("approve", item=item.id, repo=repo, paths=[rel, self.cfg.rel(dest)],
                        **{"from": f"proposed/{src.name}"})

    def _cancel(self, ref: str, rel: str) -> None:
        prefix, slash, name_ref = ref.rpartition("/")
        if not slash or prefix == "proposed":
            found = items.find(self.cfg.path("proposed"), name_ref)
            if found or prefix == "proposed":
                src = self._one(found, "cancel", name_ref, "proposed/")
                repo = items.front_repo(src)
                self._cancel_file(src, "proposed", f"proposed/{src.stem}",
                                  repo if repo in self.cfg.repos else "proposed", rel)
                return
        if slash and prefix not in self.cfg.repos:
            raise ValueError(f"cancel: {prefix!r} is not a repo")
        repos = [prefix] if slash else list(self.cfg.repos)
        hits = [(r, p) for r in repos for p in items.find(self.cfg.path("queue", r), name_ref)]
        if not hits:
            for r in repos:
                if p := self._running_file(r, name_ref):
                    raise ValueError(f"cancel: {r}/{p.stem} is running; cancel never kills an executor")
            raise ValueError(f"cancel: no queued or proposed item {ref!r}")
        if len(hits) > 1:
            raise ValueError(f"cancel: {ref!r} is ambiguous: {[f'{r}/{p.stem}' for r, p in hits]}")
        repo, src = hits[0]
        item_id = f"{repo}/{src.stem}"
        view = state.scan(self.cfg, self.log)
        known = view.known()
        deps = [i.id for q in view.queued.values() for i in q if i.id != item_id
                and any(items.resolve_ref(r, i.repo, known) == item_id for r in i.depends_on)]
        warning = {"warning": f"{', '.join(deps)} depend{'s' if len(deps) == 1 else ''} on it: each now holds "
                              f"by itself (its repo runs on) until {src.stem} is requeued or it is cancelled"} if deps else {}
        self._drop_stage(repo, src.stem, "the item was cancelled")
        self._cancel_file(src, "queue", item_id, repo, rel, dependents=deps, **warning)
        self._forget(item_id)

    def _finished_item(self, verb: str, ref: str) -> tuple[str, state.View]:
        """The one finished item `ref` names (`<repo>/<NNN_name>`, `NNN`, ...), and the view."""
        prefix, slash, name_ref = ref.rpartition("/")
        if slash and prefix not in self.cfg.repos:
            raise ValueError(f"{verb}: {prefix!r} is not a repo")
        view = state.scan(self.cfg, self.log)
        repos = [prefix] if slash else list(self.cfg.repos)
        def named(ids) -> list[str]:
            return [i for i in ids if i.split("/", 1)[0] in repos and items.number_matches(i.split("/", 1)[1], name_ref)]

        hits = named(view.finishes)
        if not hits:
            if live := named([it.id for q in view.queued.values() for it in q] + list(view.running)):
                raise ValueError(f"{verb}: {live[0]} has not finished; only a finished item's report "
                                 "can be reviewed")
            raise ValueError(f"{verb}: no finished item {ref!r}")
        if len(hits) > 1:
            raise ValueError(f"{verb}: {ref!r} is ambiguous: {sorted(hits)}")
        return hits[0], view

    def _reviewed(self, value: str, rel: str) -> None:
        """Mark finished items' reports reviewed (`reviewed: <item>[, <item> ...]`): every
        ref is resolved first, so one that names no finished item refuses the line and marks
        none. Reviewed state is the event log's: an item is reviewed once a `reviewed` event
        names it, until its report changes (`report_changed`); the event keeps the hashes
        the change is checked against. Each item's still-open questions close with it, settled
        by review on their defaults: one `question_closed` line each in the receipt, and
        the `reviewed` event's `questions_closed` ([] says none)."""
        found = [self._finished_item("reviewed", ref.strip()) for ref in value.split(",") if ref.strip()]
        view = found[-1][1]
        qs = questions.scan(self.cfg.control)
        done = questions.item_done(qs, view.finishes)
        closing = []
        for item_id in dict.fromkeys(i for i, _ in found):
            if view.reviewed(item_id):
                prior = view.reviews.get(item_id)
                when = f"#{prior.id}, {clock(prior.ts)}" if prior else "a watch's report needs no review"
                self._noop(f"{item_id} was already reviewed ({when}); nothing changed")     # no warning
                continue
            fin = view.finishes[item_id]
            mine = [q for q in qs if q.item == item_id and q.id in done and not q.answer_path.exists()
                    and item_id not in view.running]
            closing += mine
            self.log.append("reviewed", item=item_id, paths=[rel, *fin.paths[:1]], finish=fin.id,
                            status=fin.detail.get("status"), by=self._by or "unknown",
                            hashes=retry_io(report_hashes, self.cfg, item_id),
                            questions_closed=[q.id for q in mine])
        if [q for q in closing if questions.close_by_review(q)]:
            self.process_questions()            # their `question_closed` events, inside this receipt

    def close_reviewed_questions(self, view: state.View) -> None:
        """Every tick: an open question of a finished item already reviewed closes as settled
        by review (any a `reviewed:` missed)."""
        if [q for q in questions.settled_by_review(self.cfg.control, view) if questions.close_by_review(q)]:
            self.process_questions()

    def check_reviewed_reports(self, view: state.View) -> None:
        """Log `report_changed` when a reviewed report or its audit notes no longer match the
        hashes its `reviewed` (or last `report_changed`) recorded: by hand, after review (a
        session resumed through Terminal can write to it). Files are hashed only when their
        size or mtime moved, so the daemon's scan stays cheap; the first call (at start) hashes all."""
        for item_id, rev in view.reviews.items():
            chg = view.changed.get(item_id)
            base = chg if chg is not None and chg.id > rev.id else rev
            if not isinstance(base.detail.get("hashes"), dict):
                continue                    # reviewed before hashes were recorded
            paths = review_paths(self.cfg, item_id)
            key = tuple(_stat(p) for p in paths.values())
            if self.report_stats.get(item_id) == key:
                continue
            try:
                now_hashes = retry_io(report_hashes, self.cfg, item_id)
            except OSError:
                continue                    # held or mid-save: never a change; looked at again next scan
            self.report_stats[item_id] = key
            if now_hashes == base.detail["hashes"]:
                continue
            landed = self.log.last("land", item=item_id)    # conductor's own stamp after a `land:`
            if landed and landed.id > base.id and landed.detail.get("hashes") == now_hashes:
                continue
            # What differs from the review, not just from the last change: the flag names it all.
            what = [k for k in now_hashes if now_hashes[k] != rev.detail["hashes"].get(k)]
            if not what:
                what = [k for k in now_hashes if now_hashes[k] != base.detail["hashes"].get(k)]
            # A session opened by hand since it finished, before or after the review, is the likely writer.
            opened = self.log.last("session_opened", item=item_id)
            fin = view.finishes.get(item_id)
            extra = ({"opened": opened.id, "opened_by": opened.detail.get("by")}
                     if opened and (fin is None or opened.id > fin.id) else {})
            self.log.append("report_changed", item=item_id, paths=[self.cfg.rel(paths[k]) for k in what],
                            files=what, reviewed=rev.id, hashes=now_hashes, **extra)

    def _session_opened(self, ref: str, rel: str) -> None:
        """`session_opened: <item>`: a finished item's session was opened by hand (the app's
        Terminal, `conductor open`), so a later change to its report can name it."""
        item_id, view = self._finished_item("session_opened", ref)
        self.log.append("session_opened", item=item_id, paths=[rel], session_id=view.finishes[item_id].detail.get("session_id"),
                        by=self._by or "unknown")

    def _review(self, value: str, rel: str) -> None:
        """`review.md`: every unreviewed report inlined (and conductor's own past the planner's
        marker) for `all`, the oldest one due for `next`, or one finished item's. Marks nothing
        reviewed."""
        due_next = value.lower() == "next"
        if due_next or value.lower() == "all":
            item_id, view = None, state.scan(self.cfg, self.log)
        else:
            item_id, view = self._finished_item("review", value)
        bundle = review_mod.render(self.cfg, view, rel, item_id, log=self.log, due_next=due_next)
        write_text(self.cfg.path("review.md"), bundle.text)
        self.log.append("review", item=bundle.items[0] if due_next and bundle.items else item_id,
                        paths=[rel, "review.md"], which=item_id or value.lower(),
                        items=bundle.items, conductor=bundle.conductor)

    def _checkpoint(self, label: str, rel: str, **extra) -> Event:
        """A session boundary: its event id is its number. Every report still unreviewed
        gets a `warning` naming it, so the new session raises it first."""
        cp = self.log.append("checkpoint", paths=[rel], label=label, by=self._by or "unknown", **extra)
        for fin in state.scan(self.cfg, self.log).unreviewed():
            self.log.append("warning", item=fin.item, paths=fin.paths[:1], checkpoint=cp.id, finish=fin.id,
                            note=f"{fin.item} is still unreviewed at checkpoint #{cp.id} (finished "
                                 f"{fin.detail.get('status')} {clock(fin.ts)}); it carries forward: raise it first")
        return cp

    def _ack(self, ids: list[int], rel: str) -> None:
        """`ack: invalid [#N ...]`: the rejected signals named (without ids, every live one)
        are dealt with, so they drop from the app's header, the inbox and the next digest; a
        checkpoint clears them anyway. They stay in Events. An id already clear (acknowledged,
        past a checkpoint, never a rejection) is a no-op said in the receipt: a tidy-up
        never makes a notice of its own."""
        live = [e.id for e in live_invalids(self.log)]
        if stale := [i for i in ids if i not in live]:
            self._noop(f"nothing to acknowledge for {', '.join(f'#{i}' for i in stale)}: not a rejected "
                       "signal still live (already acknowledged, past a checkpoint, or never a rejection)")
        if todo := sorted(i for i in ids if i in live) if ids else live:
            self.log.append("ack", paths=[rel], what="invalid", events=todo, by=self._by or "unknown")
        elif not ids:
            self._noop("nothing to acknowledge: no rejected signal is live")

    def retire_pickers(self) -> None:
        """Retire every picker a later round of its series has saved choices for
        (docs/picks.md, *Retiring*). Run after each save and at start."""
        for name, ref, later in picks.superseded(self.cfg, self.log):
            self._retire_picker(name, ref, [], by="series", later=later)

    def _retire_picker(self, name: str, ref: str, paths: list[str], **extra) -> None:
        moved, kept, to = picks.retire(self.cfg, self.log, name, ref)
        self.picker.entries.pop(name, None)         # its page and images 404 from now on
        self.log.append("pick_retired", paths=paths, name=name, manifest=ref, moved=moved, kept=kept,
                        **({"to": to} if to else {}), **extra)

    def purge_to_delete(self, context: str) -> None:
        """Empty each repo's `_to_delete/` of dated folders past `to_delete_days`:
        at daemon start and when a `disk_cleanup` launches."""
        for repo, gone in picks.purge(self.cfg, self.cfg.to_delete_days).items():
            self.log.append("to_delete_purged", repo=repo, removed=gone, days=self.cfg.to_delete_days, at=context)

    def _session(self, label: str, rel: str) -> None:
        """A planner session's start in one signal: a checkpoint with the label, then
        `session.md` (the inbox since the read mark, conductor's reports past the planner's
        marker, each repo's maintenance facts), then the read mark moved past it all."""
        cp = self._checkpoint(label, rel, session="session.md", number=session_mod.next_number(self.log),
                              closeout_due=True)       # the next start_session waits for it (stale.opening)
        top = self.log.max_id()
        view = state.scan(self.cfg, self.log)
        write_text(self.cfg.path("session.md"), session_mod.render(self.cfg, self.log, view, cp, rel, top))
        self.log.append("read", paths=[rel, "session.md"], through=max(top, self.log.read_mark()), session=cp.id)

    def _exception(self, value: str, rel: str) -> None:
        """An older session's writes accepted for `stale.EXCEPTION_MINUTES` on Matt's word:
        logged, and its line added to `session.md`, so the current chat sees it."""
        n, words = stale.parts(value)
        ev = self.log.append("exception", paths=[rel], session=n, words=words,
                             minutes=stale.EXCEPTION_MINUTES)
        digest = self.cfg.path("session.md")
        if digest.exists():
            text = read_text(digest).rstrip("\n")
            write_text(digest, f"{text}\n\n**{stale.digest_line(ev)}** (#{ev.id}, {clock(ev.ts)})\n")

    def _tell(self, value: str, rel: str, **extra) -> None:
        """A message for a running executor: logged `tell`, then left in its mailbox for
        the PostToolUse hook to deliver, or, while it waits on its own question, given as
        that question's answer (`daemon_messages._message`). An `outline:` signal is a tell
        of the fixed request, marked `outline_request`."""
        ref, text = value.split(None, 1)
        run = self._running_target(ref, "outline" if extra.get("outline_request") else "tell")
        self._message(run, text, rel, **extra)

    def _audit(self, ref: str, rel: str) -> None:
        """`audit: <item>` on a running item: conductor's own *Audit notes* text, the one
        `audit: true` gives at launch, sent as a tell; its run record gains `audit`, so its
        finish lists the notes for the next cleanup as if it had been asked at launch."""
        run = self._running_target(ref, "audit")
        if audits.writes_notes(run.rec):
            raise ValueError(f"audit: {run.item_id} already keeps audit notes")
        notes = executor.RunPaths.for_name(self.cfg, run.rec["repo"], run.rec["name"]).audit
        text = AUDIT_LATE + audits.fill(audits.template_text("audit"), notes_path=str(notes.resolve()))
        run.rec["audit"] = True
        self._save(run)
        self._tell(f"{run.item_id} {text}", rel, audit=True)

    def _audit_used(self, value: str, rel: str) -> None:
        """`audit_used: <item>[, ...]` or `<repo>/all`: notes an item already handled, marked
        used by hand so no cleanup is handed them. One event per repo; nothing logs if any
        ref is refused."""
        view = state.scan(self.cfg, self.log)
        chosen: dict[str, list[str]] = {}
        for ref in (r.strip() for r in value.split(",")):
            repo, slash, name = ref.rpartition("/")
            if slash and name.lower() == "all":
                if repo not in self.cfg.repos:
                    raise ValueError(f"audit_used: {repo!r} is not a repo")
                ids = [n.item for n in view.unused_notes(self.cfg, repo)]
                if not ids:
                    self._noop(f"{repo} has no unused audit notes; nothing changed")
                    continue
            else:
                item_id, _ = self._finished_item("audit_used", ref)
                repo = item_id.split("/", 1)[0]
                ids = [item_id]
                if ev := view.audit_used.get(item_id):
                    self._noop(f"{item_id}'s notes were already used (#{ev.id}); nothing changed")
                    continue
                if item_id in view.claimed_notes():
                    raise ValueError(f"audit_used: {item_id}'s notes are claimed by a running cleanup")
                if item_id not in [n.item for n in view.unused_notes(self.cfg, repo)]:
                    raise ValueError(f"audit_used: {item_id} left no audit notes")
            mine = chosen.setdefault(repo, [])
            mine += [i for i in ids if i not in mine]
        for repo, ids in chosen.items():
            self.log.append("audit_used", repo=repo, notes=ids, by=self._by or "unknown",
                            paths=[rel, *(self.cfg.rel(audits.note_path(self.cfg, *i.split("/", 1))) for i in ids)])

    def _running_target(self, ref: str, verb: str) -> Run:
        """The running executor `ref` names, or why a message can't reach it."""
        prefix, slash, name_ref = ref.rpartition("/")
        if slash and prefix not in self.cfg.repos:
            raise ValueError(f"{verb}: {prefix!r} is not a repo")
        repos = [prefix] if slash else list(self.cfg.repos)
        hits = [f"{r}/{p.stem}" for r in repos if (p := self._running_file(r, name_ref))]
        if len(hits) > 1:
            raise ValueError(f"{verb}: {ref!r} is ambiguous: {hits}")
        run = self.runs.get(hits[0]) if hits else None
        if run is not None and run.rec.get("phase") == "setup":
            raise ValueError(f"{verb}: {run.item_id} is still in setup; a message reaches only a running executor "
                             "(an amendment waits for its prompt)")
        if run is None or run.rec.get("phase", "exec") != "exec" or run.exited():
            view = state.scan(self.cfg, self.log)
            ids = [i for i in [*view.finishes, *view.running, *(it.id for q in view.queued.values() for it in q)]
                   if i.split("/", 1)[0] in repos and items.number_matches(i.split("/", 1)[1], name_ref)]
            if not ids:
                raise ValueError(f"{verb}: no running item {ref!r}")
            started = ids[0] in view.finishes or ids[0] in view.running
            raise ValueError(f"{verb}: {ids[0]} " + ("has exited; a message reaches only a running executor"
                                                   if started else "has not started; a message reaches only a running executor"))
        return run

    def _cancel_file(self, src: Path, origin: str, item_id: str, repo: str, rel: str, **extra) -> None:
        cdir = self.cfg.state_dir / "cancelled"
        cdir.mkdir(parents=True, exist_ok=True)
        base = f"{time.strftime('%Y%m%d-%H%M%S')}__{repo if origin == 'queue' else 'proposed'}__{src.stem}"
        dest, n = cdir / f"{base}.md", 2
        while dest.exists():
            dest, n = cdir / f"{base}-{n}.md", n + 1
        retry_io(os.replace, src, dest)
        kept = self.cfg.rel(dest)
        extra = {k: v for k, v in extra.items() if v}
        if origin == "queue" and (retro := self.log.last("retro", item=item_id)):
            extra["retro_of"] = retro.detail.get("of")      # never queued again (session.retros)
        self.log.append("cancel", item=item_id, repo=repo, paths=[rel, kept], kept=kept, **{"from": origin}, **extra)

    def _drop_stage(self, repo: str, name: str, reason: str) -> None:
        """Discard the stage of queued `repo/name`, if it has one (its process tree is killed)."""
        item_id = f"{repo}/{name}"
        run = self.stages.get(item_id)
        if run is None:
            spath = self.cfg.path("running", repo, f"{name}.stage.json")
            if not spath.is_file():
                return
            rec = state.read_run(spath)
            run = self._stage_run(rec)
            if procs.alive(rec.get("pid"), rec.get("create_time")):
                procs.kill_tree(rec["pid"])
        self._discard_stage(run, reason)
