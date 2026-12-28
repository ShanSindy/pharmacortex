"""tools/check.py: the pre-push check runs what the changed files call for and stops at the first failure."""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import check  # noqa: E402


def names(steps):
    return [s.name for s in steps]


def suite_command(steps):
    return next(s.command for s in steps if s.name == "tests")


def whole_suite(steps):
    return suite_command(steps)[-1] == "-q"


ALL_BACKEND = ["ruff", "mypy", "tests"]
ALL_FRONTEND = ["frontend types", "frontend tests", "frontend build"]


def test_anything_in_the_backend_runs_the_whole_suite():
    for path in ("src/pharmacortex/api/tasks.py", "src/pharmacortex/data.json", "migrations/versions/0001_x.py", "tests/test_handoffs.py", "tests/conftest.py",
                 "tools/merge_pr.py", "experiments/intermittent_demand_study.py", "evals/interval_calibration.py", "requirements-lock.txt", "pyproject.toml",
                 "alembic.ini", "deploy/Dockerfile"):
        steps = check.plan([path], full=False)
        assert names(steps) == ALL_BACKEND and whole_suite(steps), path


def test_result_files_and_manifests_under_docs_are_data_not_documentation():
    for path in ("docs/results/forecast_benchmark.json", "docs/skills-manifest.sha256"):
        assert whole_suite(check.plan([path], full=False)), path


def test_ci_configuration_and_anything_unrecognised_run_both_sides():
    for path in (".github/workflows/ci.yml", "package.json", ".gitignore", ".claude/skills/x/SKILL.md", "somewhere/new.thing"):
        steps = check.plan([path], full=False)
        assert names(steps) == ALL_BACKEND + ALL_FRONTEND and whole_suite(steps), path


def test_a_frontend_change_runs_types_tests_and_build():
    for path in ("frontend/src/styles/app.css", "frontend/src/pages/TasksPage.tsx", "frontend/package-lock.json", "frontend/public/x.svg"):
        assert [n for n in names(check.plan([path], full=False)) if n.startswith("frontend")] == ALL_FRONTEND, path


def test_a_frontend_file_that_a_backend_test_reads_runs_that_test():
    steps = check.plan(["frontend/src/pages/AssistantPage.tsx"], full=False)
    assert names(steps) == ALL_BACKEND + ALL_FRONTEND and "tests/test_intent.py" in suite_command(steps) and not whole_suite(steps)


def test_several_components_at_once_run_each_of_them():
    steps = check.plan(["migrations/versions/0001_x.py", "frontend/src/App.tsx", "docs/operations.md"], full=False)
    assert names(steps) == ALL_BACKEND + ALL_FRONTEND and whole_suite(steps)


def test_documentation_alone_needs_no_run():
    assert check.plan(["docs/a_page_no_test_" + "names.md"], full=False) == []


def test_full_runs_everything_whatever_changed():
    steps = check.plan([], full=True)
    assert names(steps) == ALL_BACKEND + ALL_FRONTEND and whole_suite(steps)


def test_a_pass_says_what_it_did_not_cover():
    assert check.notices(["src/a.py"], full=False) == []
    assert check.notices(["frontend/e2e/app.spec.ts"], full=False) == ["browser tests were not run"]
    assert any("lock files" in n for n in check.notices(["frontend/package.json"], full=False))


def git(repo, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "old.py").write_text("x = 1\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "update-ref", "refs/remotes/origin/main", "HEAD")
    monkeypatch.setattr(check, "ROOT", tmp_path)
    return tmp_path


def test_a_committed_change_is_seen_even_when_the_working_copy_was_put_back(repo, monkeypatch, capsys):
    (repo / "src" / "old.py").write_text("raise RuntimeError\n")
    git(repo, "commit", "-qam", "broken")
    (repo / "src" / "old.py").write_text("x = 1\n")
    assert check.committed_files() == ["src/old.py"]
    monkeypatch.setattr(check, "run", lambda steps: pytest.fail("nothing may run on a working copy that differs from the commit"))
    assert check.main([]) == 2
    assert "not pushing" in capsys.readouterr().err


def test_renamed_files_are_listed_under_their_old_path_too_and_untracked_files_count_with_dirty(repo):
    git(repo, "mv", "src/old.py", "src/new.py")
    git(repo, "commit", "-qm", "rename")
    (repo / "loose.txt").write_text("y")
    assert check.committed_files() == ["src/new.py", "src/old.py"]
    assert check.uncommitted_files() == ["loose.txt"]


def test_a_dirty_run_covers_pending_files_and_says_what_it_does_not_describe(repo, monkeypatch, capsys):
    (repo / "loose.py").write_text("y = 2")
    ran = []
    monkeypatch.setattr(check, "run", lambda steps: ran.extend(steps) or 0)
    assert check.main(["--dirty"]) == 0
    assert names(ran) == ALL_BACKEND + ALL_FRONTEND                 # an unrecognised new file
    assert "not the commit you would push" in capsys.readouterr().out


def test_full_runs_without_an_origin_main(repo, monkeypatch):
    git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    monkeypatch.setattr(check, "run", lambda steps: 0)
    assert check.main(["--full"]) == 0


def test_a_missing_origin_main_says_what_to_do(repo):
    git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    with pytest.raises(SystemExit, match="git fetch origin main"):
        check.committed_files()


def test_the_first_failure_stops_the_run():
    ran = []

    def runner(command, **kwargs):
        ran.append(command)
        return subprocess.CompletedProcess(command, 1 if len(ran) == 2 else 0)

    steps = check.plan([], full=True)
    assert check.run(steps, runner) == 1
    assert len(ran) == 2
