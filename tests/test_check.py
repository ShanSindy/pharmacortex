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


def whole_suite(steps):
    return suite_command(steps)[-1] == "-q"


def test_application_code_runs_the_whole_suite_because_its_modules_depend_on_each_other():
    for path in ("src/pharmacortex/api/tasks.py", "src/pharmacortex/api/audit.py", "src/pharmacortex/data.json"):
        steps = check.plan([path], full=False)
        assert names(steps) == ["ruff", "mypy", "tests"] and whole_suite(steps), path


def test_migrations_shared_setup_dependencies_and_deployment_run_the_whole_suite():
    for path in ("migrations/versions/0001_x.py", "migrations/env.py", "tests/conftest.py", "requirements-lock.txt", "pyproject.toml", "alembic.ini", "deploy/Dockerfile"):
        assert whole_suite(check.plan([path], full=False)), path


def test_ci_configuration_and_anything_unrecognised_run_both_sides():
    for path in (".github/workflows/ci.yml", "package.json", "package-lock.json", ".gitignore", ".claude/skills/x/SKILL.md", "somewhere/new.thing"):
        steps = check.plan([path], full=False)
        assert names(steps) == ["ruff", "mypy", "tests", "frontend types", "frontend tests", "frontend build"] and whole_suite(steps), path


def test_a_script_or_test_change_runs_the_tests_that_name_it():
    steps = check.plan(["tools/merge_pr.py", "tests/test_handoffs.py"], full=False)
    assert names(steps) == ["ruff", "mypy", "tests"] and not whole_suite(steps)
    assert {"tests/test_merge_pr.py", "tests/test_handoffs.py"} <= set(suite_command(steps))


def test_a_script_no_test_names_runs_the_whole_suite():
    assert whole_suite(check.plan(["tools/no_such_" + "script.py"], full=False))


def test_a_file_outside_the_backend_that_a_backend_test_reads_runs_that_test():
    steps = check.plan(["frontend/src/pages/AssistantPage.tsx"], full=False)
    assert names(steps) == ["ruff", "mypy", "tests", "frontend types", "frontend tests"]
    assert "tests/test_intent.py" in suite_command(steps)
    assert "tests/test_demand_change_study.py" in suite_command(check.plan(["docs/results/demand_change_development.json"], full=False))


def test_frontend_change_runs_types_and_unit_tests_only():
    assert names(check.plan(["frontend/src/pages/TasksPage.tsx"], full=False)) == ["frontend types", "frontend tests"]


def test_frontend_dependencies_and_build_settings_also_build():
    for path in ("frontend/package-lock.json", "frontend/package.json", "frontend/vite.config.ts", "frontend/index.html"):
        assert [n for n in names(check.plan([path], full=False)) if n.startswith("frontend")] == ["frontend types", "frontend tests", "frontend build"], path


def test_several_components_at_once_run_each_of_them():
    steps = check.plan(["migrations/versions/0001_x.py", "frontend/src/App.tsx", "docs/operations.md"], full=False)
    assert names(steps) == ["ruff", "mypy", "tests", "frontend types", "frontend tests"] and whole_suite(steps)


def test_renamed_and_deleted_files_are_listed_under_their_old_path_too(monkeypatch):
    asked = []

    def fake(command, **kwargs):
        asked.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="src/old.py\0docs/new.md\0" if "diff" in command else "")

    monkeypatch.setattr(check.subprocess, "run", fake)
    assert check.changed_files() == ["docs/new.md", "src/old.py"]
    assert "--no-renames" in next(c for c in asked if "diff" in c)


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
