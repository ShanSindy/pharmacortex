"""Guarded integration of one pull request. Every path, the branch and the head commit are stated by the caller and verified before anything changes.

    python tools/merge_pr.py update PR --main DIR --worktree DIR --branch NAME --expect SHA   # merge origin/main into the PR branch and push it
    python tools/merge_pr.py merge  PR --main DIR --worktree DIR --branch NAME --expect SHA   # merge the PR on GitHub at exactly that head

`update` works in a linked worktree only, detached, and pushes one explicit refspec without force. `merge` changes nothing locally and needs all five checks
to have succeeded on that head (branch protection lists fewer). A PR that is not open is refused, so a merged branch is never pushed again.
Why the worktree checks exist: a script once `cd`-ed into a plain leftover folder inside the repository, and git silently acted on the main checkout."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import repo_guard  # noqa: E402

REPO = "ShanSindy/pharmacortex"
REQUIRED_CHECKS = (
    "Backend (lint, types, tests, audit)",
    "Backend on macOS (project-local dev database)",
    "Backend on Windows (project-local dev database)",
    "Frontend (types, tests, build, audit)",
    "Browser and accessibility (Playwright, axe)",
)


class Refused(Exception):
    pass


def _git(repo: Path, *args: str) -> str:
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if out.returncode != 0:
        raise Refused(f"git {' '.join(args)} failed in {repo}: {out.stderr.strip()}")
    return out.stdout.strip()


def _common_dir(repo: Path) -> Path:
    path = Path(_git(repo, "rev-parse", "--git-common-dir"))
    return (path if path.is_absolute() else repo / path).resolve()


def worktree_problems(main: Path, worktree: Path) -> list[str]:
    """Problems that make `worktree` an unsafe place to mutate (empty = safe)."""
    if not main.is_absolute() or not worktree.is_absolute():
        return ["both paths must be absolute"]
    if not worktree.is_dir():
        return [f"{worktree} does not exist"]
    if worktree.resolve() == main.resolve():
        return ["the worktree is the main checkout"]
    if not (worktree / ".git").is_file():                                   # a plain folder would resolve upward to whatever repository contains it
        return [f"{worktree} is not the root of a linked worktree"]
    try:
        problems = repo_guard.check(worktree, expected_root=worktree)
        if _common_dir(worktree) != _common_dir(main):
            problems.append("the worktree belongs to a different repository than the main checkout")
        if _git(worktree, "status", "--porcelain"):
            problems.append("the worktree is not clean")
    except Refused as e:
        return [str(e)]
    return problems


def pr_problems(pr: dict, branch: str, expect: str) -> list[str]:
    problems = []
    if branch == "main":
        problems.append("the branch to integrate cannot be main")
    if not re.fullmatch(r"[0-9a-f]{40}", expect):
        problems.append("the expected head must be a full 40-character commit SHA")
    if pr.get("state") != "OPEN":
        problems.append(f"the PR is {pr.get('state')}, not open")
    if pr.get("baseRefName") != "main":
        problems.append(f"the PR base is {pr.get('baseRefName')!r}, not main")
    if pr.get("headRefName") != branch:
        problems.append(f"the PR branch is {pr.get('headRefName')!r}, expected {branch!r}")
    if pr.get("headRefOid") != expect:
        problems.append(f"the PR head is {pr.get('headRefOid')}, expected {expect}")
    if pr.get("isCrossRepository"):
        problems.append("the PR comes from a fork")
    return problems


def check_problems(check_runs: list[dict]) -> list[str]:
    """Each required check must exist and its latest attempt must have succeeded."""
    problems = []
    for name in REQUIRED_CHECKS:
        attempts = sorted((r for r in check_runs if r["name"] == name), key=lambda r: r.get("started_at") or "")
        if not attempts:
            problems.append(f"check missing: {name}")
        elif attempts[-1].get("conclusion") != "success":
            problems.append(f"check {attempts[-1].get('conclusion') or attempts[-1].get('status')}: {name}")
    return problems


def push_args(branch: str) -> list[str]:
    return ["push", "origin", f"HEAD:refs/heads/{branch}"]


def _gh(*args: str) -> str:
    out = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        raise Refused(f"gh {' '.join(args)} failed: {out.stderr.strip()}")
    return out.stdout


def _refuse(problems: list[str]) -> None:
    if problems:
        raise Refused("\n  ".join(problems))


def run(action: str, number: int, main: Path, worktree: Path, branch: str, expect: str) -> str:
    _refuse(worktree_problems(main, worktree))
    fields = "state,baseRefName,headRefName,headRefOid,isCrossRepository"
    _refuse(pr_problems(json.loads(_gh("pr", "view", str(number), "-R", REPO, "--json", fields)), branch, expect))
    if action == "merge":
        runs = json.loads(_gh("api", f"repos/{REPO}/commits/{expect}/check-runs?per_page=100"))["check_runs"]
        _refuse(check_problems(runs))
        _gh("pr", "merge", str(number), "-R", REPO, "--merge", "--match-head-commit", expect)
        return f"#{number} merged at head {expect}"
    _git(worktree, "fetch", "-q", "origin")
    _refuse([] if _git(worktree, "rev-parse", f"refs/remotes/origin/{branch}") == expect else [f"origin/{branch} is not at {expect}"])
    _git(worktree, "checkout", "-q", "--detach", expect)                    # detached: no local branch is moved
    if subprocess.run(["git", "-C", str(worktree), "merge-base", "--is-ancestor", "origin/main", "HEAD"]).returncode == 0:
        return f"#{number} already contains origin/main; nothing pushed, head stays {expect}"
    try:
        _git(worktree, "merge", "-q", "--no-edit", "origin/main")
    except Refused:
        subprocess.run(["git", "-C", str(worktree), "merge", "--abort"])
        raise Refused("merging origin/main conflicts; resolve it by hand and have the result reviewed") from None
    _git(worktree, *push_args(branch))
    return f"#{number} updated with main; new head {_git(worktree, 'rev-parse', 'HEAD')} (wait for its checks)"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=["update", "merge"])
    ap.add_argument("pr", type=int)
    ap.add_argument("--main", required=True, help="absolute path of the main checkout")
    ap.add_argument("--worktree", required=True, help="absolute path of the linked worktree to work in")
    ap.add_argument("--branch", required=True)
    ap.add_argument("--expect", required=True, help="full SHA the PR head must be at")
    args = ap.parse_args(argv)
    try:
        print(run(args.action, args.pr, Path(args.main), Path(args.worktree), args.branch, args.expect))
    except Refused as e:
        print(f"REFUSED - nothing further was changed:\n  {e}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
