"""Prompt 202: a review in one call, long pages from the top, declared data, an item's `config:`,
no stage before a dependency lands, rows left unanswered, and *Done when* numbers."""

import json
from datetime import timedelta

import pytest

from conductor import config, executor, items, parts, picks, planner_read, questions, repo_config, review, state, talk
from conductor.util import now, read_text, stamp

from test_needs_pick import picker, save
from test_planner_mcp import alive, call


def scanned(env):
    return state.scan(env.d.cfg, env.d.log)


def finish(env, name: str, report: str) -> None:
    env.d.log.append("finish", item=f"code/{name}", repo="code", status="done", report_status="done", reasons=[])
    path = executor.RunPaths.for_name(env.d.cfg, "code", name).report
    path.parent.mkdir(exist_ok=True)
    path.write_text(report, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- A1, A2: the review in its receipt
LONG = "status: done\n\n## Findings\n\n" + "a line of findings\n" * 500 + "\n## For Matt\n\nPick a colour.\n"


@pytest.mark.slow
def test_a_review_signal_returns_the_review_itself(env):
    finish(env, "001_a", "status: done\n\nthe first report\n")
    finish(env, "002_b", "status: done\n\nthe second report\n")
    alive(env)
    text, err = call(env, "signal", {"lines": ["review: all"]})
    assert not err and text.startswith("accepted")
    assert "the first report" in text and "the second report" in text
    [ev] = env.events("review")
    assert ev.detail["which"] == "all" and ev.detail["items"] == ["code/001_a", "code/002_b"]
    # Process one, and the next comes with the same call
    text, err = call(env, "signal", {"lines": ["reviewed: code/001_a", "review: next"]})
    assert not err and "the second report" in text and "the first report" not in text
    assert "1 due, this the oldest" in text and "\ncode:\n  idle" in text
    assert env.events("review")[-1].detail["which"] == "next" and env.events("review")[-1].item == "code/002_b"
    text, err = call(env, "signal", {"lines": ["review: nowhere/001"]})
    assert "the second report" not in text


def test_review_next_is_whole_when_short_brief_when_long_and_names_open_questions(env, tmp_path):
    def bundle():
        return review.render(env.d.cfg, scanned(env), "signals/x", root=tmp_path, log=env.d.log, due_next=True)
    assert bundle().items == [] and "- none" in bundle().text
    finish(env, "001_a", "status: done\n\n## Findings\n\nshort and whole\n")
    finish(env, "002_b", LONG)
    questions.create(env.control, "code/002_b", "Which colour?", ["red"], "red", False, 30, design=True)
    text = bundle().text
    assert bundle().items == ["code/001_a"] and "short and whole" in text and "2 due" in text
    assert "## Questions" in text and "> Which colour?" in text and "## Conductor reports" not in text
    env.d.log.append("reviewed", item="code/001_a", repo="code", status="done",
                     finish=env.finished("code/001_a").id)
    text = bundle().text
    assert bundle().items == ["code/002_b"] and "Pick a colour." in text
    assert text.count("a line of findings") < 100 and "Findings" in text


# ---------------------------------------------------------------- A3, A4: long pages, declared data
def test_a_page_over_the_cap_gives_its_sections_and_its_top():
    page = "# Guide\n\nThe opening.\n\n" + "".join(
        f"## Part {n}\n\n" + f"text of part {n} here\n" * 60 + "\n" for n in range(12))
    text, err = planner_read.doc_read(page, "code/docs/guide.md", "", 1, "")
    assert not err and len(text.encode("utf-8")) <= planner_read.CAP
    assert "- Part 11 (" in text and "The opening." in text and "text of part 0 here" in text
    assert "stopping inside *Part " in text and "text of part 11 here" not in text
    text, _ = planner_read.doc_read(page, "code/docs/guide.md", "Part 11", 1, "")
    assert "text of part 11 here" in text
    middling = "# Guide\n\n" + "## One\n\n" + "a line of it\n" * 450       # past SMALL_DOC, under the cap
    text, _ = planner_read.doc_read(middling, "code/docs/guide.md", "", 1, "")
    assert text.count("a line of it") == 450


def test_only_declared_data_reads(env, tmp_path):
    drive = tmp_path / "drive"
    (drive / "sub").mkdir(parents=True)
    (drive / "progress.json").write_text('{"level": 7, "runs": [{"id": "a", "s": 3}]}', encoding="utf-8")
    (drive / "art.png").write_bytes(b"\x89PNG\0")
    (tmp_path / "secret.txt").write_text("no", encoding="utf-8")
    toml = read_text(env.control / "conductor.toml") + f'\n[data]\nsave = "{drive.as_posix()}"\n'
    cfg = config.parse(env.control, toml)

    def read(name, **kw):
        return planner_read.read(cfg, "data", name, **kw)
    assert "- save: " in read("")[0]
    listing, err = read("save")
    assert not err and "- progress.json (43 bytes" in listing and "- sub/" in listing
    assert read("save/progress.json")[0].count('"level": 7') == 1
    assert "3" in read("save/progress.json", fields="s", records="runs")[0]
    for bad in ("save/../secret.txt", "other/x", "save/art.png", "save/none.txt", "save/C:/x"):
        text, err = read(bad)
        assert err and "no\n" not in text, bad
    assert "declares no data" in planner_read.read(env.cfg, "data", "")[0]
    with pytest.raises(config.ConfigError, match=r"\[data\]"):
        config.parse(env.control, toml.replace("save =", '"a/b" ='))


# ---------------------------------------------------------------- B5: `config:` set as the item lands
RUN = {"dev": {"command": "npm run dev", "url": "http://localhost:5260"}}


@pytest.mark.parametrize("repos", ['[repos]\ncode = "../code"   # the app\n',
                                   '[repos]\ncode = { path = "../code", push = true }\n',
                                   '[repos.code]\npath = "../code"\npush = true\n\n[defaults]\nmax_hours = 1\n'])
def test_config_goes_into_either_form_of_the_repo_table_and_keeps_the_rest(repos):
    text = f'project = "x"   # a comment\n\n{repos}'
    out = repo_config.updated(text, "code", {"shared": ["art/raw"], "setup": ["npm ci"], "run": RUN})
    table = config.tomllib.loads(out)
    assert table["repos"]["code"]["shared"] == ["art/raw"] and table["repos"]["code"]["setup"] == ["npm ci"]
    assert table["repos"]["code"]["path"] == "../code" and "# a comment" in out
    assert table["run"]["dev"] == {"repo": "code", **RUN["dev"]}
    assert repo_config.updated(out, "code", {"shared": ["art/raw"], "run": RUN}) == out          # all there
    with pytest.raises(config.ConfigError, match="already set otherwise"):
        repo_config.updated(out, "code", {"setup": ["other"]})


@pytest.mark.parametrize("value, why", [
    ("{write_roots: ['C:/']}", "may set only shared, setup, run"),
    ("{executor: {args: [--x]}}", "may set only"),
    ("{setup: npm ci}", "setup must be a list"),
    ("{run: {dev: {command: x, cwd: 'C:/'}}}", "run.dev may set only"),
    ("[]", "must be a table"),
])
def test_config_refuses_anything_but_its_keys(env, value, why):
    path = env.queue("001_x", "do it", config=value)
    assert any(why in e for e in items.parse(path, "code").errors)


def test_config_that_would_not_load_holds_the_item_before_it_runs(env):
    env.queue("001_x", "FAKE report done", config="{shared: ['../../elsewhere']}")
    env.d.tick()
    env.d.tick()
    assert not env.events("start")
    assert "`config`" in state.decide(env.d.cfg, scanned(env))["code"].reason


@pytest.mark.slow
def test_a_landed_items_config_is_set_before_the_next_item_starts(env):
    env.queue("001_import", "FAKE commit a.txt a\nFAKE report done",
              config=json.dumps({"setup": ["git --version"], "run": RUN}))
    env.queue("002_next", "FAKE report done", depends_on="[1]")
    env.tick_until(lambda: env.finished("code/002_next"))
    assert env.d.cfg.opts("code").setup == ["git --version"] and "dev" in env.d.cfg.targets
    [reload] = env.events("config_reload")
    assert env.finished("code/001_import").id > reload.id
    assert reload.id < env.d.log.last("start", item="code/002_next").id
    assert any(e.item == "code/002_next" for e in env.events("setup"))              # its setup ran
    prompt = read_text(executor.RunPaths.for_name(env.d.cfg, "code", "001_import").prompt)
    assert '- `[repos.code]` setup = ["git --version"]' in prompt
    assert not env.events("tamper") and not env.events("drift")


@pytest.mark.slow
def test_a_red_items_config_is_not_set(env):
    env.queue("001_import", "FAKE commit a.txt a\nFAKE report red", config="{setup: ['git --version']}")
    env.tick_until(lambda: env.finished("code/001_import"))
    assert not env.d.cfg.opts("code").setup and not env.events("config_reload")


# ---------------------------------------------------------------- B6: stages
@pytest.mark.slow
def test_no_stage_while_a_dependency_has_not_landed(env):
    env.queue("001_long", env.hold())
    env.queue("002_next", "FAKE report done", depends_on="[1]")
    env.tick_until(lambda: env.events("start"))
    for _ in range(5):
        env.d.tick()
    d = state.decide(env.d.cfg, scanned(env))["code"]
    assert d.action == "wait" and not env.events("stage")       # `repo busy` alone would stage
    env.release()
    env.tick_until(lambda: env.finished("code/002_next"))


@pytest.mark.slow
def test_a_stage_is_made_again_when_its_repos_setup_changes(env):
    env.queue("001_long", env.hold())
    env.queue("002_next", "FAKE report done")
    env.tick_until(lambda: env.events("staged"))
    req = env.control / "requests" / "setup"
    req.mkdir(parents=True)
    text = read_text(env.control / "conductor.toml").replace(
        'code = "../code"', 'code = { path = "../code", setup = ["git --version"] }')
    (req / "conductor.toml").write_text(text, encoding="utf-8", newline="\n")
    (req / "request.md").write_text("---\ntargets: [conductor.toml]\nmessage: setup\n---\n", encoding="utf-8")
    env.tick_until(lambda: len(env.events("staged")) == 2)
    assert any("`shared` or `setup` changed" in e.detail["note"] for e in env.events("warning"))
    env.release()
    env.tick_until(lambda: env.finished("code/002_next"))


# ---------------------------------------------------------------- C8: a row he left alone
def test_an_unanswered_row_is_saved_read_and_sent_as_not_answered(env):
    manifest = picker(env)
    data = save(env, manifest, hero=None, logo="current", note="")
    hero, logo = data["rows"]
    assert (hero["key"], hero["answered"], hero["changed"]) == (None, False, False) and "file" not in hero
    assert logo["answered"] is True and logo["changed"] is False
    assert data["unanswered"] == 1 and data["changed"] == 0
    text = planner_read.read(env.cfg, "picks", "art_alts")[0]
    assert "not answered (1): hero" in text and "logo: current (keeps current)" in text
    prompt = picks.section(env.cfg, ["art_alts"])
    assert "(`hero`): not answered" in prompt and "is no choice, not even to keep the current one" in prompt
    assert picks.applied(manifest, data)["rows"][0]["key"] is None


def test_choices_saved_before_keep_their_meaning(env):
    manifest = picker(env)
    data = save(env, manifest, hero="current", note="")
    for r in data["rows"]:
        del r["answered"]
    path = picks.choices_path(env.control, "art_alts")
    path.write_text(json.dumps(data), encoding="utf-8")
    assert [r["key"] for r in picks.applied(manifest, picks.load_choices(env.control, "art_alts"))["rows"]] == \
        ["current", "current"]
    assert "hero: current (default)" in planner_read.read(env.cfg, "picks", "art_alts")[0]
    assert "not answered" not in picks.section(env.cfg, ["art_alts"])


# ---------------------------------------------------------------- D9, D12
def test_no_revisit_of_a_bar_held_by_a_default_that_overrides_the_prompt(tmp_path):
    report = tmp_path / "reports" / "001_x_report.md"
    (tmp_path / "running" / "code").mkdir(parents=True)
    (tmp_path / "running" / "code" / "001_x.run.json").write_text(json.dumps({
        "item": "code/001_x", "repo": "code", "name": "001_x", "report": str(report),
        "deadline": stamp(now() + timedelta(hours=2))}), encoding="utf-8")
    event = {"tool_name": "Write", "tool_input": {"file_path": str(report), "content": "status: partial\n"}}
    questions.create(tmp_path, "code/001_x", "default overrides prompt: the bar is 60%\n\nLeave the bar?",
                     ["leave", "meet"], "leave", False, 30, design=True)
    assert talk.hook(tmp_path, "code/001_x", event) is None
    other = questions.create(tmp_path, "code/001_x", "Defer the rescale?", ["defer"], "defer", False, 30, design=True)
    said = talk.hook(tmp_path, "code/001_x", event)
    assert f"design question `{other.id}`" in said                  # 133's nudge stands for the rest


PARTS = "1. Build it.\n2. Test it.\n"


@pytest.mark.parametrize("body, want", [
    (PARTS + "\n## Done when\n\n1. a\n2. b\n3. c\n", [1, 2]),
    (PARTS + "\n**Done when**\n1. a\n2. b\n3. c\n", [1, 2]),
    (PARTS + "\nDone when:\n1. a\n2. b\n3. c\n\n## More\n\n3. A third part.\n", [1, 2, 3]),
    ("Fix the gate.\n\n## Done when\n\n1. a\n2. b\n", [1, 2]),                      # the only list
    ("1. Build it.\nDone when: it builds.\n2. Test it.\n", [1, 2]),                 # a sentence, no heading
    ("1. Build it.\n**Done when**: \n- it builds\n2. Test it.\n3. Ship it.\n", [1, 2, 3]),
])
def test_numbers_under_done_when_are_not_parts(body, want):
    assert parts.prompt_parts(body) == want
