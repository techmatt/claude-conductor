"""Questions: `questions/<repo>__<name>__<n>.md`, its answer and its resolution.

Three files per question, each with one writer:

- `<id>.md`           the ask server (front-matter + question and options)
- `<id>.answer.md`    the planner, or `conductor answer`
- `<id>.result.json`  whoever resolves it first: the ask server (answered, default,
                      cancelled) or the daemon (closed, when the item finishes first;
                      reviewed, when `reviewed:` settles a finished item's design question).
                      Created exclusively, so a question resolves exactly once.
- `<id>.away`         the ask server, while a message has handed its call back early
                      (the question still open, the executor working until `resume`).

The daemon only observes these files and logs `ask`, `answer`, `default`, `late` and
`question_closed`; the executor gets its answer even while the daemon is down. A `design`
question is the exception: its `ask` returned at once with the default, so no server waits
on it, and the daemon resolves it when Matt's answer comes (`daemon_messages`).
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import yaml

from .util import FrontMatterError, read_text, split_front_matter, stamp
from .util import write_text as _write    # atomic, retried while a reader holds the file

ANSWER_SETTLE_SECONDS = 1.0       # an answer file is read once it stops changing
OVERRIDES_RE = re.compile(r"^[\s*_#`]*default overrides prompt:\s*(.+)$", re.IGNORECASE)
AMENDMENT_RE = re.compile(r"\bamend(?:ment|ed)s?\b", re.IGNORECASE)
PLAN_HEAD_RE = re.compile(r"^[#*_\s]*questions[*_\s]*:[*_\s]*(.*)$", re.IGNORECASE)     # a stage plan's `Questions:`
PLAN_HEADING_RE = re.compile(r"^\s*#{1,6}\s+[*_]*(?:open\s+)?questions\b", re.IGNORECASE)   # or `## Questions`
PLAN_BULLET_RE = re.compile(r"^(?:[-*•]|\d+[.)])\s+(.+)$")
# "none", "No questions.", "None blocking": a bullet that asks nothing. One that goes on after a
# stop (`None; the prompt is self-contained.`) asks nothing either, unless it holds a `?`, a default or an assumption.
NONE_RE = re.compile(r"(?:none|nothing|n/a|no(?: (?:open|staging|further|more|blocking))* questions?)"
                     r"(?: (?:blocking|open|left|remaining|outstanding|to ask|for matt|for now|so far|at this (?:stage|point)))*",
                     re.IGNORECASE)
NONE_MORE_RE = re.compile(r"(?:none|nothing to ask|no(?: \w+)? questions?)\s*[.;,:(–—-](?!.*(?:\?|\bdefault|\bassum))",
                          re.IGNORECASE | re.DOTALL)
PLAN_QUESTIONS = 10               # at most this many reach the inbox, each cut to PLAN_QUESTION_CHARS
PLAN_QUESTION_CHARS = 400


@dataclass
class Question:
    id: str                       # `sandbox__001_x__1`
    path: Path
    item: str
    asked: str
    block: bool
    default: str | None
    deadline: str | None          # when the default is taken; None when blocking
    body: str                     # the question, then its options
    result: dict | None           # None while open
    design: bool = False          # held for Matt while its default applies (`docs/questions.md`)

    @property
    def answer_path(self) -> Path:
        return self.path.with_name(f"{self.id}.answer.md")

    @property
    def result_path(self) -> Path:
        return self.path.with_name(f"{self.id}.result.json")

    @property
    def away_path(self) -> Path:
        """Present while a message has cut the `ask` call short: the executor is working, not waiting."""
        return self.path.with_name(f"{self.id}.away")

    @property
    def is_open(self) -> bool:
        return self.result is None

    @property
    def overrides(self) -> str | None:
        """The prompt line its default contradicts, when the question's first line flags one
        (`default overrides prompt: <line>`). Without a default there is nothing to override."""
        m = OVERRIDES_RE.match(self.body.splitlines()[0]) if self.default is not None and self.body.strip() else None
        return m.group(1).strip(" *_`") if m else None

    def summary(self) -> str:
        return " ".join(self.body.split("\nOptions:")[0].split())


def qdir(control: Path) -> Path:
    return control / "questions"


def unflagged_amendment(question: str, default: str) -> bool:
    """Does the question or its default name an amendment, by number or in words, with no
    `default overrides prompt:` first line?"""
    first = question.strip().splitlines()[0]
    return bool(AMENDMENT_RE.search(f"{question}\n{default}")) and not OVERRIDES_RE.match(first)


def question_id(item: str, n: int) -> str:
    repo, _, name = item.partition("/")
    return f"{repo}__{name}__{n}"


def _result_name(qid: str) -> str:
    return f"{qid}.result.json"


def create(control: Path, item: str, question: str, options: list[str], default: str | None,
           block: bool, default_minutes: float, session_id: str | None = None,
           design: bool = False) -> Question:
    """Write a new question file under the next free number for this item. A `design`
    question has no deadline: its default applies from the start."""
    d = qdir(control)
    d.mkdir(parents=True, exist_ok=True)
    if default is None:
        block = True              # nothing to fall back on
    n = 1
    while True:
        qid = question_id(item, n)
        try:
            os.close(os.open(d / f"{qid}.md", os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            break
        except FileExistsError:
            n += 1
    asked = time.time()
    meta = {
        "item": item, "asked": stamp(), "block": block, "default": default,
        "deadline": None if block or design else stamp_at(asked + default_minutes * 60),
        "session_id": session_id, **({"design": True} if design else {}),
    }
    body = question.strip() + "\n"
    if options:
        body += "\nOptions:\n" + "".join(f"- {o}\n" for o in options)
    text = "---\n" + yaml.safe_dump(meta, sort_keys=False, allow_unicode=True) + "---\n" + body
    _write(d / f"{qid}.md", text)
    return load(d / f"{qid}.md")


def stamp_at(epoch: float) -> str:
    return stamp(datetime.fromtimestamp(epoch).astimezone())


def load(path: Path) -> Question | None:
    """A question file, or None while it is still being written or is malformed."""
    try:
        meta, body = split_front_matter(read_text(path))
    except (FrontMatterError, OSError, UnicodeDecodeError):
        return None
    if not meta.get("item") or not meta.get("asked"):
        return None
    qid = path.name.removesuffix(".md")
    result = None
    rpath = path.with_name(_result_name(qid))
    if rpath.is_file():
        try:
            result = json.loads(rpath.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            result = None
    return Question(
        id=qid, path=path, item=str(meta["item"]), asked=str(meta["asked"]),
        block=bool(meta.get("block")), default=None if meta.get("default") is None else str(meta["default"]),
        deadline=None if meta.get("deadline") is None else str(meta["deadline"]),
        body=body.strip() + "\n", result=result, design=bool(meta.get("design")),
    )


def scan(control: Path) -> list[Question]:
    d = qdir(control)
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("*.md")):
        if p.name.endswith(".answer.md"):
            continue
        if (q := load(p)) is not None:
            out.append(q)
    return sorted(out, key=lambda q: q.asked)


ITEM_DONE_NOTE = ("item finished: into paged.md with its default; an answer takes effect "
                  "only through a parked edit or a new item")


def item_done(qs: list[Question], finishes: dict) -> set[str]:
    """Open questions whose item finished after asking (`View.finishes`: item → its last
    `finish` event). Only a design question outlives its item (the daemon closes the rest),
    so an answer to one no longer reaches an executor: it acts only through a parked edit or
    a new item. Once the report is reviewed, `reviewed:` closes it."""
    def after(fin, q: Question) -> bool:
        try:
            return datetime.fromisoformat(fin.ts) >= datetime.fromisoformat(q.asked)
        except (TypeError, ValueError):
            return True
    return {q.id for q in qs if q.is_open and (fin := finishes.get(q.item)) is not None and after(fin, q)}


REVIEWED = "reviewed"             # the outcome `reviewed:` records: settled by review, its default taken
REVIEWED_REASON = "settled by review: its default stands"


def settled_by_review(control: Path, view) -> list[Question]:
    """Open questions whose item finished after asking and whose report is reviewed
    (`state.View`): `reviewed:` closes these. A question asked after the item's last
    finish, or any of an item running again (`resume:`), is its live item's, untouched."""
    qs = scan(control)
    done = item_done(qs, view.finishes)
    return [q for q in qs if q.id in done and q.item not in view.running and view.reviewed(q.item)]


def close_by_review(q: Question) -> bool:
    """Resolve `q` as settled by review, with its default (or none) as the text taken. An
    answer file on disk wins, settled or not: the daemon resolves it `answered` next."""
    if q.answer_path.exists():
        return False
    return resolve(q, REVIEWED, q.default, "daemon", reason=REVIEWED_REASON)


def find(control: Path, ref: str) -> Question | None:
    """`sandbox__001_x__1`, or any unambiguous suffix of it (`001_x__1`, `001__1`)."""
    qs = scan(control)
    exact = [q for q in qs if q.id == ref]
    if exact:
        return exact[0]
    def short(q: Question) -> set[str]:
        repo, rest = q.id.split("__", 1)
        name, n = rest.rsplit("__", 1)
        return {f"{name}__{n}", f"{name.split('_', 1)[0]}__{n}", f"{repo}__{name.split('_', 1)[0]}__{n}"}
    hits = [q for q in qs if ref in short(q)]
    return hits[0] if len(hits) == 1 else None


def is_none(q: str) -> bool:
    """A listed "question" that says there is none (`none`, `No questions.`), its default aside."""
    text = split_default(q)[0].strip(" \t*_`\"'()")
    return bool(NONE_RE.fullmatch(text.rstrip(".!:;, *_")) or NONE_MORE_RE.match(text))


def asked(detail: dict, key: str = "questions") -> list[str]:
    """The questions a `staged` event (or a `start`'s `stage_defaults`) lists, without the
    "none"s that events logged before 206 can hold."""
    return [q for q in detail.get(key) or [] if not is_none(q)]


def plan_questions(plan: str) -> list[str]:
    """What a stage's plan lists under its `Questions:` line or `## Questions` heading
    (`templates/preambles/stage.md`): its bullets, an indented line joining the one above, the text on
    the line itself, or under a heading a plain line ending in `?`; never a "none" (`is_none`)."""
    out: list[str] = []
    inside = heading = False
    for ln in plan.splitlines():
        s = ln.strip()
        if not inside:
            if m := PLAN_HEAD_RE.match(ln):
                inside = True
                if rest := m.group(1).strip():
                    out.append(rest)
            elif PLAN_HEADING_RE.match(ln):
                inside = heading = True
        elif m := PLAN_BULLET_RE.match(s):
            out.append(m.group(1))
        elif s and out and ln[0].isspace():
            out[-1] += f" {s}"
        elif heading and s.endswith("?") and not s.startswith("#"):
            out.append(s)
        elif s:
            break
    return [q[:PLAN_QUESTION_CHARS] for q in [q for q in out if not is_none(q)][:PLAN_QUESTIONS]]


PLAN_DEFAULT_RE = re.compile(r"[\s(;,—-]*\bdefault\b\s*[:=]\s*(.+?)[)\s.]*$", re.IGNORECASE)


def split_default(q: str) -> tuple[str, str | None]:
    """A staged question and the default its plan named (`... (default: X)`), if any."""
    if m := PLAN_DEFAULT_RE.search(q):
        return q[:m.start()].rstrip(), m.group(1).strip()
    return q, None


def parse_answers(raw, n: int) -> list[int] | str:
    """An amendment's `answers`: the staging questions it answers, by number from 1 as
    the digests show them: a list (`[2, 3]`), one number, `"2, 3"`, or `all`, whatever quotes
    or brackets a string brings along (`'"all"'`, `"[2, 3]"`). A number past
    the item's `n` questions, or any with none staged, raises ValueError."""
    given, quotes = raw, " \t\r\n\"'`"
    if isinstance(raw, str):
        raw = raw.strip(quotes + "[]")
    if isinstance(raw, str) and raw.lower() == "all":
        out: list[int] | str = "all"
    else:
        parts = raw if isinstance(raw, list) else [raw] if isinstance(raw, int) else str(raw).replace(",", " ").split()
        try:
            out = sorted({int(str(p).strip(quotes).lstrip("#Qq")) for p in parts})
        except ValueError:
            raise ValueError(f"answers {given!r}: staging question numbers (`[2, 3]`) or `all`") from None
        if not out:
            return []
    if not n:
        raise ValueError("answers names staging questions, but the item has none staged")
    if out != "all" and (bad := [i for i in out if not 1 <= i <= n]):
        raise ValueError(f"answers {', '.join(map(str, bad))}: the item's staging questions are 1-{n}")
    return out


def amend_answers(ev, n: int) -> set[int]:
    """The question numbers amendment `ev` answers. An older one with no `answers`
    answered them all."""
    a = ev.detail.get("answers", "all")
    return set(range(1, n + 1)) if a == "all" else {i for i in a if isinstance(i, int) and 1 <= i <= n}


def stage_status(log, item_id: str, before: int | None = None):
    """`item_id`'s last stage (before event `before`, if given), its questions still open as
    `(n, question)` and `{n: amended event}` for the ones amendments since have answered (an
    amendment closes only those its `answers` names). (None, [], {}) without a staged event that asked any."""
    ev = log.last("staged", item=item_id)
    if ev and before is not None and ev.id > before:
        ev = next((e for e in reversed(log.query(item=item_id, kinds=["staged"])) if e.id < before), None)
    qs = asked(ev.detail) if ev else []
    if not qs:
        return None, [], {}
    answered: dict = {}
    for a in log.query(since_id=ev.id, item=item_id, kinds=["amended"]):
        for i in amend_answers(a, len(qs)):
            answered.setdefault(i, a)
    return ev, [(i, q) for i, q in enumerate(qs, 1) if i not in answered], answered


def unanswered_stage(log, item_id: str) -> list[str]:
    """The questions of `item_id`'s last stage that no amendment answered (only those an
    amendment's `answers` names count; the digests fold an all-answered stage into one line). Its
    launch carries these into the resume message and its `start` event (`stage_defaults`), so
    the digests keep them as open rulings until the report is reviewed."""
    return [q for _, q in stage_status(log, item_id)[1]]


def default_lines(qs: list, indent: str = "  ") -> list[str]:
    """`> question` then its default, for a digest or the resume message; an `(n, question)`
    pair is numbered (`> 2. question`), the number an amendment's `answers` names."""
    out = []
    for q in qs:
        num, q = (f"{q[0]}. ", q[1]) if isinstance(q, tuple) else ("", q)
        text, default = split_default(q)
        out.append(f"{indent}> {num}{text} — **default**: {default or 'none named; the executor chose'}")
    return out


def open_summary(qs: list[tuple[int, str]], chars: int = 70) -> str:
    """Open staging questions on one line for a receipt: `1. text…; 3. text…`."""
    def cut(q: str) -> str:
        t = " ".join(split_default(q)[0].split())
        return t if len(t) <= chars else t[:chars].rstrip() + "…"
    return "; ".join(f"{i}. {cut(q)}" for i, q in qs)


def read_answer(q: Question, settle: float = ANSWER_SETTLE_SECONDS) -> str | None:
    """The answer text once the file has stopped changing; front-matter, if any, is dropped."""
    p = q.answer_path
    try:
        if time.time() - p.stat().st_mtime < settle:
            return None
        text = read_text(p)
    except (OSError, UnicodeDecodeError):
        return None
    try:
        _, text = split_front_matter(text)
    except FrontMatterError:
        pass
    return text.strip() or None


def write_answer(q: Question, text: str, by: str | None = None) -> None:
    """`by` (the app writes `app`) goes in a front-matter line the executor never sees;
    the daemon puts it on the `answer` (or `late`) event."""
    head = "---\n" + yaml.safe_dump({"by": by}, allow_unicode=True) + "---\n" if by else ""
    _write(q.answer_path, head + text.strip() + "\n")


def answer_by(q: Question) -> str | None:
    """Who wrote the answer file, when its front-matter says (`by:`)."""
    try:
        meta, _ = split_front_matter(read_text(q.answer_path))
    except (FrontMatterError, OSError, UnicodeDecodeError):
        return None
    by = meta.get("by") if isinstance(meta, dict) else None
    return str(by) if by else None


def set_away(q: Question, away: bool) -> None:
    """The ask server's mark that its call handed back for a message (`away_path`)."""
    if away:
        _write(q.away_path, stamp() + "\n")
    else:
        q.away_path.unlink(missing_ok=True)


def resolve(q: Question, outcome: str, text: str | None, by: str, **extra) -> bool:
    """Record the resolution exactly once. False when something resolved it first."""
    tmp = q.path.with_name(f"{q.id}.result.{os.getpid()}.tmp")
    data = {"outcome": outcome, "text": text, "at": stamp(), "by": by, **extra}
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(data, indent=1))
    try:
        os.link(tmp, q.result_path)        # atomic, and fails if the result exists
        q.result = data
        q.away_path.unlink(missing_ok=True)
        return True
    except FileExistsError:
        return False
    finally:
        tmp.unlink(missing_ok=True)
