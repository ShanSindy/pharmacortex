"""Repository identity guard: run before any push, merge, branch deletion or other mutation from a shared machine.

    python tools/repo_guard.py [--branch NAME] [--repo PATH]

Exits 0 and prints the verified identity, or exits 3 and says what differs. It checks, independently of the shell's current directory: the repository root is the
checkout this script belongs to (or PATH), `origin` is ShanSindy/pharmacortex, the commit identity is the project's noreply identity, and optionally the active
branch. It never changes anything. Why it exists: two Claude sessions on one Windows machine once shared a generic temporary script path and one ran in the other's repository."""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

EXPECTED_REMOTE = re.compile(r"^(https://github\.com/|git@github\.com:)ShanSindy/pharmacortex(\.git)?$")
EXPECTED_EMAIL = "196735728+ShanSindy@users.noreply.github.com"


def _git(repo: Path, *args: str) -> str:
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else ""


def check(repo: Path, expected_root: Path | None = None, branch: str | None = None) -> list[str]:
    """Problems found (empty = identity verified)."""
    problems = []
    top = _git(repo, "rev-parse", "--show-toplevel")
    if not top:
        return [f"{repo} is not inside a git repository"]
    want = (expected_root or repo).resolve()
    if Path(top).resolve() != want and expected_root is not None:
        problems.append(f"repository root is {Path(top).resolve()}, expected {want}")
    remote = _git(repo, "remote", "get-url", "origin")
    if not EXPECTED_REMOTE.match(remote):
        problems.append(f"origin is {remote or 'missing'!r}, expected ShanSindy/pharmacortex")
    email = _git(repo, "config", "user.email")
    if email != EXPECTED_EMAIL:
        problems.append(f"commit identity is {email or 'unset'!r}, expected the project noreply identity")
    current = _git(repo, "branch", "--show-current")
    if branch is not None and current != branch:
        problems.append(f"active branch is {current or 'detached'!r}, expected {branch!r}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default=None, help="repository path (default: the checkout this script is in)")
    ap.add_argument("--branch", default=None, help="require this active branch")
    args = ap.parse_args(argv)
    here = Path(__file__).resolve().parents[1]
    repo = Path(args.repo).resolve() if args.repo else here
    problems = check(repo, expected_root=here if not args.repo else None, branch=args.branch)
    if problems:
        print("REPOSITORY IDENTITY MISMATCH - abort the operation:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 3
    print(f"OK root={repo} origin=ShanSindy/pharmacortex branch={_git(repo, 'branch', '--show-current') or 'detached'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
