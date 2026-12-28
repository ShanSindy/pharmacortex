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


def committed(tmp_path: Path) -> Path:
    repo = make(tmp_path, GOOD_REMOTE, GOOD_EMAIL)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "x"], check=True, capture_output=True)
    return repo


@pytest.mark.parametrize("args", [["remote", "set-url", "--push", "origin", "https://github.com/Other/x.git"],
                                  ["remote", "set-url", "--add", "origin", "https://github.com/Other/x.git"],
                                  ["config", "url.https://github.com/Other/.pushInsteadOf", "https://github.com/ShanSindy/"]])
def test_a_push_that_would_go_elsewhere_is_refused(tmp_path, args):
    repo = make(tmp_path, GOOD_REMOTE, GOOD_EMAIL)
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
    assert any("URL" in p for p in repo_guard.check(repo))


def test_an_inherited_git_dir_is_refused_and_not_followed(tmp_path, monkeypatch):
    here, there = tmp_path / "here", tmp_path / "there"
    here.mkdir()
    there.mkdir()
    make(here, "https://github.com/Other/x.git", GOOD_EMAIL)
    make(there, GOOD_REMOTE, GOOD_EMAIL)
    monkeypatch.setenv("GIT_DIR", str(there / ".git"))
    found = repo_guard.check(here)
    assert any("GIT_DIR" in p for p in found) and any("URL" in p for p in found)


def test_head_and_cleanliness_are_checked_when_asked(tmp_path):
    repo = committed(tmp_path)
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    assert repo_guard.check(repo, expect=head, clean=True) == []
    (repo / "stray.txt").write_text("x", encoding="utf-8")
    assert any("HEAD" in p for p in repo_guard.check(repo, expect="0" * 40)) and any("clean" in p for p in repo_guard.check(repo, clean=True))


def test_the_command_line_refuses_a_plain_folder_inside_a_repository(tmp_path):
    """The incident: git run in a leftover folder resolves upward and acts on the checkout around it."""
    leftover = committed(tmp_path) / "leftover"
    leftover.mkdir()
    out = subprocess.run([sys.executable, str(Path(repo_guard.__file__)), "--repo", str(leftover)], capture_output=True, text=True)
    assert out.returncode == 3 and "repository root" in out.stderr
