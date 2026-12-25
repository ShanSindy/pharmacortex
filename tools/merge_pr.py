"""Guarded integration of one pull request. The caller states the branch and the head commit; both are verified before anything changes.

    python tools/merge_pr.py update PR --branch NAME --expect SHA   # ask GitHub to merge main into the PR branch
    python tools/merge_pr.py merge  PR --branch NAME --expect SHA   # merge the PR into main at exactly that head

Everything happens on GitHub, on github.com/ShanSindy/pharmacortex by name: no checkout, worktree, local branch, temporary file or `git push` is involved, so the
current directory and local git settings cannot redirect it. `update` uses GitHub's own branch update pinned to the expected head: it can only add a merge commit on
an open PR, and fails on a conflict (resolve that by hand, after `tools/repo_guard.py`). `merge` needs the head to contain main and all five checks to have
succeeded on it (branch protection lists fewer). A PR that is not open is refused."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time

HOST = "github.com"
REPO = "ShanSindy/pharmacortex"
ACTIONS_APP = "github-actions"
REQUIRED_CHECKS = (
    "Backend (lint, types, tests, audit)",
    "Backend on macOS (project-local dev database)",
    "Backend on Windows (project-local dev database)",
    "Frontend (types, tests, build, audit)",
    "Browser and accessibility (Playwright, axe)",
)
POLL_SECONDS, POLL_ATTEMPTS = 3, 30


class Refused(Exception):
    pass


def _gh(*args: str) -> str:
    out = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if out.returncode != 0:
        raise Refused(f"gh {' '.join(args)} failed: {out.stderr.strip()}")
    return out.stdout


def _api(path: str, *args: str) -> dict:
    return json.loads(_gh("api", "--hostname", HOST, f"repos/{REPO}/{path}", *args))


def _pr(number: int) -> dict:
    return json.loads(_gh("pr", "view", str(number), "-R", f"{HOST}/{REPO}", "--json", "state,baseRefName,headRefName,headRefOid,isCrossRepository,mergeCommit"))


def _refuse(problems: list[str]) -> None:
    if problems:
        raise Refused("\n  ".join(problems))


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


def check_problems(payload: dict) -> list[str]:
    """Each required check must have been run by GitHub Actions, and its newest run (by id: a queued one may have no start time) must have succeeded."""
    runs = payload["check_runs"]
    if payload["total_count"] > len(runs):
        return [f"{payload['total_count']} check runs exist but only {len(runs)} were read"]
    problems = []
    for name in REQUIRED_CHECKS:
        attempts = [r for r in runs if r["name"] == name and r["app"]["slug"] == ACTIONS_APP]
        if not attempts:
            problems.append(f"check missing: {name}")
            continue
        newest = max(attempts, key=lambda r: r["id"])
        if newest["status"] != "completed" or newest["conclusion"] != "success":
            problems.append(f"check {newest['conclusion'] or newest['status']}: {name}")
    return problems


def _behind_main(sha: str) -> int:
    return int(_api(f"compare/main...{sha}")["behind_by"])


def _after_write(what: str, step):
    """Run `step`; if it fails, say that the change was already requested, so the failure is not read as "nothing happened"."""
    try:
        return step()
    except Refused as e:
        raise Refused(f"{what} was requested and may have happened; check the PR before doing anything else\n  {e}") from None


def _updated_head(number: int, expect: str) -> str:
    for _ in range(POLL_ATTEMPTS):
        head = _pr(number)["headRefOid"]
        if head != expect:
            break
        time.sleep(POLL_SECONDS)
    else:
        raise Refused(f"the head is still {expect}")
    parents = [p["sha"] for p in _api(f"commits/{head}")["parents"]]
    if len(parents) != 2 or parents[0] != expect or _api(f"compare/main...{parents[1]}")["ahead_by"] != 0:
        raise Refused(f"the new head {head} is not a merge of main onto {expect}; someone else may have pushed, review the branch")
    return head


def update(number: int, branch: str, expect: str) -> str:
    _refuse(pr_problems(_pr(number), branch, expect))
    if _behind_main(expect) == 0:
        return f"#{number} already contains main; nothing changed, head stays {expect}"
    _api(f"pulls/{number}/update-branch", "-X", "PUT", "-f", f"expected_head_sha={expect}")
    head = _after_write("the update", lambda: _updated_head(number, expect))
    return f"#{number} updated with main; new head {head} (wait for its checks)"


def merge(number: int, branch: str, expect: str) -> str:
    _refuse(pr_problems(_pr(number), branch, expect))
    behind = _behind_main(expect)
    _refuse([f"the head is {behind} commit(s) behind main; update it and let the checks run"] if behind else [])
    _refuse(check_problems(_api(f"commits/{expect}/check-runs?per_page=100&filter=all")))
    _gh("pr", "merge", str(number), "-R", f"{HOST}/{REPO}", "--merge", "--match-head-commit", expect)
    after = _after_write("the merge", lambda: _pr(number))
    if after.get("state") != "MERGED":
        raise Refused(f"gh reported success but the PR is {after.get('state')}; check it before doing anything else")
    return f"#{number} merged at head {expect} as {after['mergeCommit']['oid']}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=["update", "merge"])
    ap.add_argument("pr", type=int)
    ap.add_argument("--branch", required=True)
    ap.add_argument("--expect", required=True, help="full SHA the PR head must be at")
    args = ap.parse_args(argv)
    try:
        print((update if args.action == "update" else merge)(args.pr, args.branch, args.expect))
    except Refused as e:
        print(f"REFUSED:\n  {e}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
