"""Pre-push check: run what the changed files call for, stop at the first failure and exit non-zero, so that `python tools/check.py && git push` is safe.

    python tools/check.py          # changed components: lint, types and the matching tests
    python tools/check.py --full   # everything, before asking for review or merge

"Changed" means against origin/main, including uncommitted and untracked files; a renamed or deleted file counts under its old path too. When it is not clear what a
change can affect, more is run, not less. Browser tests are never run here, and nothing here replaces the checks CI runs on the pull request. No git hook is installed."""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
PY = sys.executable
LINTED = ("src/", "tests/", "tools/", "evals/", "experiments/")
SCRIPT_DIRS = ("tools/", "experiments/", "evals/")                   # leaf scripts: the tests that name them are enough
SUITE_DIRS = ("src/", "migrations/", "deploy/", "tests/")            # modules depend on each other here, so only the whole suite will do
SHARED = ("pyproject.toml", "requirements-lock.txt", "alembic.ini")
BUILD_INPUTS = re.compile(r"frontend/(package(-lock)?\.json|index\.html|[^/]*\.config\.[a-z]+|tsconfig[^/]*\.json)$")


class Step(NamedTuple):
    name: str
    command: list[str]
    cwd: Path = ROOT


def _tests_naming(word: str) -> set[str]:
    pattern = re.compile(rf"\b{re.escape(word)}\b")
    return {f"tests/{f.name}" for f in (ROOT / "tests").glob("test_*.py")
            if f.name != "test_check.py" and pattern.search(f.read_text(encoding="utf-8"))}        # this tool's own test quotes paths as data


def _documentation(path: str) -> bool:
    if path.startswith("docs/"):
        return True
    return path.endswith(".md") and not path.startswith((".claude/", *SUITE_DIRS, *SCRIPT_DIRS, "frontend/"))


class Needs(NamedTuple):
    tests: set[str] | None          # None: the whole backend suite
    frontend: bool
    build: bool


def classify(changed: list[str]) -> Needs:
    tests: set[str] = set()
    whole = frontend = build = False
    for path in changed:
        name = Path(path).name
        if path.startswith("tests/test_") and path.endswith(".py"):
            tests |= _tests_naming(Path(path).stem) | ({path} if (ROOT / path).is_file() else set())
        elif path.startswith(SCRIPT_DIRS):
            found = _tests_naming(Path(path).stem if path.endswith(".py") else name)
            if (ROOT / f"tests/test_{Path(path).stem}.py").is_file():
                found.add(f"tests/test_{Path(path).stem}.py")
            tests |= found
            whole = whole or not found
        elif path.startswith(SUITE_DIRS) or path in SHARED:
            whole = True
        elif path.startswith("frontend/") or _documentation(path):
            tests |= _tests_naming(name)                                  # some backend tests read these files
            frontend = frontend or path.startswith("frontend/")
            build = build or bool(BUILD_INPUTS.match(path))
        else:                                                              # CI configuration, root files, anything new
            whole = frontend = build = True
    return Needs(None if whole else tests, frontend, build)


def plan(changed: list[str], full: bool) -> list[Step]:
    needs = Needs(None, True, True) if full else classify(changed)
    steps: list[Step] = []
    if needs.tests is None or needs.tests or any(p.startswith(LINTED) and p.endswith(".py") for p in changed):
        steps += [Step("ruff", [PY, "-m", "ruff", "check", "src", "tests", "tools", "evals", "experiments"]), Step("mypy", [PY, "-m", "mypy", "src"])]
        if needs.tests is None:
            steps.append(Step("tests", [PY, "-m", "pytest", "-q"]))
        elif needs.tests:
            steps.append(Step("tests", [PY, "-m", "pytest", "-q", *sorted(needs.tests)]))
    if needs.frontend:
        npm, npx = shutil.which("npm") or "npm", shutil.which("npx") or "npx"
        steps += [Step("frontend types", [npx, "--no-install", "tsc", "--noEmit", "-p", "."], FRONTEND), Step("frontend tests", [npm, "test"], FRONTEND)]
        if needs.build:
            steps.append(Step("frontend build", [npm, "run", "build"], FRONTEND))
    return steps


def changed_files() -> list[str]:
    def git(*args: str) -> list[str]:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout
        return [p for p in out.split("\0") if p]

    return sorted(set(git("diff", "--name-only", "--no-renames", "-z", "--merge-base", "origin/main") + git("ls-files", "--others", "--exclude-standard", "-z")))


def run(steps: list[Step], runner: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> int:
    for step in steps:
        print(f"== {step.name}", flush=True)
        code = runner(step.command, cwd=step.cwd).returncode
        if code != 0:
            print(f"FAILED: {step.name}. Nothing after it was run; do not push.", file=sys.stderr)
            return code
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--full", action="store_true", help="run everything")
    steps = plan([] if (full := ap.parse_args(argv).full) else changed_files(), full)
    if not steps:
        print("only documentation changed: nothing to run")
        return 0
    code = run(steps)
    if code == 0:
        print("passed: " + ", ".join(s.name for s in steps))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
