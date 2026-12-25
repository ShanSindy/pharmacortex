"""The guarded integration tool must act only on the stated PR at the stated head, on the named repository. No network: `gh` is replaced."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import merge_pr  # noqa: E402

SHA, NEW, MAIN = "a" * 40, "b" * 40, "c" * 40


def pr(**over):
    return {"state": "OPEN", "baseRefName": "main", "headRefName": "feat/x", "headRefOid": SHA, "isCrossRepository": False, "mergeCommit": None, **over}


def run(name, id=1, status="completed", conclusion="success", app="github-actions"):
    return {"name": name, "id": id, "status": status, "conclusion": conclusion, "app": {"slug": app}}


def checks(*extra, drop=0):
    runs = [run(n) for n in merge_pr.REQUIRED_CHECKS][drop:] + list(extra)
    return {"total_count": len(runs), "check_runs": runs}


class GitHub:
    """Answers the calls the tool makes; records every one that could change something."""

    def __init__(self, behind=1, parents=(SHA, MAIN), updated=NEW, **over):
        self.pr, self.behind, self.parents, self.updated = pr(**over), behind, parents, updated
        self.checks, self.calls, self.writes, self.merges = checks(), [], [], True

    def __call__(self, *args):
        self.calls.append(args)
        if args[:2] == ("pr", "view"):
            return json.dumps(self.pr)
        if args[:2] == ("pr", "merge"):
            self.writes.append(args)
            if self.merges:
                self.pr.update(state="MERGED", mergeCommit={"oid": MAIN})
            return ""
        path = args[3]
        if path.endswith("update-branch"):
            self.writes.append(args)
            self.pr["headRefOid"] = self.updated
            return "{}"
        if "/compare/" in path:
            return json.dumps({"behind_by": self.behind, "ahead_by": 0 if path.endswith(MAIN) else 3})
        if path.endswith("check-runs?per_page=100&filter=all"):
            return json.dumps(self.checks)
        return json.dumps({"parents": [{"sha": s} for s in self.parents]})


@pytest.fixture()
def hub(monkeypatch):
    def make(**kwargs):
        fake = GitHub(**kwargs)
        monkeypatch.setattr(merge_pr, "_gh", fake)
        monkeypatch.setattr(merge_pr, "POLL_SECONDS", 0)
        return fake
    return make


def test_update_asks_github_for_the_merge_pinned_to_the_expected_head(hub):
    gh = hub()
    assert NEW in merge_pr.update(7, "feat/x", SHA)
    assert gh.writes == [("api", "--hostname", "github.com", "repos/ShanSindy/pharmacortex/pulls/7/update-branch", "-X", "PUT", "-f", f"expected_head_sha={SHA}")]


def test_every_call_names_the_repository_and_host(hub):
    gh = hub()
    merge_pr.update(7, "feat/x", SHA)
    gh.pr["headRefOid"], gh.behind = SHA, 0
    merge_pr.merge(7, "feat/x", SHA)
    for call in gh.calls:
        assert "github.com/ShanSindy/pharmacortex" in call or (call[:3] == ("api", "--hostname", "github.com") and call[3].startswith("repos/ShanSindy/pharmacortex/"))


def test_a_head_that_already_contains_main_is_left_alone(hub):
    gh = hub(behind=0)
    assert "nothing changed" in merge_pr.update(7, "feat/x", SHA) and gh.writes == []


@pytest.mark.parametrize("over, word", [({"state": "MERGED"}, "MERGED"), ({"state": "CLOSED"}, "CLOSED"), ({"baseRefName": "dev"}, "base"),
                                        ({"headRefName": "feat/y"}, "branch"), ({"headRefOid": "d" * 40}, "head"), ({"isCrossRepository": True}, "fork")])
@pytest.mark.parametrize("action", [merge_pr.update, merge_pr.merge])
def test_a_pr_that_is_not_what_was_expected_is_never_changed(hub, action, over, word):
    gh = hub(**over)
    with pytest.raises(merge_pr.Refused, match=word):
        action(7, "feat/x", SHA)
    assert gh.writes == []


@pytest.mark.parametrize("branch, expect", [("main", SHA), ("feat/x", "a" * 7)])
def test_main_and_abbreviated_shas_are_refused(hub, branch, expect):
    gh = hub(headRefName=branch, headRefOid=expect)
    with pytest.raises(merge_pr.Refused):
        merge_pr.update(7, branch, expect)
    assert gh.writes == []


@pytest.mark.parametrize("over, word", [({"updated": SHA}, "still"), ({"parents": ("d" * 40, MAIN)}, "not a merge"), ({"parents": (SHA,)}, "not a merge"),
                                        ({"parents": (SHA, "d" * 40)}, "not a merge"), ({"updated": SHA}, "may have happened")])
def test_an_update_that_did_not_turn_out_as_asked_is_reported(hub, over, word):
    hub(**over)
    with pytest.raises(merge_pr.Refused, match=word):
        merge_pr.update(7, "feat/x", SHA)


def test_merge_pins_the_head_and_reports_the_merge_commit(hub):
    gh = hub(behind=0)
    assert MAIN in merge_pr.merge(7, "feat/x", SHA)
    assert gh.writes[0][-2:] == ("--match-head-commit", SHA)


@pytest.mark.parametrize("setup, word", [(lambda g: setattr(g, "behind", 2), "behind main"), (lambda g: setattr(g, "checks", checks(drop=1)), "missing")])
def test_merge_refuses_before_merging(hub, setup, word):
    gh = hub(behind=0)
    setup(gh)
    with pytest.raises(merge_pr.Refused, match=word):
        merge_pr.merge(7, "feat/x", SHA)
    assert gh.writes == []


def test_a_merge_that_did_not_happen_is_not_reported_as_one(hub):
    hub(behind=0).merges = False
    with pytest.raises(merge_pr.Refused, match="OPEN"):
        merge_pr.merge(7, "feat/x", SHA)


FIRST = merge_pr.REQUIRED_CHECKS[0]


def test_all_five_must_have_succeeded():
    assert len(merge_pr.REQUIRED_CHECKS) == 5 and merge_pr.check_problems(checks()) == []


@pytest.mark.parametrize("status, conclusion", [("completed", "cancelled"), ("completed", "failure"), ("completed", "skipped"), ("in_progress", None), ("queued", None)])
def test_the_newest_run_of_a_check_decides(status, conclusion):
    assert merge_pr.check_problems(checks(run(FIRST, id=2, status=status, conclusion=conclusion)))


def test_another_app_cannot_stand_in_for_or_override_the_workflow():
    assert merge_pr.check_problems(checks(run(FIRST, id=9, app="someone-else"), drop=1))
    assert merge_pr.check_problems(checks(run(FIRST, id=2, conclusion="failure"), run(FIRST, id=9, app="someone-else")))


def test_unread_check_runs_are_refused():
    assert merge_pr.check_problems({**checks(), "total_count": 101})


def test_the_check_names_are_the_ones_the_workflow_reports():
    workflow = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert all(f"name: {name}" in workflow for name in merge_pr.REQUIRED_CHECKS)
