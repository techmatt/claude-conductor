"""176: a rebase whose only conflicts are a repo's declared generated files lands by taking
main's side, running the `regenerate` command and tests, with no red (regen.py)."""

import subprocess
import sys
from pathlib import Path

import pytest

from conductor import config, regen

from conftest import git, init_repo

PY = Path(sys.executable).as_posix()
# The generator: gen.txt's first line pins the sorted names of data/*.txt (as helium-hustle's
# set_golden.py pins the golden game); `--check` exits 1 when the pin is stale.
GEN = '''import sys
from pathlib import Path
pin = "PIN = " + ",".join(sorted(p.stem for p in Path("data").glob("*.txt")))
lines = Path("gen.txt").read_text(encoding="utf-8").splitlines()
if sys.argv[1:] == ["--check"]:
    sys.exit(0 if lines[0] == pin else 1)
Path("gen.txt").write_text("\\n".join([pin, *lines[1:]]) + "\\n", encoding="utf-8", newline="\\n")
'''


def setup_repo(env, test: str) -> None:
    env.configure(f'[repos.code]\npath = "../code"\n'
                  f'regenerate = {{ files = ["gen.txt"], command = "\\"{PY}\\" gen.py", test = "{test}" }}\n')
    (env.repo / "data").mkdir()
    (env.repo / "data" / "base.txt").write_text("base\n", encoding="utf-8")
    (env.repo / "gen.py").write_text(GEN, encoding="utf-8", newline="\n")
    (env.repo / "gen.txt").write_text("PIN = base\n", encoding="utf-8", newline="\n")
    git(env.repo, "add", "-A")
    git(env.repo, "commit", "-qm", "generator")


def run_beside_main(env) -> None:
    """001 adds data/b.txt and pins it; meanwhile main adds data/a.txt and pins that."""
    env.queue("001_b", f"{env.hold()}\nFAKE commit data/b.txt b\nFAKE commit gen.txt PIN = b,base")
    env.tick_until(lambda: env.events("start"))
    (env.repo / "data" / "a.txt").write_text("a\n", encoding="utf-8")
    (env.repo / "gen.txt").write_text("PIN = a,base\n", encoding="utf-8", newline="\n")
    git(env.repo, "add", "-A")
    git(env.repo, "commit", "-qm", "main pins a")
    env.release()
    env.tick_until(lambda: env.finished("code/001_b"))


@pytest.mark.slow
def test_a_conflict_only_in_generated_files_regenerates_and_lands(env):
    setup_repo(env, f'\\"{PY}\\" gen.py --check')
    run_beside_main(env)
    fin = env.finished("code/001_b")
    assert fin.detail["status"] == "done" and not env.events("conflict") and not env.events("red")
    assert (env.repo / "gen.txt").read_text(encoding="utf-8") == "PIN = a,b,base\n"
    assert (env.repo / "data" / "b.txt").is_file()
    [ev] = env.events("regenerate")
    assert ev.detail["files"] == ["gen.txt"] and ev.detail["command"].endswith("gen.py")
    [merge] = env.events("merge")
    assert merge.detail["regenerated"] == ["gen.txt"]
    stamp = next(ln for ln in (env.control / "reports" / "code__001_b.md").read_text(encoding="utf-8").splitlines()
                 if ln.startswith("conductor:"))
    assert "after regenerating gen.txt" in stamp
    assert (env.control / "reports" / "code__001_b.regen.log").is_file()
    assert not git(env.repo, "status", "--porcelain").strip()


@pytest.mark.slow
def test_a_failing_test_after_regenerating_is_red_as_before(env):
    setup_repo(env, "exit 3")
    run_beside_main(env)
    fin = env.finished("code/001_b")
    assert fin.detail["status"] == "red" and any("regenerating failed" in r for r in fin.detail["reasons"])
    [c] = env.events("conflict")
    assert c.detail["files"] == ["gen.txt"] and c.detail["regen_log"].endswith("code__001_b.regen.log")
    assert "exited 3" in c.detail["error"]
    assert (env.repo / "gen.txt").read_text(encoding="utf-8") == "PIN = a,base\n"     # main untouched
    assert "conductor/001_b" in git(env.repo, "branch").replace("*", "").split()
    assert not git(env.worktree("001_b"), "status", "--porcelain").strip()          # rebase aborted


def test_take_main_keeps_the_items_other_edits_in_a_mixed_file(tmp_path):
    repo = tmp_path / "r"
    init_repo(repo, {"pins.rs": "PIN = 0\na\nb\nc\nd\nend\n"})
    f = repo / "pins.rs"
    git(repo, "checkout", "-qb", "item")
    f.write_text("PIN = 2\na\nb\nc\nd\nend\nitem test\n", encoding="utf-8", newline="\n")
    git(repo, "commit", "-qam", "item")
    git(repo, "checkout", "-q", "main")
    f.write_text("PIN = 1\na\nb\nc\nd\nend\n", encoding="utf-8", newline="\n")
    git(repo, "commit", "-qam", "main")
    git(repo, "checkout", "-q", "item")
    assert subprocess.run(["git", "-C", str(repo), "rebase", "main"], capture_output=True).returncode
    assert regen.take_main(repo, ["pins.rs"]) is None
    assert f.read_text(encoding="utf-8") == "PIN = 1\na\nb\nc\nd\nend\nitem test\n"
    assert regen.changed(repo) == ["pins.rs"]
    assert not [p for p in repo.iterdir() if p.name.startswith(".merge_file")]      # temps gone


def test_regenerate_is_a_checked_repo_table(tmp_path):
    def load(table: str):
        return config.parse(tmp_path, f'project = "p"\n[repos.code]\npath = "code"\n{table}')
    opts = load('regenerate = { files = ["a/*.rs", "b.mjs"], command = "python x.py", test = "cargo t" }\n').opts("code")
    assert opts.regenerate.covers("a/x.rs") and opts.regenerate.covers("b.mjs") and not opts.regenerate.covers("c")
    assert opts.regenerate.minutes == 30 and load("").opts("code").regenerate is None
    for bad, says in (('regenerate = { files = [], command = "x" }', "files"),
                      ('regenerate = { files = ["a"] }', "command"),
                      ('regenerate = { files = ["../a"], command = "x" }', "relative glob"),
                      ('regenerate = { files = ["a"], command = "x", tests = "y" }', "unknown keys")):
        with pytest.raises(config.ConfigError, match=says):
            load(bad + "\n")
