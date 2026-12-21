"""The repository identity guard accepts this project's identity and refuses a different repository, remote, identity or branch. Uses temporary git repositories only."""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import repo_guard  # noqa: E402


def make(tmp_path: Path, remote: str, email: str, branch: str = "feat/x") -> Path:
    for args in (["init", "-q", "-b", branch], ["remote", "add", "origin", remote], ["config", "user.email", email], ["config", "user.name", "T"]):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)
    return tmp_path


GOOD_REMOTE, GOOD_EMAIL = "https://github.com/ShanSindy/pharmacortex.git", repo_guard.EXPECTED_EMAIL


def test_a_repository_with_the_project_identity_passes(tmp_path):
    assert repo_guard.check(make(tmp_path, GOOD_REMOTE, GOOD_EMAIL), branch="feat/x") == []
    other = tmp_path / "ssh"
    other.mkdir()
    assert repo_guard.check(make(other, "git@github.com:ShanSindy/pharmacortex.git", GOOD_EMAIL)) == []


@pytest.mark.parametrize("remote", ["https://github.com/ShanSindy/music-city-jersey.git", "https://github.com/Other/pharmacortex.git", "https://example.com/ShanSindy/pharmacortex.git",
                                    "https://github.com/ShanSindy/pharmacortex-fork.git"])
def test_a_different_remote_is_refused(tmp_path, remote):
    assert any("origin" in p for p in repo_guard.check(make(tmp_path, remote, GOOD_EMAIL)))


def test_a_different_commit_identity_is_refused(tmp_path):
    assert any("identity" in p for p in repo_guard.check(make(tmp_path, GOOD_REMOTE, "someone@example.com")))


def test_the_wrong_branch_is_refused_only_when_a_branch_is_required(tmp_path):
    repo = make(tmp_path, GOOD_REMOTE, GOOD_EMAIL, branch="main")
    assert repo_guard.check(repo) == [] and any("branch" in p for p in repo_guard.check(repo, branch="feat/other"))


def test_a_path_that_is_not_a_repository_is_refused(tmp_path):
    assert any("not inside a git repository" in p for p in repo_guard.check(tmp_path))


def test_the_command_line_exit_codes(tmp_path):
    repo = make(tmp_path, "https://github.com/ShanSindy/music-city-jersey.git", GOOD_EMAIL)
    bad = subprocess.run([sys.executable, str(Path(repo_guard.__file__)), "--repo", str(repo)], capture_output=True, text=True)
    assert bad.returncode == 3 and "MISMATCH" in bad.stderr
    good = tmp_path / "ok"
    good.mkdir()
    ok = subprocess.run([sys.executable, str(Path(repo_guard.__file__)), "--repo", str(make(good, GOOD_REMOTE, GOOD_EMAIL))], capture_output=True, text=True)
    assert ok.returncode == 0 and "OK root=" in ok.stdout
