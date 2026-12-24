"""The guarded integration tool must refuse every way a mutation could land somewhere it was not meant to. No network: `gh` is never called."""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import merge_pr  # noqa: E402
import repo_guard  # noqa: E402

REMOTE = "https://github.com/ShanSindy/pharmacortex.git"
SHA = "a" * 40


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture()
def checkout(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    git(main, "init", "-q", "-b", "main")
    git(main, "config", "user.email", repo_guard.EXPECTED_EMAIL)
    git(main, "config", "user.name", "Shan Sindy")
    git(main, "remote", "add", "origin", REMOTE)
    (main / ".gitignore").write_text(".local/\n", encoding="utf-8")
    git(main, "add", ".gitignore")
    git(main, "commit", "-q", "-m", "init")
    git(main, "worktree", "add", "-q", "--detach", str(main / ".local" / "wt"))
    return main


def test_a_real_clean_worktree_passes(checkout):
    assert merge_pr.worktree_problems(checkout, checkout / ".local" / "wt") == []


def test_a_plain_folder_inside_the_repository_is_refused(checkout):
    """The incident: git run there resolves upward and acts on the main checkout."""
    leftover = checkout / ".local" / "leftover"
    leftover.mkdir()
    assert any("not the root of a linked worktree" in p for p in merge_pr.worktree_problems(checkout, leftover))


@pytest.mark.parametrize("which", ["main", "missing", "relative"])
def test_the_main_checkout_missing_and_relative_paths_are_refused(checkout, which):
    path = {"main": checkout, "missing": checkout / "nope", "relative": Path("wt")}[which]
    assert merge_pr.worktree_problems(checkout, path)


def test_a_worktree_of_another_repository_is_refused(checkout, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q", "-b", "main")
    git(other, "-c", "user.email=a@b.invalid", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "x")
    git(other, "worktree", "add", "-q", "--detach", str(tmp_path / "otherwt"))
    assert any("different repository" in p for p in merge_pr.worktree_problems(checkout, tmp_path / "otherwt"))


def test_a_dirty_worktree_is_refused(checkout):
    (checkout / ".local" / "wt" / "stray.txt").write_text("x", encoding="utf-8")
    assert any("not clean" in p for p in merge_pr.worktree_problems(checkout, checkout / ".local" / "wt"))


def test_a_different_remote_is_refused(checkout):
    git(checkout, "remote", "set-url", "origin", "https://github.com/someone/else.git")
    assert any("origin" in p for p in merge_pr.worktree_problems(checkout, checkout / ".local" / "wt"))


def pr(**over):
    return {"state": "OPEN", "baseRefName": "main", "headRefName": "feat/x", "headRefOid": SHA, "isCrossRepository": False, **over}


def test_the_expected_open_pr_passes():
    assert merge_pr.pr_problems(pr(), "feat/x", SHA) == []


@pytest.mark.parametrize("over, word", [({"state": "MERGED"}, "MERGED"), ({"state": "CLOSED"}, "CLOSED"), ({"baseRefName": "dev"}, "base"),
                                        ({"headRefName": "feat/y"}, "branch"), ({"headRefOid": "b" * 40}, "head"), ({"isCrossRepository": True}, "fork")])
def test_a_pr_that_is_not_what_was_expected_is_refused(over, word):
    assert any(word in p for p in merge_pr.pr_problems(pr(**over), "feat/x", SHA))


@pytest.mark.parametrize("branch, expect", [("main", SHA), ("feat/x", "a" * 7)])
def test_main_and_abbreviated_shas_are_refused(branch, expect):
    assert merge_pr.pr_problems(pr(headRefName=branch, headRefOid=expect), branch, expect)


def runs(**over):
    out = [{"name": n, "status": "completed", "conclusion": "success", "started_at": "2026-01-01T00:00:00Z"} for n in merge_pr.REQUIRED_CHECKS]
    return out + [{"started_at": "2026-01-02T00:00:00Z", **over}] if over else out


def test_all_five_must_have_succeeded():
    assert len(merge_pr.REQUIRED_CHECKS) == 5 and merge_pr.check_problems(runs()) == []
    assert any("missing" in p for p in merge_pr.check_problems(runs()[1:]))


@pytest.mark.parametrize("status, conclusion", [("completed", "cancelled"), ("completed", "failure"), ("completed", "skipped"), ("in_progress", None)])
def test_the_latest_attempt_of_a_check_decides(status, conclusion):
    assert merge_pr.check_problems(runs(name=merge_pr.REQUIRED_CHECKS[0], status=status, conclusion=conclusion))


def test_the_check_names_are_the_ones_the_workflow_reports():
    workflow = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert all(f"name: {name}" in workflow for name in merge_pr.REQUIRED_CHECKS)


def test_the_only_push_names_the_branch_and_never_forces():
    assert merge_pr.push_args("feat/x") == ["push", "origin", "HEAD:refs/heads/feat/x"]
