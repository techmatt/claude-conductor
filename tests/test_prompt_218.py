"""Prompt 218: a wait written beside another is timed from its own start and a hung one is first
ended by a message (helium-hustle 545 lost its tools to a healthy farm wait), an `append` under a
`### ` heading, the project's own maintenance thresholds in the digest, a retro that can farm,
run logs rotated, a cited kept folder outliving the newest three."""

import json
import os
import time

import pytest

from conductor import kept, planner_edit, runlog, session, talk, targets
from test_prompt_155 import _result_line, _wait_lines


def test_of_two_waits_in_one_message_the_first_open_one_is_timed(tmp_path):
    log = tmp_path / "x.log"
    use = _wait_lines("a", 1200).splitlines()
    later = _wait_lines("b", 0).splitlines()[0]             # written with the first, not begun
    log.write_text("\n".join([use[0], later, use[1]]) + "\n", encoding="utf-8")
    assert runlog.open_wait(log)["id"] == "a"
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(_result_line("a"))
    assert runlog.open_wait(log) == {"id": "b", "tool": "mcp__conductor__wait_for", "seconds": 0.0}


PAGED = "# Paged\n\n## Fleet\n\n### Waves (3)\n- a\n\n### Ships\n- b\n\n## Other\n\n### Twice\n- c\n\n### Twice\n- d\n"


def test_an_append_lands_under_a_unique_sub_heading():
    pairs, whole, did = planner_edit.append_edits("paged.md", PAGED, "- new", "### Waves")
    old, new = pairs["paged.md"][0]
    assert not whole and did == "append to *Waves (3)*"
    assert "### Waves (3)\n- a\n- new\n\n### Ships" in PAGED.replace(old, new, 1)
    pairs, _, _ = planner_edit.append_edits("paged.md", PAGED, "- new", "Ships")        # no `## Ships`: the `### ` one
    old, new = pairs["paged.md"][0]
    assert "- b\n- new\n\n## Other" in PAGED.replace(old, new, 1)
    with pytest.raises(planner_edit.Refused, match="2 `### ` sections"):
        planner_edit.append_edits("paged.md", PAGED, "- new", "Twice")
    with pytest.raises(planner_edit.Refused, match="no `## ` section"):
        planner_edit.append_edits("paged.md", PAGED, "- new", "Nowhere")


def test_the_digest_quotes_a_projects_own_threshold(tmp_path):
    (tmp_path / "state.md").write_text(
        "# s\n\n## Maintenance\n\nLast run: 12. Triggers: **general cleanup** after ~15 items.\n\n"
        "- Last ran in the digest. General cleanup: after ~20 feature items (Matt).\n- bug hunt 036 (2026-12-24).\n"
        "- Wallpapers: bug hunt due.\n", encoding="utf-8")
    out = session.maintenance_due(tmp_path)
    assert out[0] == "From `state.md`:" and out[1].startswith("Triggers: **general cleanup** after ~15")
    assert any("General cleanup: after ~20 feature items (Matt)." in ln for ln in out)
    assert any("bug hunt due" in ln for ln in out) and not any("036" in ln for ln in out)


def test_a_due_retro_of_an_item_that_farmed_can_farm(env):
    env.d.log.append("start", item="code/001_a", remote=True)
    env.d.log.append("start", item="code/002_b")
    assert session.farmed(env.d.log, "code/001_a") and not session.farmed(env.d.log, "code/002_b")


def test_a_refused_shell_call_says_nothing_ran():
    event = {"tool_name": "Bash", "tool_input": {"command": "echo a > out/x.py && sed -i s/a/b/ y.py"}}
    why = json.loads(talk.pre_hook(event, 60, []))["hookSpecificOutput"]["permissionDecisionReason"]
    assert "refused" in why and "Nothing in this call ran" in why


def test_a_run_log_past_the_cap_moves_aside_once(tmp_path, monkeypatch):
    monkeypatch.setattr(targets, "LOG_CAP", 3)
    log = tmp_path / "run-game.log"
    targets.rotate(log)                                     # none yet
    log.write_text("abc", encoding="utf-8")
    targets.rotate(log)
    assert log.exists()
    log.write_text("abcd", encoding="utf-8")
    targets.rotate(log)
    assert not log.exists() and (tmp_path / "run-game.log.1").read_text(encoding="utf-8") == "abcd"


def test_a_kept_folder_a_report_names_outlives_the_newest_three(env):
    base = kept.root(env.cfg, "code")
    for n in range(1, 7):
        d = base / f"00{n}_x"
        d.mkdir(parents=True)
        (d / "t.txt").write_text("x", encoding="utf-8")
        at = time.time() - (10 - n) * 3600 - (9 * 86400 if n == 1 else 0)
        os.utime(d, (at, at))
    for n in (1, 2):                                        # 1 is named too, but over a week old
        (env.control / "reports" / f"code__00{n}_x.md").write_text(
            f"status: done\n\nTables: `{(base / f'00{n}_x').as_posix()}/t.txt`\n", encoding="utf-8")
    assert kept.prune(env.cfg, "code") == ["003_x", "001_x"]
    text = kept.section(env.cfg, "code")
    assert "006_x" in text and "002_x" not in text          # the prompt still lists three
