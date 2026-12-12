"""Prompt 161: remote-farm follow-ups from helium-hustle 187. Here: a flag edit keeps a stage
(5) and a case-range project's ledger and preamble (3). The same-box cap (1) is in
`test_remote_cores.py`, the launch note (2) and the cold bundle (4) in `test_remote_161.py`."""

import json

import pytest

from conductor import executor, items, kept
from conductor.items import Item


def _write(path, meta: str, body: str = "Do it.\n"):
    path.write_text(f"---\nrepo: code\n{meta}---\n{body}", encoding="utf-8")
    return path


def test_a_flag_the_stage_does_not_read_keeps_its_hash_and_anything_else_changes_it(tmp_path):
    p = tmp_path / "001_x.md"
    base = items.stage_hash(_write(p, "max_hours: 2\n"))
    srec = {"item_hash": None, "stage_hash": base}
    for meta in ("max_hours: 2\naudit: true\n", "max_hours: 2\nafter_red: continue\nlocks: [db]\n",
                 "needs_planner: true\nmax_hours: 2\ndepends_on: [000_a]\nalongside: docs only\n"):
        assert items.stage_hash(_write(p, meta)) == base and items.stage_kept(p, srec), meta
    for meta, body in (("max_hours: 3\n", "Do it.\n"), ("max_hours: 2\n", "Do more.\n"),
                       ("max_hours: 2\nremote: true\n", "Do it.\n")):
        _write(p, meta, body)
        assert items.stage_hash(p) != base and not items.stage_kept(p, srec), meta
    assert not items.stage_kept(p, {"item_hash": "old"})        # a record from before 161: bytes only


@pytest.mark.slow
def test_adding_audit_after_staging_keeps_the_stage(env):
    """helium-hustle 185: `audit: true` added after staging discarded a finished stage."""
    env.queue("001_long", env.hold())
    env.queue("002_next", "FAKE commit b.txt b")
    env.tick_until(lambda: env.events("staged"))
    env.queue("002_next", "FAKE commit b.txt b", audit="true")
    env.tick_until(lambda: env.events("edited"))
    [edited] = env.events("edited")
    assert edited.detail["staged"] is False and edited.detail["stage_kept"] is True
    assert not any("stage discarded" in e.detail.get("note", "") for e in env.events("warning"))
    env.release()
    env.tick_until(lambda: env.finished("code/002_next"))
    [stage] = env.events("stage")
    start = env.d.log.last("start", item="code/002_next")
    assert start.detail["resumed"] and start.detail["session_id"] == stage.detail["session_id"]
    env.d.write_inbox(force=True)
    assert "its stage is kept" in (env.control / "inbox.md").read_text(encoding="utf-8")


def _remote(env, extra: str = "") -> None:
    toml = env.control / "conductor.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + '\n[remote]\nnative = ["sim", "{first}", "{count}", "{out}"]\n'
                    f'fingerprint = ["sim", "fp"]\ntoken = "t"\n{extra}', encoding="utf-8")


def _preamble(env) -> str:
    from datetime import datetime
    item = Item("code", "009_x", env.control / "queue" / "code" / "009_x.md", num=9,
                body="Freeze the gate. " * 400)           # long: the full preamble, which has the line
    return executor.build_prompt(env.d.cfg, item, executor.RunPaths.for_item(env.cfg, item), 1.0,
                                 datetime(2026, 11, 30, 9), {"worktree": None, "branch": None, "base": None})


def test_a_case_range_project_drops_the_seed_ledger_line_and_its_kept_reads_say_cases(env):
    assert "seed ledger" not in _preamble(env)                                 # 180: the repo has none
    from conftest import add_seed_ledger
    add_seed_ledger(env.repo)
    assert "take them in the repo's seed ledger" in _preamble(env)             # no [remote]: seeds
    _remote(env, 'range = "cases"\n')
    text = _preamble(env)
    assert "posts a freeze line" in text and "seed ledger" not in text
    from conductor import remote
    from conductor.remote import client, settings
    r = settings.load(env.control)
    assert r.range == "cases" and remote.farms_cases(env.control)
    (kept.root(env.d.cfg, "code") / "185_farm").mkdir(parents=True)
    (kept.root(env.d.cfg, "code") / "185_farm" / "plans.json").write_text("{}\n", encoding="utf-8")
    import os
    os.environ[settings.ITEM_VAR] = "code/185_farm"
    try:
        client.note_seeds(r, 0, 360, ["--axis", "tier"])
    finally:
        del os.environ[settings.ITEM_VAR]
    assert json.loads((r.state / client.SEEDS).read_text(encoding="utf-8"))["range"] == "cases"
    rows = kept.section(env.d.cfg, "code")
    assert "cases farmed: 0-359 (--axis tier)" in rows and "seeds spent" not in rows


def test_range_takes_seeds_or_cases_only(env):
    from conductor.remote import settings
    _remote(env, 'range = "games"\n')
    with pytest.raises(settings.RemoteError, match="range"):
        settings.load(env.control)
