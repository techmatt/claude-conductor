"""Prompt 170 (helium-hustle 273-283, Dec 6-7): a Workflow without `const MAX_AGENTS` runs
(taken as 10); a shell-edit refusal names the routes that work, its scratch path filled in;
`start` takes a `cwd`; `wait_for`'s default `fail` matches failure lines, not test names;
`edit_state` `content` creates a new top-level `.md`."""

import io
import json
import re
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from conftest import git  # noqa: E402
from test_planner_mcp import alive, call  # noqa: E402

from conductor import ask_server, fanout, talk, waitfor  # noqa: E402
from conductor.util import read_text  # noqa: E402

# 282's review script, cut down: a pipeline fanning out to verifiers, no MAX_AGENTS line.
REVIEW = """export const meta = { name: 'review-282-diff', description: 'x', phases: [{ title: 'Review' }] }
const results = await pipeline(DIMS, d => agent(d.prompt), r => parallel(r.findings.map(f => () => agent(f))))
return results
"""


def test_a_workflow_without_max_agents_runs_and_one_over_the_cap_names_the_line():
    assert fanout.problem(REVIEW) is None
    assert talk.pre_hook({"tool_name": "Workflow", "tool_input": {"script": REVIEW}}, 60, []) is None
    why = fanout.check({"tool_name": "Workflow", "tool_input": {"script": "const MAX_AGENTS = 14\n" + REVIEW}})
    assert "change that line to `const MAX_AGENTS = 10`" in why and "Edit, not a resend" in why
    assert "12 agent() calls" in fanout.problem("\n".join(f"agent('s{i}')" for i in range(12)))


def test_a_shell_edit_refusal_names_the_routes_that_work_with_its_scratch_path(tmp_path):
    # 278's three refused tries: a heredoc script, `sed -i`, `python -c` writing a repo file.
    tries = ["python - <<'PY'\np='experiments/x/odds_table.py'\ns=open(p).read()\nopen(p,'w').write(s)\nPY",
             "sed -i 's/100/400/' experiments/x/odds_table.py",
             "python -c \"p='out/x.py'; open(p,'w').write(open(p).read())\" > crates/a.rs"]
    for cmd in tries:
        ev = {"tool_name": "Bash", "tool_input": {"command": cmd}}
        out = json.loads(talk.pre_hook(ev, 60, [], tmp_path, item="helium-hustle/278_balance_battle_spread"))
        why = out["hookSpecificOutput"]["permissionDecisionReason"]
        assert "shell edits stay refused" in why, cmd
        assert "run `python out/278_balance_battle_spread/edit.py` as its own call" in why
    settings = json.loads(talk.hook_settings("py", tmp_path, "helium-hustle/278_x", 60, []))
    args = settings["hooks"]["PreToolUse"][0]["hooks"][0]["args"]
    assert args[args.index("--item") + 1] == "helium-hustle/278_x"


def test_start_runs_in_a_cwd_under_the_working_directory_and_logs_beside_it(tmp_path):
    (tmp_path / "web").mkdir()
    server = ask_server.Server(tmp_path, "code/278_x", 10, None, out=io.StringIO(), workdir=tmp_path)
    assert "no such folder" in server.start({"command": "pwd", "cwd": "nope"})[0]
    assert "inside it" in server.start({"command": "pwd", "cwd": "../elsewhere"})[0]
    text, err = server.start({"command": "pwd > here.txt", "cwd": "web", "log": "out/web.log"})
    assert not err and text.startswith("Started in web/, pid "), text
    here, end = tmp_path / "web" / "here.txt", time.time() + 30
    # `>` creates the file before pwd writes to it: wait for the line, not the file (176's load flake)
    while not (here.exists() and read_text(here).endswith("\n")) and time.time() < end:
        time.sleep(0.2)
    assert read_text(here).strip().endswith("/web")
    assert (tmp_path / "out" / "web.log").exists() and not (tmp_path / "web" / "out").exists()


def test_the_default_fail_matches_failure_lines_not_test_names():
    fail = re.compile(waitfor.FAIL_DEFAULT)
    passing = ["test battle::a_lost_wave_is_an_error_not_a_panic ... ok",          # 281
               "test result: ok. 412 passed; 0 failed; 0 ignored", "0 errors, done",
               "tests/test_x.py::test_error_handling PASSED", "  Compiling error-chain v0.12.4"]
    failing = ["thread 'main' panicked at src/lib.rs:3:5", "error: could not compile `hh-core`",
               "error[E0308]: mismatched types", "Error: bad", "test x ... FAILED",
               "test result: FAILED. 1 passed; 1 failed", "FAILED tests/test_x.py::test_y - assert 1 == 2",
               "ERROR tests/test_x.py - ImportError", "E   AssertionError: 3 != 4",
               "Traceback (most recent call last):", "[vite] Internal server error: x", "Uncaught TypeError: y"]
    assert [p for p in passing if fail.search(p)] == []
    assert [f for f in failing if not fail.search(f)] == []


@pytest.mark.slow
def test_edit_state_content_creates_a_new_top_level_md(env):
    alive(env)
    text, is_error = call(env, "edit_state", {"file": "balance-study.md", "content": "# Balance study\n\n- r1\n"})
    assert not is_error and text.startswith("accepted: committed "), text
    assert read_text(env.control / "balance-study.md") == "# Balance study\n\n- r1\n"
    assert "balance-study.md" in git(env.control, "ls-files")
    text, is_error = call(env, "edit_state", {"file": "balance-study.md", "append": "- r2"})
    assert not is_error and read_text(env.control / "balance-study.md").endswith("- r1\n- r2\n"), text
    text, is_error = call(env, "edit_state", {"file": "notes.md", "edits": [{"old": "a", "new": "b"}]})
    assert is_error and "send its whole text as `content`" in text
    text, is_error = call(env, "edit_state", {"file": "notes/x.md", "content": "x"})
    assert is_error and "not a tracked control file" in text             # top level only
    assert not (env.control / "notes").exists()
