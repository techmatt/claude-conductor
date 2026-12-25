"""`git.py`'s shortcuts answer exactly as the git calls they stand in for."""

from conductor import git as git_mod
from conductor.worktrees import discard

from conftest import git, init_repo


def separate(repo) -> tuple:
    return git_mod.symbolic_head(repo), git_mod.head(repo), git_mod.refs(repo)


def test_heads_matches_the_separate_calls(tmp_path):
    repo, side = tmp_path / "code", tmp_path / "side"
    init_repo(repo, {"a.txt": "a\n"})
    git(repo, "tag", "v1")
    git(repo, "worktree", "add", "-q", "-b", "side", str(side))
    assert git_mod.heads(repo) == separate(repo) and git_mod.heads(repo)[0] == "refs/heads/main"
    assert git_mod.heads(side) == separate(side) and git_mod.heads(side)[0] == "refs/heads/side"
    git(repo, "checkout", "-q", "--detach")
    assert git_mod.heads(repo) == separate(repo) and git_mod.heads(repo)[0] is None
    git(repo, "checkout", "-q", "--orphan", "unborn")
    assert git_mod.heads(repo) == separate(repo) and git_mod.heads(repo)[1] is None


def test_is_repo_for_a_checkout_a_worktree_a_subfolder_and_none(tmp_path):
    repo, side, plain = tmp_path / "code", tmp_path / "side", tmp_path / "plain"
    init_repo(repo, {"a.txt": "a\n"})
    git(repo, "worktree", "add", "-q", "-b", "side", str(side))
    (repo / "sub").mkdir()
    assert all(git_mod.is_repo(p) for p in (repo, side, repo / "sub"))
    assert not git_mod._holds_git(repo / "sub") and not git_mod._holds_git(plain)
    assert not git_mod.is_repo(plain)
    (side / ".git").unlink()        # hidden on Windows, so not to be written over
    (side / ".git").write_text("gitdir: ../gone\n", encoding="utf-8")
    assert not git_mod.is_repo(side)


def test_discard_drops_the_branch_and_the_registration(env):
    path = env.root / "wt"
    git(env.repo, "worktree", "add", "-q", "-b", "item/x", str(path))
    discard(env.cfg, "code", path, "item/x")
    assert not path.exists() and "item/x" not in git(env.repo, "branch", "--list")
    assert len(git(env.repo, "worktree", "list").splitlines()) == 1
    discard(env.cfg, "code", path, "item/x")        # again, with nothing left: no error
