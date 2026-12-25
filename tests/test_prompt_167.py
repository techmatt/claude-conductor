"""167: the control folder's git index race (helium-hustle's daemon died on Dec 4), receipts
of failed requests, a launched item's landed commits, and run targets on stale code."""

import json
import threading
import time

import pytest

from conductor import daemon_receipts, git, guard, planner_read, procs
from conductor.daemon_receipts import rel_for
from conductor.util import read_text, split_front_matter

from conftest import git as sh, init_repo
from test_targets import add_target, free_port, send, serve


def lock(repo):
    p = repo / ".git" / "index.lock"
    p.write_text("", encoding="utf-8")
    return p


def release_after(path, seconds: float) -> threading.Thread:
    t = threading.Thread(target=lambda: (time.sleep(seconds), path.unlink()))
    t.start()
    return t


def make_request(env, name: str, text: str = "# state\n\nnew\n"):
    req = env.control / "requests" / name
    req.mkdir(parents=True)
    (req / "state.md").write_text(text, encoding="utf-8", newline="\n")
    (req / "request.md").write_text("---\ntargets: [state.md]\n---\nUpdate state\n", encoding="utf-8")
    return req


def test_a_git_call_waits_out_a_briefly_held_index(env):
    held = lock(env.control)
    t = release_after(held, 0.3)
    (env.control / "state.md").write_text("# state\n\nretried\n", encoding="utf-8", newline="\n")
    git.run(env.control, "add", "--", "state.md")        # would fail at once on index.lock
    t.join()
    assert "state.md" in git.run(env.control, "diff", "--cached", "--name-only")


def test_a_commit_waits_out_a_briefly_held_ref(env):
    # 177: a reader holding refs/heads/main as the commit renames main.lock over it (Windows:
    # "couldn't set 'refs/heads/main'"), or another git holding main.lock, is waited out.
    ref = env.control / ".git" / "refs" / "heads" / git.run(env.control, "branch", "--show-current").strip()
    before = git.head(env.control)
    for n, hold in enumerate(("reader", "lock")):
        if hold == "reader":
            fh = open(ref, "rb")
            t = threading.Thread(target=lambda: (time.sleep(0.3), fh.close()))
            t.start()
        else:
            held = ref.with_name(ref.name + ".lock")
            held.write_text("", encoding="utf-8")
            t = release_after(held, 0.3)
        (env.control / "state.md").write_text(f"# state\n\nref {n}\n", encoding="utf-8", newline="\n")
        git.run(env.control, "commit", "-q", "-m", f"ref {n}", "--", "state.md")
        t.join()
    assert git.run(env.control, "rev-list", "--count", f"{before}..HEAD").strip() == "2"


def test_children_and_conductor_never_take_optional_locks():
    assert procs.child_env()["GIT_OPTIONAL_LOCKS"] == "0" and git.ENV["GIT_OPTIONAL_LOCKS"] == "0"


def test_the_guard_ignores_a_stat_only_index_rewrite_and_a_held_lock(env):
    snap = guard.take(env.control, env.cfg.state_dir, "t")
    p = env.control / "state.md"
    p.write_bytes(p.read_bytes())                        # same bytes, new mtime
    sh(env.control, "update-index", "--refresh")         # another process's refresh: index bytes change
    assert guard.diff(env.control, snap) == []
    held = lock(env.control)                             # write-tree could not run now; diff-index reads
    try:
        assert guard.diff(env.control, snap) == []
    finally:
        held.unlink()
    blob = sh(env.control, "rev-parse", "HEAD:conductor.toml").strip()
    sh(env.control, "update-index", "--cacheinfo", f"100644,{blob},state.md")   # staged only
    assert guard.diff(env.control, snap) == ["index changed"]        # a real staged change still counts


def test_a_request_whose_commit_and_rollback_both_fail_is_a_red_not_a_crash(env):
    """Dec 4: the commit failed on the index, `reset --hard` then too, and the uncaught error
    killed the daemon. Here the index stays locked through both."""
    env.d.tick()
    make_request(env, "20261204-1909-mcp17011")
    held = lock(env.control)
    try:
        env.d.process_requests()                         # must not raise
    finally:
        held.unlink()
    [failed] = env.events("request_failed")
    assert failed.detail["request"] == "20261204-1909-mcp17011"
    assert "index.lock" in failed.detail["error"] and "index.lock" in failed.detail["restore_failed"]
    meta, _ = split_front_matter(read_text(env.control / rel_for("requests/20261204-1909-mcp17011")))
    assert "putting the control folder back failed too" in str(meta)
    env.d.tick()                                         # alive: the guard puts it back next
    assert (env.control / "state.md").read_text(encoding="utf-8") != "# state\n\nnew\n"
    assert not git.run(env.control, "status", "--porcelain", "--untracked-files=no").strip()


def test_a_commit_that_landed_without_its_index_counts_as_landed(env, monkeypatch):
    env.d.tick()
    make_request(env, "20261204-1910-landed")
    real = git.run

    def run(repo, *args, **kw):
        out = real(repo, *args, **kw)
        if args[:1] == ("commit",):
            raise git.IndexNotWritten("git commit: fatal: repository has been updated, but unable to write "
                                      "new_index file. Check that disk is not full and quota is not exceeded")
        return out
    monkeypatch.setattr(git, "run", run)
    env.d.process_requests()
    monkeypatch.setattr(git, "run", real)
    assert not env.events("request_failed") and env.events("commit")
    assert sh(env.control, "log", "-1", "--format=%s").strip() == "Update state"
    assert not git.run(env.control, "status", "--porcelain", "--untracked-files=no").strip()


def test_an_index_held_for_a_moment_during_a_request_commit_is_waited_out(env):
    env.d.tick()
    make_request(env, "20261204-1911-brief")
    t = release_after(lock(env.control), 0.4)
    env.d.process_requests()
    t.join()
    assert not env.events("request_failed") and env.events("commit")


def test_a_failed_request_receipt_reads_by_the_listed_path(env):
    name = "20261204-1912-mcp1"
    daemon_receipts.mark(env.control, f"requests/{name}")
    # Before the daemon takes it: the listing's path answers, with "written, no receipt yet".
    text, err = planner_read.read(env.cfg, "receipt", f"requests/{name}")
    assert not err and "written, no receipt yet" in text
    # The daemon died mid-request (before 167): a `.failed` folder and its event, no receipt.
    (env.control / "requests" / f"{name}.failed").mkdir(parents=True)
    env.d.log.append("request_failed", paths=[f"requests/{name}"], request=name, error="git commit: boom")
    for form in (f"requests/{name}", f"receipts/requests/{name}.md", f"requests/{name}.failed"):
        text, err = planner_read.read(env.cfg, "receipt", form)
        assert not err and "failed: git commit: boom" in text, form
    assert "failed: git commit: boom" in planner_read.read(env.cfg, "receipt")[0]
    assert "written, no receipt yet" not in planner_read.read(env.cfg, "receipt")[0]
    text, err = planner_read.read(env.cfg, "receipt", "requests/never")
    assert err and "`requests/<stamp>`" in text


@pytest.mark.slow
def test_run_restarts_a_target_whose_repo_moved(env):
    port = free_port()
    url = f"http://127.0.0.1:{port}/"
    init_repo(env.root / "site", {"index.html": "round 1\n"})
    add_target(env, "web", serve(port), url)
    urls = []
    env.d.runner.opener = urls.append
    try:
        send(env, "run: web")
        env.tick_until(lambda: env.events("run_open"))
        first = targets_record(env)
        assert first["head"] == sh(env.root / "site", "rev-parse", "HEAD").strip()
        send(env, "run: web", "again")                   # nothing moved: opened, not restarted
        assert len(env.events("run_start")) == 1 and len(env.events("run_open")) == 2
        (env.root / "site" / "index.html").write_text("round 2\n", encoding="utf-8")
        sh(env.root / "site", "commit", "-qam", "round 2")
        send(env, "run: web", "moved")
        [stop] = env.events("run_stop")
        assert "moved from" in stop.detail["note"] and stop.detail["pid"] == first["pid"]
        env.tick_until(lambda: len(env.events("run_open")) == 3)
        assert len(env.events("run_start")) == 2 and targets_record(env)["pid"] != first["pid"]
    finally:
        env.d.runner.stop("web")


def targets_record(env) -> dict:
    return json.loads((env.cfg.state_dir / "run-web.json").read_text(encoding="utf-8"))


def test_edit_state_says_which_kinds_go_together():
    from conductor import planner_mcp
    [tool] = [t for t in planner_mcp.TOOLS if t["name"] == "edit_state"]
    assert "`content` and `delete` go alone" in tool["description"]
