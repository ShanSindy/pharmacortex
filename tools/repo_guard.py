"""Repository identity guard: run before any push, merge, branch deletion or other mutation from a shared machine.

    python tools/repo_guard.py [--repo PATH] [--branch NAME] [--expect SHA] [--clean]

Exits 0 and prints the verified identity, or exits 3 and says what differs. It checks, independently of the shell's current directory: the repository root is the
checkout this script belongs to (or PATH), `origin` is ShanSindy/pharmacortex, the commit identity is the project's noreply identity, and optionally the active
branch. It never changes anything. Why it exists: two Claude sessions on one Windows machine once shared a generic temporary script path and one ran in the other's repository."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

EXPECTED_REMOTE = re.compile(r"^(https://github\.com/|git@github\.com:)ShanSindy/pharmacortex(\.git)?$")
EXPECTED_EMAIL = "196735728+ShanSindy@users.noreply.github.com"
# These make git act on another repository than the one named with -C (git sets some of them for aliases and hooks run from a linked worktree).
REDIRECTING = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE")


def _git(repo: Path, *args: str) -> str:
    env = {k: v for k, v in os.environ.items() if k not in REDIRECTING}
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    return out.stdout.strip() if out.returncode == 0 else ""


def check(repo: Path, expected_root: Path | None = None, branch: str | None = None, expect: str | None = None, clean: bool = False) -> list[str]:
    """Problems found (empty = identity verified)."""
    problems = [f"{name} is set, so git commands would not act on the repository named" for name in REDIRECTING if name in os.environ]
    top = _git(repo, "rev-parse", "--show-toplevel")
    if not top:
        return [*problems, f"{repo} is not inside a git repository"]
    want = (expected_root or repo).resolve()
    if Path(top).resolve() != want and expected_root is not None:
        problems.append(f"repository root is {Path(top).resolve()}, expected {want}")
    for kind, extra in (("fetch", ()), ("push", ("--push",))):     # a push URL, or a second URL, can send a push elsewhere
        urls = _git(repo, "remote", "get-url", *extra, "--all", "origin").splitlines()
        if len(urls) != 1 or not EXPECTED_REMOTE.match(urls[0]):
            problems.append(f"origin {kind} URL is {', '.join(urls) or 'missing'!r}, expected ShanSindy/pharmacortex only")
    email = _git(repo, "config", "user.email")
    if email != EXPECTED_EMAIL:
        problems.append(f"commit identity is {email or 'unset'!r}, expected the project noreply identity")
    current = _git(repo, "branch", "--show-current")
    if branch is not None and current != branch:
        problems.append(f"active branch is {current or 'detached'!r}, expected {branch!r}")
    head = _git(repo, "rev-parse", "HEAD")
    if expect is not None and head != expect:
        problems.append(f"HEAD is {head or 'unknown'}, expected {expect}")
    if clean and _git(repo, "status", "--porcelain", "--untracked-files=all"):
        problems.append("the working tree is not clean")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default=None, help="repository path (default: the checkout this script is in)")
    ap.add_argument("--branch", default=None, help="require this active branch")
    ap.add_argument("--expect", default=None, help="require HEAD to be this full commit SHA")
    ap.add_argument("--clean", action="store_true", help="require nothing modified or untracked")
    args = ap.parse_args(argv)
    here = Path(__file__).resolve().parents[1]
    repo = Path(args.repo).resolve() if args.repo else here
    # the path must be the root itself: a plain folder inside a repository would otherwise pass as the repository around it
    problems = check(repo, expected_root=repo, branch=args.branch, expect=args.expect, clean=args.clean)
    if problems:
        print("REPOSITORY IDENTITY MISMATCH - abort the operation:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 3
    print(f"OK root={repo} origin=ShanSindy/pharmacortex branch={_git(repo, 'branch', '--show-current') or 'detached'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
