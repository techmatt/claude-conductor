"""Prompt 173: a repo's `worktree_skip` globs leave tracked files out of new item worktrees
(sparse checkout of the worktree alone); a new file matching one still commits and lands,
and the left-out files stay on main."""

import json
import subprocess

import pytest

from conductor import config, worktrees

from conftest import git

PNGS = {"experiments/results/a/one.png": "one\n", "experiments/results/two.png": "two\n",
        "experiments/results/a/notes.md": "notes\n"}


def add_pngs(env) -> None:
    for rel, text in PNGS.items():
        (env.repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (env.repo / rel).write_text(text, encoding="utf-8", newline="\n")
    git(env.repo, "add", "-A")
    git(env.repo, "commit", "-qm", "results")
    env.configure('[repos.code]\npath = "../code"\nworktree_skip = ["experiments/results/**/*.png"]\n')


def test_config_takes_file_globs_only(env):
    opts = config._repo_options("code", {"worktree_skip": "/a/**/*.png"})
    assert opts.worktree_skip == ["a/**/*.png"]
    for bad in ("!a/*.png", "a/", "../x/*.png"):
        with pytest.raises(config.ConfigError, match="worktree_skip"):
            config._repo_options("code", {"worktree_skip": [bad]})
    assert config._repo_options("code", {}).worktree_skip == []
    assert worktrees.sparse_patterns(["a/**/*.png"]) == "/*\n!/a/**/*.png\n"


def test_a_new_worktree_leaves_the_globs_out_clean_and_main_untouched(env, tmp_path):
    add_pngs(env)
    made = worktrees.create(env.d.cfg, "code", "001_a", tmp_path / "setup.log", setup=False)
    wt = made.path
    assert made.skipped == ["experiments/results/**/*.png"] and not made.warnings
    assert not (wt / "experiments/results/a/one.png").exists() and not (wt / "experiments/results/two.png").exists()
    assert (wt / "experiments/results/a/notes.md").exists() and (wt / "README.md").exists()
    assert git(wt, "status", "--porcelain") == ""
    flags = dict(line.split(" ", 1)[::-1] for line in git(wt, "ls-files", "-v").splitlines())
    assert flags["experiments/results/two.png"] == "S" and flags["README.md"] == "H"
    # the main checkout is never sparse, and keeps every file
    assert subprocess.run(["git", "-C", str(env.repo), "config", "--get", "core.sparseCheckout"],
                          capture_output=True).returncode == 1
    assert (env.repo / "experiments/results/two.png").exists() and git(env.repo, "status", "--porcelain") == ""
    worktrees.discard(env.d.cfg, "code", wt, made.branch)


def test_without_globs_a_worktree_is_a_full_checkout(env, tmp_path):
    made = worktrees.create(env.d.cfg, "code", "001_a", tmp_path / "setup.log", setup=False)
    assert made.skipped == [] and (made.path / "README.md").exists()
    assert "sparse" not in git(env.repo, "config", "--list")
    worktrees.discard(env.d.cfg, "code", made.path, made.branch)


@pytest.mark.slow
def test_an_item_commits_a_new_png_that_lands_beside_the_skipped_ones(env):
    add_pngs(env)
    env.queue("001_a", f"{env.hold()}\nFAKE commit experiments/results/a/new.png new")
    env.tick_until(lambda: env.events("start"))
    wt = env.worktree("001_a")
    assert not (wt / "experiments/results/two.png").exists()
    run = json.loads(next(env.control.rglob("001_a.run.json")).read_text(encoding="utf-8"))
    assert run["skipped"] == ["experiments/results/**/*.png"]
    [created] = [e for e in env.events("worktree") if e.detail["action"] == "created"]
    assert "left out: experiments/results/**/*.png" in created.detail["note"]
    # main moves meanwhile: a skipped file changes and another is added
    (env.repo / "experiments/results/a/one.png").write_text("one v2\n", encoding="utf-8", newline="\n")
    (env.repo / "experiments/results/main.png").write_text("main\n", encoding="utf-8", newline="\n")
    git(env.repo, "add", "-A")
    git(env.repo, "commit", "-qm", "main's results")
    env.release()
    env.tick_until(lambda: env.finished("code/001_a"))
    assert env.finished("code/001_a").detail["status"] == "done" and not env.events("conflict")
    tracked = git(env.repo, "ls-tree", "-r", "--name-only", "main").split()
    assert {"experiments/results/a/new.png", "experiments/results/a/one.png", "experiments/results/two.png",
            "experiments/results/main.png"} <= set(tracked)
    assert (env.repo / "experiments/results/a/one.png").read_text(encoding="utf-8") == "one v2\n"
    assert (env.repo / "experiments/results/a/new.png").exists() and git(env.repo, "status", "--porcelain") == ""


def test_the_preamble_names_the_left_out_globs_and_how_to_get_one():
    run = {"skipped": ["experiments/results/**/*.png"]}
    text = worktrees.notes(run)
    assert "`experiments/results/**/*.png`" in text and "git sparse-checkout disable" in text
    assert "git show HEAD:" in text
    assert worktrees.notes({}) == "" and "Shared with" in worktrees.notes({"shared": ["art"]})
