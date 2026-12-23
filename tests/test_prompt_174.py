"""Prompt 174 (fractals session 14): `read picks` is compact (a line a row); a manifest's
`on_pick` command runs after each save, its output with the picks; `read kept` reads an
item's kept text files and nothing else ignored; every op a warning names has a vocab row."""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from test_picker import REF, post_save, send, write_manifest  # noqa: E402

from conductor import inbox, on_pick, picker, picks, planner_read, session, state  # noqa: E402
from conductor.util import read_text  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def sweep(on_pick_cmd: str | None = None) -> dict:
    data = {"name": "art_alts", "title": "Sweep",
            "rows": [{"id": "hero", "label": "Hero", "kind": "many",
                      "options": [{"key": "h1", "image": "a.png"}, {"key": "h2", "image": "b.png"}]},
                     {"id": "logo", "label": "Logo",
                      "options": [{"key": "current", "image": "c.svg"}, {"key": "2", "image": "../art/d.png"}]},
                     {"id": "bg", "label": "Background", "kind": "many",
                      "options": [{"key": "b1", "image": "a.png"}]},
                     {"id": "trim", "label": "Trim", "kind": "many", "default": ["t1"],
                      "options": [{"key": "t1", "image": "a.png"}]}]}
    if on_pick_cmd:
        data["on_pick"] = on_pick_cmd
    return data


def test_read_picks_is_a_line_a_row_with_files_and_json_on_request(env):
    write_manifest(env.repo, sweep())
    manifest = picks.load_manifest(env.cfg, REF)
    picks.save_choices(env.control, manifest, {"rows": [
        {"id": "hero", "keys": ["h2", "h1"], "note": "warmer\nand bigger"}, {"id": "logo", "key": "current"},
        {"id": "bg", "keys": []}, {"id": "trim", "keys": []}]})
    text, err = planner_read.read(env.cfg, "picks", "art_alts")
    lines = text.splitlines()
    assert not err and lines[0].startswith('art_alts: "Sweep" · saved ')
    assert lines[0].endswith("· 3 picks in 2 of 4 rows, 2 changed, 1 notes")
    assert lines[1] == f"manifest {REF}"
    assert "hero: h1, h2 · warmer\n  and bigger" in text                      # the note whole
    assert "logo: current (keeps current)" in lines and "trim: none (default dropped)" in lines
    assert lines[-1] == "nothing picked (1): bg"
    text, _ = planner_read.read(env.cfg, "picks", "art_alts", fields="files")
    assert "logo: current (picks/c.svg) (keeps current)" in text and "fields=" not in text
    data = json.loads(planner_read.read(env.cfg, "picks", "art_alts", section="json")[0])
    assert data["rows"][1]["file"] == "picks/c.svg"                          # the saved file as before


def test_a_save_runs_on_pick_and_its_output_comes_with_the_picks(env, monkeypatch):
    monkeypatch.setattr(picker.webbrowser, "open", lambda url: True)
    (env.repo / "tally.py").write_text(
        "import json, os, sys\nd = json.load(open(sys.argv[1], encoding='utf-8'))\n"
        "print('kept', sum(len(r.get('keys', [])) for r in d['rows']), os.path.basename(os.getcwd()))\n"
        "print('env', os.environ['CONDUCTOR_CHOICES'] == os.path.abspath(sys.argv[1]))\n", encoding="utf-8")
    write_manifest(env.repo, sweep(f'"{Path(sys.executable).as_posix()}" tally.py {{choices}}'))
    send(env, f"pick: {REF}")
    rows = [{"id": "hero", "keys": ["h1"]}, {"id": "logo", "key": "2"}, {"id": "bg", "keys": []},
            {"id": "trim", "keys": ["t1"]}]
    assert post_save(env.d.picker, rows)[0] == 200
    env.tick_until(lambda: env.events("pick_command"))
    [ev] = env.events("pick_command")
    assert ev.detail["exit"] == 0 and not ev.detail["timed_out"], read_text(on_pick.output_path(env.control, "art_alts"))
    text, _ = planner_read.read(env.cfg, "picks", "art_alts")
    assert "## on_pick" in text and f"kept 2 {env.repo.name}" in text and "env True" in text
    assert "exit 0" in text
    assert "on_pick ran: with the picks" in "\n".join(inbox.pick_lines(env.cfg, env.d.log, state.scan(env.cfg, env.d.log)))
    assert "on_pick: exit 0, 2 lines" in inbox.describe(ev)
    rows[0]["keys"] = ["h1", "h2"]                                           # a re-save runs it again
    assert post_save(env.d.picker, rows)[0] == 200
    env.tick_until(lambda: len(env.events("pick_command")) == 2)
    assert "kept 3" in planner_read.read(env.cfg, "picks", "art_alts")[0]


def test_on_pick_waits_for_a_busy_main_checkout_and_a_timeout_is_shown(env):
    runner = on_pick.Runner(env.control, env.cfg.repos, timeout=1)
    picks.choices_path(env.control, "slow").parent.mkdir(exist_ok=True)
    picks.choices_path(env.control, "slow").write_text("{}", encoding="utf-8")
    sleeper = f'"{Path(sys.executable).as_posix()}" -c "import time; time.sleep(30)"'
    runner.saved({"name": "slow", "manifest": "code/p.json", "on_pick": sleeper}, "code/001_a")
    assert runner.poll(lambda repo: "code/002_b is landing on code's main") == []
    said = on_pick.read_output(env.control, "slow")
    assert "waiting since" in said and "002_b is landing" in said and on_pick.state(said) == "waiting"
    assert runner.poll(lambda repo: None) == [] and runner.busy_repo("code")     # started
    import time
    end = time.time() + 30
    while not (done := runner.poll(lambda repo: None)) and time.time() < end:
        time.sleep(0.1)
    assert done[0]["timed_out"] and done[0]["item"] == "code/001_a" and not runner.busy_repo("code")
    assert on_pick.state(on_pick.read_output(env.control, "slow")) == "TIMED OUT"


def test_read_kept_lists_and_reads_an_items_kept_files_and_nothing_else_ignored(env):
    kept = env.cfg.state_dir / "kept" / "code" / "005_blind"
    kept.mkdir(parents=True)
    (kept / "REDRAW.md").write_text("# Redraw\n\nRun it.\n", encoding="utf-8")
    (kept / "img.png").write_bytes(b"\x89PNG")
    out = env.repo / "out" / "keep" / "006_table"
    out.mkdir(parents=True)
    (out / "table.txt").write_text("a 1\nb 2\n", encoding="utf-8")
    (env.repo / "out" / "other.txt").write_text("secret\n", encoding="utf-8")
    text, err = planner_read.read(env.cfg, "kept", "")
    assert not err and "- code/005_blind: .conductor/kept/code" in text and "- code/006_table: code/out/keep" in text
    text, err = planner_read.read(env.cfg, "kept", "5")
    assert not err and "REDRAW.md (" in text and "img.png" in text
    assert planner_read.read(env.cfg, "kept", "5/REDRAW.md") == ("# Redraw\n\nRun it.", False)
    assert planner_read.read(env.cfg, "kept", "code/006_table/table.txt") == ("a 1\nb 2", False)
    assert "is an image" in planner_read.read(env.cfg, "kept", "5/img.png")[0]
    assert planner_read.read(env.cfg, "kept", "6/../../other.txt")[1]               # can't climb out
    assert planner_read.read(env.cfg, "kept", "6/other.txt")[1]
    text, err = planner_read.read(env.cfg, "repo", "code/out/other.txt")
    assert err and "only tracked files read" in text and "`kept`" not in text
    text, err = planner_read.read(env.cfg, "repo", "code/out/keep/006_table/table.txt")
    assert err and 'reads by `kept`: name="code/006_table/table.txt"' in text


def test_every_op_a_warning_or_digest_names_has_a_vocab_row():
    src = "\n".join(read_text(p) for p in (ROOT / "src" / "conductor").glob("*.py"))
    named = set(re.findall(r"\*\*due\*\* ([a-z]+ [a-z]+):", src)) | set(re.findall(r"\((fold state)\)", src))
    named |= {"trim state", "split state", "doc trim"}           # session.size_line's `trim` argument
    assert {"fold state", "trim habits"} <= named
    docs = read_text(ROOT / "planner-vocab.md") + read_text(ROOT / "planner.md")
    assert not [op for op in sorted(named) if f"**{op}**" not in docs]
    assert "(fold state)" in session.state_warning({"state_kb": 20, "fold": ["*Plan*: x"]})


def test_fields_names_a_field_no_record_has():
    from conductor.planner_json import json_fields
    text, err = json_fields('[{"id": 1, "score": 2}, {"id": 2, "tier": "a"}]', "x.json", "id, cost, tier")
    assert not err and text.endswith("\n\nno record has cost; their fields: id, score, tier")
    assert "no record has" not in json_fields('[{"id": 1}]', "x.json", "id")[0]


def test_edit_state_takes_bullets_sent_as_a_json_string_and_refuses_a_wrong_shape():
    import pytest
    from conductor.planner_edit import Refused, op_list
    assert op_list({"bullets": '[{"op": "delete", "match": "x"}]'}, "bullets") == [{"op": "delete", "match": "x"}]
    assert op_list({"bullets": {"op": "delete", "match": "x"}}, "bullets") == [{"op": "delete", "match": "x"}]
    assert op_list({}, "edits") == []
    with pytest.raises(Refused, match=r'`bullets` is a list of objects, like \[\{"op": "delete"'):
        op_list({"bullets": "delete the x line"}, "bullets")
    with pytest.raises(Refused, match="`sections` is a list of objects"):
        op_list({"sections": ["Plan"]}, "sections")
