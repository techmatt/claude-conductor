"""Prompt 197 (geodes session 2): a planner saves Matt's chat image to the control folder's
`images/` and a queued prompt or amendment cites it (copied into the worktree); `edit_state`
deletes a non-core top-level `.md`; the daemon survives a memory-critical episode (toasts in a
child process, a native crash named), and an item's memory budget is stated and enforced."""

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from conftest import git  # noqa: E402
from test_planner_mcp import alive, call  # noqa: E402

from conductor import daemon_crash, executor, images, memory, notify, talk, winupdate  # noqa: E402
from conductor.util import read_text  # noqa: E402

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16
REAL_TOAST = notify.Toaster.__call__        # before the autouse `app_toasts` stands in for it


def test_edit_state_deletes_a_top_level_md_and_never_a_core_file(env):
    alive(env)
    text, is_error = call(env, "edit_state", {"file": "catchup-from-session1.md", "content": "# Catch-up\n"})
    assert not is_error, text
    text, is_error = call(env, "edit_state", {"file": "catchup-from-session1.md", "delete": True})
    assert not is_error and text.startswith("accepted: committed "), text
    assert not (env.control / "catchup-from-session1.md").exists()
    assert "catchup-from-session1.md" not in git(env.control, "ls-files")
    assert env.events("request")[-1].detail["deleted"] == ["catchup-from-session1.md"]
    for core in ("state.md", "conductor.toml"):
        text, is_error = call(env, "edit_state", {"file": core, "delete": True})
        assert is_error and "can't be deleted" in text, text
    assert (env.control / "conductor.toml").is_file()
    text, is_error = call(env, "edit_state", {"file": "state.md", "delete": True, "append": "x"})
    assert is_error and "each go alone in a call" in text


def test_a_queued_prompt_cites_a_saved_image_copied_into_its_worktree(env):
    alive(env)
    text, is_error = call(env, "queue_item", {"repo": "code", "name": "recolour", "body": "FAKE ok",
                                              "meta": {"images": ["021_1.png"]}})
    assert is_error and "images not saved yet: 021_1.png" in text, text
    assert not list((env.control / "queue" / "code").glob("*recolour*"))
    images.ensure(env.control)
    assert read_text(env.control / "images" / ".gitignore") == "*\n"         # the folder ignores itself
    (env.control / "images" / "021_1.png").write_bytes(PNG)
    (env.control / "images" / "021_2.png").write_bytes(PNG + b"2")
    env.queue("001_recolour", env.hold(), images="[021_1.png]")
    env.tick_until(lambda: env.events("start"))
    wt = env.worktree("001_recolour")
    assert (wt / "references" / "feedback" / "021_1.png").read_bytes() == PNG
    prompt = read_text(executor.RunPaths.for_name(env.d.cfg, "code", "001_recolour").prompt)
    assert "Matt's images." in prompt and "- `references/feedback/021_1.png`" in prompt
    assert "commit them with your work" in prompt
    # An amendment to the running item brings its picture now, cited in what it is told.
    text, is_error = call(env, "amend", {"item": "001", "text": "Match this crop.", "images": ["021_2.png"]})
    assert not is_error, text
    assert (wt / "references" / "feedback" / "021_2.png").read_bytes() == PNG + b"2"
    [amended] = env.events("amended")
    assert "Match this crop." in amended.detail["text"] and "`references/feedback/021_2.png`" in amended.detail["text"]
    text, is_error = call(env, "amend", {"item": "001", "text": "And this.", "images": ["nope.png"]})
    assert is_error and "images not saved yet: nope.png" in text
    env.release()


def test_an_images_folder_and_a_bad_name_are_checked(env):
    env.configure('[repos.code]\npath = "../code"\nimages = "art/refs"\n')
    assert env.cfg.opts("code").images == "references/feedback"              # the old config object
    assert env.d.cfg.opts("code").images == "art/refs"
    p = env.queue("001_bad", "FAKE ok", images="[../x.png]")
    from conductor import items
    assert any("`images`" in e for e in items.parse(p, "code").errors)


def test_a_memory_budget_is_stated_and_a_tree_past_it_is_told_once(env):
    env.queue("001_render", env.hold(), memory_gb=12)
    env.tick_until(lambda: env.events("start"))
    prompt = read_text(executor.RunPaths.for_name(env.d.cfg, "code", "001_render").prompt)
    assert "Memory budget: 12 GB for everything you run together" in prompt
    run = env.d.runs["code/001_render"]
    assert run.rec["memory_budget_gb"] == 12

    def tree(gb: float) -> memory.Tree:
        return memory.Tree(private=int(gb * memory.GIB), kinds={"other": [2, int(gb * memory.GIB)]})

    env.d._check_budgets({"code/001_render": tree(17.5)})
    [ev] = env.events("memory_budget")
    assert ev.detail["used"] == 17.5 and ev.detail["budget"] == 12 and "other×2" in ev.detail["top"]
    told = [e for e in env.events("tell") if "memory budget of 12 GB" in e.detail["text"]]
    assert len(told) == 1 and "cheaper settings" in told[0].detail["text"]
    env.d._check_budgets({"code/001_render": tree(13)})
    env.d._check_budgets({"code/001_render": tree(9)})                       # under 80%: re-armed
    assert len(env.events("memory_budget")) == 1
    env.d._check_budgets({"code/001_render": tree(14)})
    assert len(env.events("memory_budget")) == 2
    env.release()


def test_no_budget_says_nothing(env):
    env.queue("001_small", "FAKE ok")
    env.tick_until(lambda: env.events("finish"))
    assert "Memory budget" not in read_text(executor.RunPaths.for_name(env.d.cfg, "code", "001_small").prompt)


class FakeChild:
    def __init__(self, argv, code=None, err=b""):
        self.argv, self.returncode, self.stderr = argv, code, _Pipe(err)

    def poll(self):
        return self.returncode


class _Pipe:
    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data

    def close(self):
        pass


def test_a_toast_is_shown_by_a_child_process_and_its_failure_said_at_the_next(monkeypatch):
    monkeypatch.setattr(notify.sys, "platform", "win32")
    monkeypatch.setattr(notify.Toaster, "__call__", REAL_TOAST)
    kids = []

    def popen(argv, **kw):
        kids.append(FakeChild(argv))
        return kids[-1]

    t = notify.Toaster(popen=popen)
    t("geodes: memory CRITICAL", "1.37 GiB free", "geodes#3263")
    assert kids[0].argv[1:] == ["-m", "conductor.notify", "geodes: memory CRITICAL", "1.37 GiB free", "geodes#3263"]
    kids[0].returncode, kids[0].stderr = 1, _Pipe(b"Traceback ...\nOSError: no toaster\n")
    try:
        t("b", "c", "d")
        raise AssertionError("the earlier failure was not said")
    except RuntimeError as exc:
        assert "exit 1: OSError: no toaster" in str(exc)
    assert len(kids) == 2 and t._kids == [kids[1]]                          # the new toast went out anyway


DUMP = """12:00pm #5 memory critical
Windows fatal exception: access violation

Thread 0x00002a1c (most recent call first):
  File "C:\\x\\threading.py", line 331 in wait

Current thread 0x00003f10 (most recent call first):
  File "C:\\x\\conductor\\notify.py", line 40 in show
  File "C:\\x\\conductor\\daemon.py", line 900 in tick
conductor: geodes at C:\\Code\\geodes-control — Ctrl+C stops the daemon, not the executors
"""


def test_a_native_stack_dump_ending_the_out_log_names_the_crash(tmp_path):
    out = tmp_path / "daemon.out.log"
    out.write_text(DUMP, encoding="utf-8")
    assert daemon_crash.out_log_error(out) == "Windows fatal exception: access violation (notify.py:40 show)"
    with open(out, "a", encoding="utf-8") as fh:
        fh.write("12:01pm #6 daemon started\n")                              # that run went on
    assert daemon_crash.out_log_error(out) is None


XML = ("<Event xmlns='x'><System><EventID Qualifiers='0'>1000</EventID><TimeCreated "
       "SystemTime='2026-12-20T07:09:20.7348116Z'/></System><EventData><Data>python.exe</Data><Data>0.0.0.0</Data>"
       "<Data>69d56f07</Data><Data>unknown</Data><Data>0.0.0.0</Data><Data>00000000</Data><Data>c0000005</Data>"
       "<Data>0000017fe6311630</Data><Data>8920</Data><Data>01dd</Data></EventData></Event>")


def test_a_native_crash_windows_logged_is_named_for_its_pid_only():
    said = winupdate.describe_crash(XML, 0x8920)
    assert said.startswith("crashed natively: access violation (c0000005) in unknown at ")
    expect = datetime.fromisoformat("2026-12-20T07:09:20+00:00").astimezone().strftime("%I:%M%p").lstrip("0").lower()
    assert expect in said
    assert winupdate.describe_crash(XML, 1234) is None


def test_an_amendment_naming_a_missing_image_is_refused(env):
    from conductor.app import actions
    env.queue("001_wait", "FAKE ok", depends_on="code/999_never")
    actions.amend(env.control, "code/001_wait", "use this", images=["gone.png"])
    env.tick_until(lambda: env.events("amend_refused"))
    assert "gone.png" in env.events("amend_refused")[0].detail["reason"]
    assert not talk.waiting_amends(env.control, "code/001_wait")
