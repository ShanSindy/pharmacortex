"""Pre-push check: run what the changed files call for, stop at the first failure and exit non-zero, so that `python tools/check.py && git push` is safe.

    python tools/check.py          # changed components: lint, types and the matching tests
    python tools/check.py --full   # everything, before asking for review or merge

"Changed" means against origin/main, including uncommitted and untracked files. No git hook is installed."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
PY = sys.executable
CODE_DIRS = ("src/", "tests/", "tools/", "evals/", "experiments/")


class Step(NamedTuple):
    name: str
    command: list[str]
    cwd: Path = ROOT


def _tests_for(changed: list[str]) -> list[str] | None:
    """The test files that go with the changes, or None when only the whole suite will do."""
    found: set[str] = set()
    for path in changed:
        if path.startswith("tests/test_") and path.endswith(".py"):
            candidate = path
        elif path.startswith(("src/", "tools/", "experiments/", "evals/")) and path.endswith(".py"):
            candidate = f"tests/test_{Path(path).stem}.py"
        elif path.startswith(("tests/", "alembic/", "deploy/")) or path in ("pyproject.toml", "requirements-lock.txt", "alembic.ini"):
            return None
        else:
            continue
        if not (ROOT / candidate).is_file():
            if path == candidate:
                continue                    # a deleted test file
            return None
        found.add(candidate)
    return sorted(found)


def plan(changed: list[str], full: bool) -> list[Step]:
    steps: list[Step] = []
    tests = None if full else _tests_for(changed)
    backend = full or tests is None or any(p.startswith(CODE_DIRS) and p.endswith(".py") for p in changed)
    if backend:
        steps += [Step("ruff", [PY, "-m", "ruff", "check", "src", "tests", "tools", "evals", "experiments"]), Step("mypy", [PY, "-m", "mypy", "src"])]
        if tests is None:
            steps.append(Step("tests", [PY, "-m", "pytest", "-q"]))
        elif tests:
            steps.append(Step("tests", [PY, "-m", "pytest", "-q", *tests]))
    if full or any(p.startswith("frontend/") for p in changed):
        npm, npx = shutil.which("npm") or "npm", shutil.which("npx") or "npx"
        steps += [Step("frontend types", [npx, "--no-install", "tsc", "--noEmit", "-p", "."], FRONTEND), Step("frontend tests", [npm, "test"], FRONTEND)]
        if full:
            steps.append(Step("frontend build", [npm, "run", "build"], FRONTEND))
    return steps


def changed_files() -> list[str]:
    def git(*args: str) -> list[str]:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout.splitlines()

    return sorted(set(git("diff", "--name-only", "--merge-base", "origin/main") + git("ls-files", "--others", "--exclude-standard")))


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
        print("no code changed: nothing to run")
        return 0
    code = run(steps)
    if code == 0:
        print("passed: " + ", ".join(s.name for s in steps))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
