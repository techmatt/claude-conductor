"""Conductor 175: `[remote] build_inputs` keys the bundle and the farm tree's native build on
the files the builds read (helium-hustle 308: a doc-only commit rebuilt the wasm bundle), and a
dead contract warns (helium-hustle session 36: `hh-sim farm` and `scripts/farm/build.mjs`)."""

import re
import sys

import pytest

from conductor.remote import client, contract, inputs, settings, tree

from .conftest import git
from .test_remote_tree import pinned_project


def keys(err: str) -> list[str]:
    return re.findall(r"bundle key (in[0-9a-f]{12})", err)


def test_a_doc_only_commit_keeps_the_bundle_key_and_skips_the_native_build(farm, tmp_path, capsys):
    pinned_project(farm, tmp_path, build_inputs='["sim.py", "conf.txt"]', seed_seconds="10")
    repo, built = tmp_path / "code", farm.r.state / tree.TREES / "0" / "built.txt"
    assert farm.run(0, 2)[0] == 0
    err = capsys.readouterr().err
    first = keys(err)
    assert len(first) == 1 and "reused" not in err and built.read_text() == "x"
    (repo / "README.md").write_text("docs only\n", encoding="utf-8")
    git(repo, "commit", "-q", "-am", "docs")
    (farm.r.state / "bundles" / first[0]).mkdir(parents=True)
    (farm.r.state / "bundles" / first[0] / ".ok").write_text("ok\n", encoding="utf-8")   # as a build leaves it
    assert farm.run(0, 2)[0] == 0
    err = capsys.readouterr().err
    assert keys(err) == first and "its bundle is built, reused" in err
    assert "native_build skipped: its build inputs are unchanged" in err and built.read_text() == "x"
    (repo / "conf.txt").write_text("new\n", encoding="utf-8")
    git(repo, "commit", "-q", "-am", "conf")
    assert farm.run(0, 2) == (0, b"0 new\n1 new\n")
    err = capsys.readouterr().err
    other = farm.r.state / tree.TREES / "1" / "built.txt"                    # its own tree: the first keeps its build
    assert keys(err) != first and "skipped" not in err and (built.read_text(), other.read_text()) == ("x", "x")
    assert farm.record()["key"] == keys(err)[0]


def test_two_revisions_farmed_in_turn_each_keep_their_build(farm, tmp_path, capsys):
    """helium-hustle 587: twelve `--at` farms alternating two commits rebuilt tree 0 each time."""
    pinned_project(farm, tmp_path, build_inputs='["sim.py", "conf.txt"]', seed_seconds="10")
    repo, trees = tmp_path / "code", farm.r.state / tree.TREES
    revs = [git(repo, "rev-parse", "HEAD").strip()]
    for name in ("conf.txt", "README.md", "conf.txt"):                       # B, B plus docs, C
        (repo / name).write_text(f"{name} {len(revs)}\n", encoding="utf-8")
        git(repo, "commit", "-q", "-am", name)
        revs.append(git(repo, "rev-parse", "HEAD").strip())
    a, b, b_docs, c = revs

    def at(rev):
        assert client.main(["--at", rev, "0", "2", str(tmp_path / "o.txt")]) == 0
        return "native_build skipped" in capsys.readouterr().err
    assert [at(r) for r in (a, b, a, b, a, b_docs)] == [False, False, True, True, True, True]
    assert not at(c) and sorted(p.name for p in trees.glob("*.json")) == ["0.json", "1.json"]   # bounded: a's tree goes
    assert at(b) and at(c) and not at(a)
    farm.r.native_build = [*farm.r.native_build, "other"]                    # another command: built again
    assert inputs.native_build(farm.r, trees / "0", trees / "0", "d", lambda *_: _Failed, lambda _: None) == 1
    assert tree.built(trees / "0") == ""                                     # a failed build leaves no claim


class _Failed:
    returncode, stderr = 1, ""


def test_the_bundle_key_moves_with_the_fingerprint_and_without_inputs_stays_the_commit(farm, tmp_path, capsys):
    assert inputs.bundle_key("d", "fp1") != inputs.bundle_key("d", "fp2")       # the gate still decides trust
    pinned_project(farm, tmp_path, seed_seconds="10")
    assert farm.run(0, 2)[0] == 0
    assert not keys(capsys.readouterr().err)
    head = git(tmp_path / "code", "rev-parse", "HEAD").strip()
    assert farm.record()["key"] == head[:12]


def test_build_inputs_must_be_repo_relative_globs(farm):
    for bad in ('"sim.py"', "[]", '["/abs"]', '["../up"]'):
        with pytest.raises(settings.RemoteError, match="build_inputs"):
            farm.setup(build_inputs=bad)


def test_a_dead_contract_warns_once_and_a_fixed_one_is_quiet(farm, tmp_path):
    py = sys.executable.replace("\\", "/")
    farm.setup(build='["node", "scripts/farm/build.mjs", "{bundle}"]',
               fingerprint=f'["{py}", "-c", "import sys; sys.exit(\'error: unrecognized subcommand farm\')"]')
    repo, warns = tmp_path / "code", []
    contract._seen.clear()
    contract.check(farm.r.control, {"code": repo}, warns.append, start=True)
    assert len(warns) == 1 and warns[0].startswith("remote contract broken: ")
    assert "build script `scripts/farm/build.mjs` is missing" in warns[0]
    assert "exits 1 (error: unrecognized subcommand farm)" in warns[0] and warns[0].endswith("(fix `[remote]` in conductor.toml)")
    contract._seen[str(farm.r.control)]["due"] = 0
    contract.check(farm.r.control, {"code": repo}, warns.append)              # nothing changed: no repeat
    assert len(warns) == 1
    (repo / "scripts" / "farm").mkdir(parents=True)
    (repo / "scripts" / "farm" / "build.mjs").write_text("//\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "build script")
    contract._seen[str(farm.r.control)]["due"] = 0
    contract.check(farm.r.control, {"code": repo}, warns.append)              # a commit touching it: re-checked
    assert len(warns) == 2 and "build.mjs" not in warns[1] and "exits 1" in warns[1]


def test_a_sound_contract_and_an_unbuilt_exe_say_nothing(farm, tmp_path):
    farm.setup()
    assert contract.problems(farm.r, tmp_path / "code") == []
    farm.setup(native_build='["cargo", "build"]', fingerprint='["target/release/sim", "fingerprint"]')
    assert contract.problems(farm.r, tmp_path / "code") == []                 # not built yet, not broken
    farm.setup(fingerprint='["target/release/sim", "fingerprint"]')
    assert contract.problems(farm.r, tmp_path / "code") == ["fingerprint program `target/release/sim` not found"]
    assert contract.named(settings.Remote(control=tmp_path, native=[], fingerprint=["x"], dir="sim",
                                          build=["node", "b/build.mjs", "{bundle}"])) == ["sim/b/build.mjs"]
