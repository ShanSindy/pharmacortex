"""tools/check.py: the pre-push check runs what the changed files call for and stops at the first failure."""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import check  # noqa: E402


def names(steps):
    return [s.name for s in steps]


def suite_command(steps):
    return next(s.command for s in steps if s.name == "tests")


def test_backend_change_runs_lint_types_and_the_tests_that_go_with_it():
    steps = check.plan(["src/pharmacortex/api/tasks.py", "tests/test_handoffs.py"], full=False)
    assert names(steps) == ["ruff", "mypy", "tests"]
    assert "tests/test_handoffs.py" in suite_command(steps) and "tests/test_tasks.py" in suite_command(steps)


def test_a_source_file_with_no_test_of_its_own_runs_the_whole_suite():
    steps = check.plan(["src/pharmacortex/api/audit.py"], full=False)
    assert suite_command(steps)[-1] == "-q"


def test_shared_test_setup_and_dependencies_run_the_whole_suite():
    for path in ("tests/conftest.py", "requirements-lock.txt", "alembic/versions/0001_x.py", "pyproject.toml"):
        assert suite_command(check.plan([path], full=False))[-1] == "-q", path


def test_frontend_change_runs_types_and_unit_tests_only():
    assert names(check.plan(["frontend/src/pages/TasksPage.tsx"], full=False)) == ["frontend types", "frontend tests"]


def test_documentation_alone_needs_no_run():
    assert check.plan(["docs/operations.md", "README.md"], full=False) == []


def test_full_runs_everything_whatever_changed():
    steps = check.plan(["docs/operations.md"], full=True)
    assert names(steps) == ["ruff", "mypy", "tests", "frontend types", "frontend tests", "frontend build"] and suite_command(steps)[-1] == "-q"


def test_the_first_failure_stops_the_run():
    ran = []

    def runner(command, **kwargs):
        ran.append(command)
        return subprocess.CompletedProcess(command, 1 if len(ran) == 2 else 0)

    steps = check.plan([], full=True)
    assert check.run(steps, runner) == 1
    assert len(ran) == 2
