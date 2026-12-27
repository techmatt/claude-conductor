"""Prompt 172: `match` finds a paragraph; `read` of an item's progress notes, its prompt and
any tracked control file; `extend:` moves a running item's kill time; a run's prompt after
compaction; a heredoc's path through a variable set in the same command; a prompt's own
"aim for about N hours" as the outline's target."""

import json
import subprocess
from datetime import timedelta

import pytest

from conductor import executor, planner_match, planner_read, rules, talk
from conductor.util import parse_stamp, read_text

PROSE = ("# Production\n\nIntro line.\n\n## Rules\n\n**Production** runs while the bar does.\n"
         "**Shipments raise output** (Matt): one of its\nsources is `1 + launch_bonus_max × N`, a bonus.\n"
         "**The shipyards** build ships.\n\n## Params\n\n- `cap`: 4\n\nThe launch_bonus_half is 3.\n")


def test_match_falls_back_to_the_paragraph_under_its_heading_and_a_miss_says_nowhere():
    text, err = planner_match.bullet_read(PROSE, "launch_bonus_max", "rules/production.md")
    assert (text, err) == ("(rules/production.md › Rules, line 8)\n**Shipments raise output** (Matt): one of its\n"
                           "sources is `1 + launch_bonus_max × N`, a bonus.", False)
    text, err = planner_match.bullet_read(PROSE, "launch_bonus", "rules/production.md")
    assert not err and text.startswith("2 paragraphs in rules/production.md hold 'launch_bonus', each whole")  # 198
    assert "(rules/production.md › Rules, line 8)\n**Shipments raise output**" in text
    assert "(rules/production.md › Params, line 16)\nThe launch_bonus_half is 3." in text
    assert planner_match.bullet_read(PROSE, "cap", "p.md")[0].endswith("- `cap`: 4")     # bullets as before
    assert planner_match.bullet_read(PROSE, "absent words", "p.md") == ("'absent words' is nowhere in p.md", True)
    # a heading alone holds the paragraph after it
    assert planner_match.bullet_read(PROSE, "Intro", "p.md") == ("(p.md, line 1)\n# Production\n\nIntro line.", False)
    assert planner_match.bullet_read(PROSE, "params", "p.md") == ("(p.md, line 12)\n## Params\n\n- `cap`: 4", False)


def test_progress_reads_the_last_notes_whole_with_their_reply_tags(env):
    for n in range(12):
        env.d.log.append("progress", item="code/001_a", note=f"note {n} " + "x" * 300,
                         **({"reply_to": 77} if n == 11 else {}))
    env.d.log.append("progress", item="code/001_a", outline=[{"title": "Build", "eta": "5:00pm"}])
    text, err = planner_read.read(env.cfg, "progress", "1")
    lines = text.splitlines()
    assert not err and lines[0] == "code/001_a: progress, the last 10 of 13"
    assert "(reply to #77): note 11 " + "x" * 300 in lines[-2] and "outline 0/1" in lines[-1]
    assert planner_read.read(env.cfg, "progress", "9")[1]
    assert planner_read.read(env.cfg, "progress", "1", match="x")[1]


@pytest.mark.slow
def test_item_reads_front_matter_prompt_amendments_and_staging_questions(env):
    env.queue("001_a", "# Goal\n\nDo the thing.\n" + env.hold(), max_hours=2)
    env.queue("002_b", "Queued work.\nFAKE report done")
    env.tick_until(lambda: env.events("start"))
    env.d.log.append("amended", item="code/001_a", text="Also do X.", by="planner", state="running")
    env.d.log.append("staged", item="code/002_b", questions=["Which colour? (default: blue)"])
    text, err = planner_read.read(env.cfg, "item", "1")
    assert not err and text.startswith("# code/001_a: running since ")
    assert "max_hours: 2" in text and "Do the thing." in text and "by planner, while running: Also do X." in text
    text, err = planner_read.read(env.cfg, "item", "002_b")
    assert not err and "queued (queue/code/002_b.md)" in text and "## Staging questions" in text and "blue" in text
    assert planner_read.read(env.cfg, "item", "1", section="Amendments")[0].startswith("## Amendments")
    assert planner_read.read(env.cfg, "item", "7") == ("no held, queued, staged, running or finished item '7'", True)
    env.release()
    env.tick_until(lambda: env.finished("code/001_a"))
    assert planner_read.read(env.cfg, "item", "1")[0].startswith("# code/001_a: finished done ")


def test_file_reads_any_tracked_control_file_with_section_and_match(env):
    (env.control / "balance-study.md").write_text("# Study\n\n## Runs\n\nThe d0 rate held at 88.\n", encoding="utf-8")
    subprocess.run(["git", "add", "balance-study.md"], cwd=env.control, check=True)
    subprocess.run(["git", "commit", "-qm", "study"], cwd=env.control, check=True)
    assert planner_read.read(env.cfg, "file", "balance-study.md")[0].startswith("# Study")
    assert planner_read.read(env.cfg, "file", "balance-study.md", match="d0 rate") == (
        "(balance-study.md › Runs, line 5)\nThe d0 rate held at 88.", False)
    assert planner_read.read(env.cfg, "file", "balance-study.md", section="Runs")[0].startswith("## Runs")
    text, err = planner_read.read(env.cfg, "file", "inbox.md")
    assert err and "is not a tracked control file; tracked: " in text and "state.md" in text


@pytest.mark.slow
def test_extend_replaces_a_running_items_limit_and_tells_it(env):
    env.queue("001_a", "FAKE until-message 60\nFAKE report done", max_hours=1)
    env.queue("002_b", "FAKE until-message 60\nFAKE report done", alongside="other files")
    env.tick_until(lambda: "code/001_a" in env.d.runs and env.d.runs["code/001_a"].rec.get("phase") == "exec")
    was = parse_stamp(env.d.runs["code/001_a"].rec["deadline"])
    env.signal("planner-1.signal", "by: planner\nextend: 001 3")
    env.tick_until(lambda: env.events("extend"))
    rec = json.loads(read_text(env.control / "running" / "code" / "001_a.run.json"))
    assert parse_stamp(rec["deadline"]) - was == timedelta(hours=2) and rec["max_hours"] == 3
    [tell] = [t for t in env.events("tell") if t.detail.get("extend")]
    assert "your time limit is now 3h (was 1h)" in tell.detail["text"]
    got = read_text(env.control / "receipts" / "signals" / "planner-1.md")
    assert "code/001_a's limit is now 3h (was 1h; the hours replace the limit): killed at" in got
    env.tick_until(lambda: env.finished("code/001_a"))
    assert "your time limit is now 3h" in read_text(env.control / "reports" / "code__001_a.md")


def test_extend_refuses_an_item_with_no_limit_or_not_running_and_a_bad_form(env):
    env.queue("001_a", env.hold())
    env.tick_until(lambda: env.events("start"))
    env.signal("planner-1.signal", "by: planner\nextend: 001 3")
    env.signal("planner-2.signal", "by: planner\nextend: 005 3")
    env.signal("planner-3.signal", "by: planner\nextend: 001 lots")
    env.tick_until(lambda: (env.control / "receipts" / "signals" / "planner-3.md").exists())
    env.d.tick()
    assert "has no time limit (no `max_hours`)" in read_text(env.control / "receipts" / "signals" / "planner-1.md")
    assert "no running item '005'" in read_text(env.control / "receipts" / "signals" / "planner-2.md")
    assert "extend: expects `<item> <hours>`" in read_text(env.control / "receipts" / "signals" / "planner-3.md")
    env.release()


def test_a_compaction_names_the_runs_prompt_file(tmp_path):
    settings = json.loads(talk.hook_settings("py", tmp_path, "code/001_x"))
    [entry] = settings["hooks"]["SessionStart"]
    assert entry["matcher"] == "compact" and entry["hooks"][0]["args"][2] == "compact"
    out = json.loads(talk.compacted(tmp_path, "code/001_x"))["hookSpecificOutput"]
    assert out["hookEventName"] == "SessionStart" and "code__001_x.prompt.md" in out["additionalContext"]
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "code__001_x.stage.prompt.md").write_text("x", encoding="utf-8")
    (tmp_path / "reports" / "code__001_x.amend.md").write_text("x", encoding="utf-8")
    text = json.loads(talk.compacted(tmp_path, "code/001_x"))["hookSpecificOutput"]["additionalContext"]
    assert "code__001_x.stage.prompt.md` (the prompt as staged)" in text and "code__001_x.amend.md" in text


def test_a_heredoc_path_through_a_variable_set_in_the_command_resolves():
    ok = 'K=out/138/scores; mkdir -p "$K"\ncat > "$K/x.json" <<\'EOF\'\n{}\nEOF'
    assert rules.shell_edit(ok) is None
    assert rules.shell_edit('export K="out/138"\ncat > ${K}/x.json <<EOF\n{}\nEOF') is None
    assert rules.shell_edit("K=out/138\npython - <<PY\nopen('$K/x.json', 'w').write('1')\nPY") is None
    # never outside out/: a value outside it, one naming a variable or a command, or an env prefix
    for cmd in ('K=src; cat > "$K/x.py" <<EOF\nx\nEOF', 'K=$HOME/out; cat > "$K/x" <<EOF\nx\nEOF',
                'K=$(pwd)/out; cat > "$K/x" <<EOF\nx\nEOF', 'K=out/x cat > "$K/a" <<EOF\nx\nEOF',
                'K=out/../src; cat > "$K/x.py" <<EOF\nx\nEOF'):
        assert rules.shell_edit(cmd), cmd
    why = rules.shell_edit('cat > "$K/x.json" <<EOF\n{}\nEOF')
    assert why.startswith("writes a heredoc into a file, its path through a shell variable") and "write the path out" in why
    why = rules.shell_edit("python - <<'PY'\nopen('$K/x.json', 'w')\nPY")      # quoted: `$K` is literal
    assert why.startswith("runs a heredoc script that writes a file, a path through a shell variable")
    assert rules.shell_edit("K=out/x; python -c \"open('$K/a', 'w')\"")        # `-c` stays refused


def test_the_preamble_and_stage_make_a_prompts_aim_the_outlines_target():
    assert "\"aim for about N hours\") is your outline's target" in executor.time_stop()
    assert executor.time_aim() in executor.time_stop()
