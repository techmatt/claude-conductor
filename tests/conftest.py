import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from conductor import config, daemon, daemon_signals, request

FAKE = Path(__file__).with_name("fake_claude.py")
# How long a test waits for the daemon to get somewhere. Generous on purpose: a passing
# test never waits it out, and a box held at 100% by a project's executor (58, 59) slows
# every daemon tick and fake executor several times over (docs/development.md).
WAIT_SECONDS = 180.0

CONTROL_GITIGNORE = """\
queue/
proposed/
running/
done/
reports/
questions/
picks/
requests/
signals/
inbox.md
session.md
review.md
events.db*
.conductor/
"""


def add_seed_ledger(repo: Path) -> None:
    """Commit a seed ledger (`scripts/seeds.py`) to `repo`: the preamble's seed-ledger lines
    appear only where one is (`kept.seed_ledger`, 180)."""
    (repo / "scripts").mkdir(exist_ok=True)
    (repo / "scripts" / "seeds.py").write_text("# seed ledger\n", encoding="utf-8", newline="\n")
    git(repo, "add", "scripts/seeds.py")
    git(repo, "commit", "-qm", "seed ledger")


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout


def init_repo(path: Path, files: dict[str, str]) -> None:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main", "--template=")    # no sample hooks: every Env copies this
    git(path, "config", "user.name", "test")
    git(path, "config", "user.email", "test@example.com")
    for name, text in files.items():
        (path / name).write_text(text, encoding="utf-8", newline="\n")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "init")


def build_template(root: Path) -> Path:
    """The code repo and control folder every `Env` starts from: built once per test
    process and copied per test, since each git call costs ~30ms on Windows."""
    init_repo(root / "code", {"README.md": "code\n"})
    toml = (
        'project = "test"\nlocks = ["gpu"]\n\n[defaults]\nmax_hours = 1\npoll_seconds = 0.1\n'
        'ask_default_minutes = 0.03\n'
        # The box's real memory never gates a test; memory tests set a probe or thresholds.
        'memory_pressure_percent = 0\nmemory_pressure_free_gb = 0\n'
        'memory_critical_percent = 0\nmemory_critical_free_gb = 0\n'
        # The night shift's check is off, so no test depends on the time of day; its own tests turn it on.
        'watch_check_minutes = 0\n'
        # Nor does a partial or red finish queue a self-audit; the retro tests turn it on.
        'auto_retros = false\n'
        # Nor does a red get an emergency response item; its own tests turn it on (169).
        'emergency_response = false\n\n'
        f'[repos]\ncode = "../code"\n\n[executor]\ncommand = {[sys.executable, str(FAKE)]!r}\n'
    ).replace("'", '"').replace("\\", "/")
    init_repo(root / "control", {"conductor.toml": toml, "state.md": "# state\n",
                                 ".gitignore": CONTROL_GITIGNORE, ".gitattributes": "* text=auto eol=lf\n"})
    return root


class Env:
    def __init__(self, root: Path, template: Path):
        self.root = root
        self.control = root / "control"
        self.repo = root / "code"
        for name in ("code", "control"):
            shutil.copytree(template / name, root / name)
        self.cfg = config.load(self.control)
        self.lines: list[str] = []
        self.shown: list[tuple[str, str, str]] = []
        self.d = self.new_daemon()

    def notifier(self, title: str, body: str, tag: str) -> None:
        self.shown.append((title, body, tag))

    @property
    def toasts(self) -> list[tuple[str, str, str]]:
        """Every toast so far, what is pending flushed now: a test reads them without
        waiting out the settle and coalesce windows (`notify.Toasts`)."""
        self.d.flush_toasts(force=True)
        return self.shown

    def new_daemon(self) -> daemon.Daemon:
        d = daemon.Daemon(config.load(self.control), echo=self.lines.append, notifier=self.notifier)
        d._load.sample = lambda owned: None     # a scan of the box takes ~0.5s; load tests stand in their own
        d.startup()
        return d

    def configure(self, repo_table: str) -> None:
        """Replace `code = "../code"` with a `[repos.code]` table and restart the daemon."""
        toml = self.control / "conductor.toml"
        text = toml.read_text(encoding="utf-8").replace('[repos]\ncode = "../code"\n', repo_table)
        toml.write_text(text, encoding="utf-8", newline="\n")
        git(self.control, "commit", "-qam", "configure")
        self.d.log.close()
        self.d = self.new_daemon()

    def worktree(self, name: str) -> Path:
        return self.d.cfg.worktree("code", name)

    def queue(self, name: str, body: str, repo: str = "code", **meta) -> Path:
        fm = "\n".join(f"{k}: {v}" for k, v in {"repo": repo, **meta}.items())
        p = self.control / "queue" / repo / f"{name}.md"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"---\n{fm}\n---\n{body}\n", encoding="utf-8")
        return p

    def hold(self) -> str:
        """A FAKE line that keeps an executor running until `release()`: a test holds an
        item exactly as long as it needs, not a fixed sleep that races a loaded machine."""
        return f"FAKE wait-for {(self.root / 'go').as_posix()} {WAIT_SECONDS:.0f}"

    def release(self) -> None:
        (self.root / "go").touch()

    def signal(self, name: str, text: str) -> None:
        (self.control / "signals" / name).write_text(text, encoding="utf-8")

    def tick_until(self, cond, timeout: float = WAIT_SECONDS) -> None:
        end = time.time() + timeout
        while time.time() < end:
            self.d.tick()
            if cond():
                return
            time.sleep(0.05)
        raise AssertionError("timed out; events:\n" + "\n".join(self.lines))

    def events(self, kind: str) -> list:
        return self.d.log.query(kinds=[kind])

    def finished(self, item: str):
        return self.d.log.last("finish", item=item)


@pytest.fixture(autouse=True)
def no_claude_ancestor(monkeypatch):
    """The suite often runs inside a Claude Code session: a daemon's warning about that
    is tested on its own, never left to whoever runs the tests."""
    from conductor import procs
    monkeypatch.setattr(procs, "claude_ancestor", lambda: None)


@pytest.fixture(autouse=True)
def no_code_restart(monkeypatch):
    """A commit to conductor during a test run never restarts a test's daemon: the
    self-restart is off unless a test stands in a code version."""
    from conductor import daemon_restart
    monkeypatch.setattr(daemon_restart, "code_version", lambda root=None: None)


@pytest.fixture(autouse=True)
def no_conductor_reports(tmp_path, monkeypatch):
    """Every inbox lists conductor's own reports past the planner's marker: a test reads a
    stand-in checkout it builds, never this one's real reports."""
    from conductor import session
    monkeypatch.setattr(session, "CONDUCTOR_ROOT", tmp_path / "no-conductor")


@pytest.fixture(autouse=True)
def no_own_session(tmp_path, monkeypatch):
    """186: `tools/prompts.py done` never prices the Claude Code session running the suite,
    and `stats` never reads this checkout's real ledger."""
    from conductor import stats
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setattr(stats, "LEDGER", tmp_path / "no-conductor" / "ledger.md")
    monkeypatch.setenv("CONDUCTOR_LEDGER", str(tmp_path / "no-conductor" / "ledger.md"))   # the MCP server's too


@pytest.fixture(autouse=True)
def no_update_pending(monkeypatch):
    """This box's own Windows Update state never reaches a test's events (105)."""
    from conductor import winupdate
    monkeypatch.setattr(winupdate, "pending", lambda: None)


@pytest.fixture(autouse=True)
def app_toasts(monkeypatch) -> list[tuple[str, str, str]]:
    """The app's own toasts (a dead daemon's, `app/heartbeat.py`) are recorded, never shown."""
    from conductor import notify
    shown: list[tuple[str, str, str]] = []
    monkeypatch.setattr(notify.Toaster, "__call__", lambda self, title, body, tag: shown.append((title, body, tag)))
    return shown


@pytest.fixture(autouse=True)
def claude_config(tmp_path, monkeypatch):
    """Claude Code's config folder, where the fake executor keeps its session transcripts
    and a resume item's launch looks for its original's: never the real `~/.claude`."""
    path = tmp_path / "claude-config"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(path))
    monkeypatch.setenv("CONDUCTOR_QUIET_FILE", str(tmp_path / "quiet.json"))    # never the box's (quiet.py)
    return path


def transcript(session_id: str) -> str:
    """A transcript for a hand-made finish's session, so a retro can fork it (`resume.session_file`)."""
    path = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" / "fake" / f"{session_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}\n", encoding="utf-8")
    return session_id


@pytest.fixture
def qapp():
    """The offscreen Qt application the app tests share."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    qtw = pytest.importorskip("PySide6.QtWidgets")
    yield qtw.QApplication.instance() or qtw.QApplication([sys.argv[0]])


@pytest.fixture(scope="session")
def env_template(tmp_path_factory) -> Path:
    return build_template(tmp_path_factory.mktemp("template"))


@pytest.fixture
def env(tmp_path, monkeypatch, env_template):
    monkeypatch.setattr(request, "FRESH_SECONDS", 0)
    # Below 0: a file written just now can carry an mtime a hair past time.time() (0.24µs
    # seen), so at 0 its age reads negative and a tick skips it (test_old_receipts_are_pruned, ~1 in 15).
    monkeypatch.setattr(daemon_signals, "SIGNAL_SETTLE_SECONDS", -0.01)
    monkeypatch.setattr(daemon_signals, "PLANNER_SIGNAL_SETTLE_SECONDS", -0.01)
    e = Env(tmp_path, env_template)
    yield e
    for run in list(e.d.runs.values()):
        if run.pid():
            from conductor import procs
            procs.kill_tree(run.pid())
    e.d.log.close()
