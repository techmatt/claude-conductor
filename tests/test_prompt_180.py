"""180 (geodes 001, 002, 004/005): `stop` ends a started job's whole group, orphans included,
and `wait_for` counts it running while any of it runs; a `shared` folder missing from the main
checkout is flagged at start and, in a repo with `setup`, linked only after setup (a folder setup
makes stays unshared); the seed-ledger step only where the repo has a ledger (test_prompt_161,
117, 79)."""

import io
import json
import sys
import time
from pathlib import Path

import psutil
import pytest

from conductor import ask_server, kept, procs, waitfor, worktrees

from conftest import add_seed_ledger, git

PY = Path(sys.executable).as_posix()


def _gone(pid: int) -> bool:
    """Not running: no such pid, or a zombie (a pid check, then an open, races its exit)."""
    try:
        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True


def _pid_in(path: Path, seconds: float = 30) -> int:
    end = time.time() + seconds
    while time.time() < end:
        if path.is_file() and (text := path.read_text(encoding="utf-8").strip()).isdigit():
            return int(text)
        time.sleep(0.1)
    raise AssertionError(f"{path} never had a pid")


@pytest.mark.slow
def test_stop_ends_what_a_started_job_runs_even_once_its_shell_is_gone(tmp_path):
    server = ask_server.Server(tmp_path, "code/180_x", 10, None, out=io.StringIO(), workdir=tmp_path)
    child = f"\"{PY}\" -c \"import os, time; open('child.pid', 'w').write(str(os.getpid())); time.sleep(120)\""
    text, err = server.start({"command": f"{child} & sleep 120", "log": "out/job.log"})
    assert not err and "`stop` (pid " in text, text
    pid = int(text.split("pid ")[1].split(",")[0])
    orphan = _pid_in(tmp_path / "child.pid")
    wrapper = psutil.Process(pid)
    wrapper.kill()                                       # what geodes 001's executor did: the wrapper only
    wrapper.wait(10)                                     # one handle: a check-then-open races the exit
    assert psutil.pid_exists(orphan)
    target, why = waitfor.target({"pid": pid}, tmp_path, groups=server._started)
    assert not why and target.check() is None            # still running: something it started runs
    assert "has exited but" in target.state() and "`stop` ends them" in target.state()
    text, err = server.stop({"pid": pid})
    assert not err and "nothing it started still runs" in text, text
    assert _gone(orphan)
    assert server.stop({"pid": pid})[0].startswith(f"pid {pid} is not running")


@pytest.mark.slow
def test_stop_ends_a_live_started_job_and_its_children(tmp_path):
    server = ask_server.Server(tmp_path, "code/180_y", 10, None, out=io.StringIO(), workdir=tmp_path)
    child = f"\"{PY}\" -c \"import os, time; open('kid.pid', 'w').write(str(os.getpid())); time.sleep(120)\""
    text, _ = server.start({"command": f"{child}; sleep 120"})
    pid = int(text.split("pid ")[1].split(",")[0])
    kid = _pid_in(tmp_path / "kid.pid")
    text, err = server.stop({"pid": pid})
    assert not err and f"Stopped pid {pid}" in text, text
    assert not procs.alive(pid, None) and not psutil.pid_exists(kid)
    target, _ = waitfor.target({"pid": pid}, tmp_path, groups=server._started)
    assert target.check() == f"pid {pid} has exited"
    assert server.stop({"pid": "x"})[1]


def _setup_makes(rel: str) -> str:
    """A setup command that unpacks a folder and renames it onto `rel` (geodes' setup_blender.py)."""
    code = (f"import os; os.makedirs('unpack/b'); open('unpack/b/blender.txt', 'w').write('x'); "
            f"os.makedirs(os.path.dirname('{rel}'), exist_ok=True); os.rename('unpack/b', '{rel}')")
    return f'"{PY}" -c "{code}"'


@pytest.mark.slow
def test_a_folder_setup_makes_is_not_linked_first_and_a_missing_one_is_flagged(env):
    (env.repo / ".gitignore").write_text("renders/\ntools/blender/\nunpack/\n", encoding="utf-8")
    git(env.repo, "add", ".gitignore")
    git(env.repo, "commit", "-qm", "ignore")
    env.configure('[repos.code]\npath = "../code"\nshared = ["renders", "tools/blender"]\n'
                  f'setup = [{json.dumps(_setup_makes("tools/blender"))}]\n')
    env.d.tick()
    notes = [e.detail["note"] for e in env.events("warning")]
    assert any("shared 'tools/blender' does not exist in the main checkout; each item links it after setup" in n
               for n in notes), notes
    env.queue("001_use", "FAKE check tools/blender/blender.txt\nFAKE check renders\nFAKE commit a.txt a")
    env.tick_until(lambda: env.finished("code/001_use"))
    assert env.finished("code/001_use").detail["status"] == "done"
    linked = [e for e in env.events("worktree") if e.detail.get("action") == "linked"]
    assert len(linked) == 1 and "setup made it in the worktree" in linked[0].detail["note"]
    assert (env.repo / "renders").is_dir() and not (env.repo / "tools" / "blender").exists()


def test_link_shared_defers_only_with_setup_and_links_after(env):
    env.configure('[repos.code]\npath = "../code"\nshared = ["renders"]\nsetup = ["echo ok > setup.txt"]\n')
    opts = env.d.cfg.opts("code")
    setup, opts.setup = opts.setup, []
    made = worktrees.create(env.d.cfg, "code", "001_a", env.root / "setup.log")
    assert made.linked == ["renders"] and not made.deferred          # no setup: created and linked at once
    assert worktrees.missing_shared(env.d.cfg) == []
    (env.repo / "renders").rmdir()
    assert worktrees.missing_shared(env.d.cfg) == [
        "code: shared 'renders' does not exist in the main checkout; the first item creates it there, empty"]
    worktrees.discard(env.d.cfg, "code", made.path, made.branch)
    opts.setup = setup
    made = worktrees.create(env.d.cfg, "code", "001_b", env.root / "setup.log", setup=False)
    assert made.deferred == ["renders"] and not made.linked and not (made.path / "renders").exists()
    linked, warnings, _ = worktrees.link_after_setup(env.d.cfg, "code", made.path, made.deferred)
    assert linked == ["renders"] and not warnings and procs.is_link_dir(made.path / "renders")
    worktrees.discard(env.d.cfg, "code", made.path, made.branch)


def test_the_seed_ledger_is_found_only_where_the_repo_has_one(env):
    assert kept.seed_ledger(env.d.cfg, "code") is None
    add_seed_ledger(env.repo)
    assert kept.seed_ledger(env.d.cfg, "code") == "scripts/seeds.py"
