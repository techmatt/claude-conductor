"""Prompt 168 (helium-hustle, Dec 5): retiring a picker keeps every picked image and moves the
rest to the repo's `_to_delete/`, purged after `to_delete_days`; `needs_pick` takes a retired
round that has saved choices; a heredoc-fed script writing only under `out/` goes through."""

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from conftest import git  # noqa: E402

from conductor import items, picks, rules, state  # noqa: E402
from conductor.preambles import texts


def art_round(root: Path, n: int, rows: list[str], folder: str = "picks") -> str:
    """`first_art_r<n>` in `<folder>/`: a row per id, options `current` (shared by every
    round) and `1`, `2` (this round's own images)."""
    base = root / folder
    base.mkdir(parents=True, exist_ok=True)
    out = []
    for rid in rows:
        (base / f"{rid}_current.png").write_bytes(b"\x89PNG-c")
        opts = [{"key": "current", "image": f"{rid}_current.png"}]
        for k in ("1", "2"):
            (base / f"{rid}_r{n}_{k}.png").write_bytes(b"\x89PNG-" + k.encode())
            opts.append({"key": k, "image": f"{rid}_r{n}_{k}.png"})
        out.append({"id": rid, "label": rid.title(), "options": opts})
    rel = f"{folder}/first_art_r{n}.json"
    (root / rel).write_text(json.dumps({"name": f"first_art_r{n}", "title": f"round {n}", "rows": out}),
                            encoding="utf-8")
    return f"code/{rel}"


def save(env, ref: str, keys: dict[str, str]) -> None:
    picks.save_choices(env.control, picks.load_manifest(env.cfg, ref),
                       {"rows": [{"id": r, "key": k} for r, k in keys.items()]})


def test_a_partial_redo_keeps_the_earlier_rounds_picks_and_moves_the_rest(env):
    r1 = art_round(env.repo, 1, ["hero", "logo", "moon"])
    env.d.log.append("finish", item="code/001_art", repo="code", status="done", pick=r1)
    save(env, r1, {"hero": "1", "logo": "2", "moon": "current"})
    r2 = art_round(env.repo, 2, ["hero"])                       # redoes one row of three
    env.d.log.append("finish", item="code/002_art", repo="code", status="done", pick=r2)
    save(env, r2, {"hero": "2"})
    env.d.retire_pickers()
    [ev] = env.events("pick_retired")
    day = picks.clock_date()
    assert ev.detail["name"] == "first_art_r1" and ev.detail["to"] == f"_to_delete/{day}/first_art_r1"
    # r1's picks stay, as does the current tile r2 still shows; nothing is deleted.
    assert set(ev.detail["kept"]) == {"picks/hero_current.png", "picks/hero_r1_1.png", "picks/logo_r1_2.png",
                                      "picks/moon_current.png"}
    assert set(ev.detail["moved"]) == {"picks/first_art_r1.json", "picks/hero_r1_2.png", "picks/logo_current.png",
                                       "picks/logo_r1_1.png", "picks/moon_r1_1.png", "picks/moon_r1_2.png"}
    for rel in ev.detail["kept"]:
        assert (env.repo / rel).exists()
    for rel in ev.detail["moved"]:
        assert not (env.repo / rel).exists() and (env.repo / ev.detail["to"] / rel).exists()
    assert git(env.repo, "check-ignore", "_to_delete/x").strip() == "_to_delete/x"   # never dirties main
    assert git(env.repo, "status", "--porcelain", "--untracked-files=all").count("_to_delete") == 0

    # `needs_pick` naming the retired round is accepted and carries both rounds.
    path = env.queue("003_wire", "wire the art", needs_pick="[first_art_r1, first_art_r2]")
    item = items.parse(path, "code")
    assert [why for n in item.needs_pick if (why := picks.problem(env.cfg, env.d.log, n))] == []
    view = state.scan(env.cfg, env.d.log)
    assert picks.waiting(env.cfg, view, item.needs_pick) == []
    text = picks.section(env.cfg, item.needs_pick)
    first, second = text.split("Matt's choices from picker `first_art_r2`")
    assert "A later round (`first_art_r2`) redoes some of these rows: where both have a row, the later " \
           "round's choice wins" in first
    assert "- (`logo`): `2` — `code/picks/logo_r1_2.png`" in first      # its manifest is gone: no label
    assert "This round redoes rows of `first_art_r1`" in second
    assert "- Hero (`hero`): `2` — `code/picks/hero_r2_2.png`, changed" in second


def test_a_retired_round_never_saved_is_still_refused(env):
    r1 = art_round(env.repo, 1, ["hero"])
    env.d.log.append("finish", item="code/001_art", repo="code", status="done", pick=r1)
    env.d.log.append("pick_retired", name="first_art_r1", manifest=r1, moved=[], kept=[], by="planner")
    assert "retired with no choices saved" in picks.problem(env.cfg, env.d.log, "first_art_r1")


def test_the_move_lands_in_the_shared_folder_holding_the_manifest(env):
    env.configure('[repos.code]\npath = "../code"\nshared = ["art", "shared"]\n')
    r1 = art_round(env.repo, 1, ["hero"], folder="shared/pick")
    env.d.log.append("finish", item="code/001_art", repo="code", status="done", pick=r1)
    send = env.control / "signals" / "r.signal"
    send.write_text("retire: first_art_r1\n", encoding="utf-8")
    env.tick_until(lambda: env.events("pick_retired"))
    [ev] = env.events("pick_retired")
    assert ev.detail["to"] == f"shared/_to_delete/{picks.clock_date()}/first_art_r1"
    assert (env.repo / ev.detail["to"] / "shared" / "pick" / "first_art_r1.json").exists()
    assert ev.detail["kept"] == [] and len(ev.detail["moved"]) == 4


def test_old_to_delete_folders_are_purged_at_daemon_start(env):
    env.configure('[repos.code]\npath = "../code"\nshared = ["shared"]\n')
    old = env.repo / "shared" / "_to_delete" / (datetime.now() - timedelta(days=8)).strftime("%Y-%m-%d")
    young = env.repo / "_to_delete" / (datetime.now() - timedelta(days=6)).strftime("%Y-%m-%d")
    for d in (old, young):
        (d / "art_r1" / "picks").mkdir(parents=True)
        (d / "art_r1" / "picks" / "a.png").write_bytes(b"x")
    (env.repo / "shared" / "_to_delete" / "notes").mkdir()      # not dated: never touched
    outside = env.root / "elsewhere"
    outside.mkdir()
    (outside / "keep.txt").write_text("x", encoding="utf-8")
    if os.name == "nt":                                         # a junction inside is removed as a link
        import subprocess
        subprocess.run(["cmd", "/c", "mklink", "/J", str(old / "link"), str(outside)], check=True,
                       capture_output=True)
    env.d.log.close()
    env.d = env.new_daemon()
    [ev] = env.events("to_delete_purged")
    assert ev.repo == "code" and ev.detail["removed"] == [f"shared/_to_delete/{old.name}"]
    assert ev.detail["at"] == "daemon start"
    assert not old.exists() and young.exists() and (env.repo / "shared" / "_to_delete" / "notes").exists()
    assert (outside / "keep.txt").exists()
    # The limit is a config value.
    assert picks.purge(env.d.cfg, 5) == {"code": [f"_to_delete/{young.name}"]}


def test_the_preamble_asks_for_a_refreshed_outline_per_step(env):
    text = " ".join(texts()["full"].split())
    assert ("repost it refreshed (rows `done`, times redone) whenever a step finishes or any step's estimate "
            "moves materially, not just the final ETA") in text


def test_a_heredoc_script_writing_only_under_out_goes_through():
    ok = "python - <<'PY'\nfrom pathlib import Path\nPath('out/252/res.json').write_text('x\\n')\nPY"
    assert rules.shell_edit(ok) is None
    bad = "python - <<'PY'\nfrom pathlib import Path\nPath('src/lib.rs').write_text('x')\nPY"
    assert rules.shell_edit(bad) == "runs a heredoc script that writes a file"
    mixed = "python - <<'PY'\nopen('out/a/x.txt', 'w').write(open('src/a.rs').read())\nPY"
    assert rules.shell_edit(mixed) == "runs a heredoc script that writes a file"
    climbs = "python - <<'PY'\nopen('out/../src/a.rs', 'w').write('x')\nPY"
    assert rules.shell_edit(climbs) == "runs a heredoc script that writes a file"
    unnamed = "python - <<'PY'\nimport sys\nopen(sys.argv[1], 'w').write('x')\nPY"
    assert rules.shell_edit(unnamed) == "runs a heredoc script that writes a file"
