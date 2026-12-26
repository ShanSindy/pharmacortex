"""Pre-push check: run what the changed files call for, stop at the first failure and exit non-zero, so that `python tools/check.py && git push` is safe.

    python tools/check.py           # before a push: needs everything committed
    python tools/check.py --dirty   # while working: also looks at uncommitted and untracked files
    python tools/check.py --full    # everything, before asking for review or merge

It deliberately does not guess which backend tests a file affects. Only two kinds of file are treated specially: documentation (the tests that name it) and the
frontend (its own checks, plus backend tests that read it). Anything else runs the whole backend suite, and what is not recognised runs the frontend checks too.
Browser tests are never run here, and nothing here replaces the checks CI runs on the pull request. No git hook is installed."""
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
BACKEND = ("src/", "tests/", "tools/", "evals/", "experiments/", "migrations/", "deploy/")
BACKEND_FILES = ("pyproject.toml", "requirements-lock.txt", "alembic.ini")
DEPENDENCIES = re.compile(r"(^|/)(package(-lock)?\.json|requirements[^/]*\.txt|pyproject\.toml|\.npmrc)$")


class Step(NamedTuple):
    name: str
    command: list[str]
    cwd: Path = ROOT


def _tests_naming(name: str) -> set[str]:
    pattern = re.compile(rf"\b{re.escape(name)}\b")
    return {f"tests/{f.name}" for f in (ROOT / "tests").glob("test_*.py")
            if f.name != "test_check.py" and pattern.search(f.read_text(encoding="utf-8"))}        # this tool's own test quotes paths as data


def _documentation(path: str) -> bool:
    """Prose and pictures. Other files under docs/ (result files, manifests) are data the application or its tests read."""
    if path.startswith("docs/") and path.endswith((".png", ".jpg", ".svg")):
        return True
    return path.endswith(".md") and not path.startswith((".claude/", "frontend/", *BACKEND))


class Needs(NamedTuple):
    tests: set[str] | None          # None: the whole backend suite
    frontend: bool


def classify(changed: list[str]) -> Needs:
    tests: set[str] = set()
    whole = frontend = False
    for path in changed:
        if _documentation(path):
            tests |= _tests_naming(Path(path).name)
        elif path.startswith("frontend/"):
            tests |= _tests_naming(Path(path).name)          # some backend tests read frontend files
            frontend = True
        elif path.startswith(BACKEND) or path in BACKEND_FILES or path.startswith("docs/"):
            whole = True
        else:                                                # CI configuration, root files, anything new
            whole = frontend = True
    return Needs(None if whole else tests, frontend)


def plan(changed: list[str], full: bool) -> list[Step]:
    needs = Needs(None, True) if full else classify(changed)
    steps: list[Step] = []
    if needs.tests is None or needs.tests:
        steps += [Step("ruff", [PY, "-m", "ruff", "check", "src", "tests", "tools", "evals", "experiments"]), Step("mypy", [PY, "-m", "mypy", "src"]),
                  Step("tests", [PY, "-m", "pytest", "-q", *sorted(needs.tests or [])])]
    if needs.frontend:
        npm, npx = shutil.which("npm") or "npm", shutil.which("npx") or "npx"
        steps += [Step("frontend types", [npx, "--no-install", "tsc", "--noEmit", "-p", "."], FRONTEND), Step("frontend tests", [npm, "test"], FRONTEND),
                  Step("frontend build", [npm, "run", "build"], FRONTEND)]
    return steps


def notices(changed: list[str], full: bool) -> list[str]:
    """What a pass here does not cover."""
    out = []
    if full or any(p.startswith("frontend/") for p in changed):
        out.append("browser tests were not run")
    if full or any(DEPENDENCIES.search(p) for p in changed):
        out.append("dependencies were not installed from the lock files or audited; CI does both")
    return out


def _git(*args: str) -> list[str]:
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if done.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed: {done.stderr.strip()}\nIf origin/main is missing, run `git fetch origin main`.")
    return [p for p in done.stdout.split("\0") if p]


def committed_files() -> list[str]:
    """What the commits to be pushed change. A renamed or deleted file counts under its old path too."""
    return _git("diff", "--name-only", "--no-renames", "-z", "origin/main...HEAD")


def uncommitted_files() -> list[str]:
    return sorted(set(_git("diff", "--name-only", "--no-renames", "-z", "HEAD") + _git("ls-files", "--others", "--exclude-standard", "-z")))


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
    ap.add_argument("--dirty", action="store_true", help="include uncommitted and untracked files; the result does not describe the commit you would push")
    args = ap.parse_args(argv)
    pending = uncommitted_files()
    if pending and not args.dirty:
        print(f"{len(pending)} uncommitted or untracked file(s), for example {pending[0]}. The tests would run against files you are not pushing.\n"
              "Commit them (or set them aside), or use --dirty while you are still working.", file=sys.stderr)
        return 2
    changed = pending if args.full else sorted(set(committed_files() + pending))     # --full does not choose by file
    steps = plan(changed, args.full)
    code = run(steps)
    if code != 0:
        return code
    if steps:
        print("passed: " + ", ".join(s.name for s in steps))
    else:
        print("only documentation changed: nothing to run" if changed else "no changes against origin/main: nothing to run")
    dirty = ["this included uncommitted files, so it describes your working copy, not the commit you would push"] if pending else []
    for note in dirty + notices(changed, args.full):
        print("note: " + note)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
