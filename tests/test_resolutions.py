"""Recorded discrepancy resolutions: a supervisor's attestation about a completed investigation. It is not the completion of the task and it moves no stock."""
import itertools
import threading

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

import test_tasks
from test_tasks import act, make, ok, supervise

world = test_tasks.world
_ids = itertools.count(1)


@pytest.fixture()
def team(client, world):
    supervise("otto")          # otto supervises LOC-A; vera is a member only
    return world


def investigated(client, team, who="vera", **over):
    task = ok(make(client, team, who, kind="inventory_discrepancy", med_id="MED-001", title="Recount the bin", **over))
    return ok(act(client, team, ok(act(client, team, task, "claim", who)), "complete", who))


def resolve(client, team, task, who="otto", **over):
    body = {"request_id": f"resolution-{next(_ids):04d}", "task_version": task["version"], "outcome": "no_discrepancy", "note": "Counted and matched"} | over
    return client.post(f"/tasks/{task['id']}/resolutions", headers=team[who], json=body)


def stock_total():
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    with db.session() as s:
        return s.execute(select(func.count(), func.sum(m.InventoryBalance.on_hand))).one()


def test_completing_the_investigation_records_no_resolution(client, team):
    task = investigated(client, team)
    assert task["state"] == "done" and task["resolutions"] == [] and task["may_resolve"] is False          # vera does not supervise
    assert ok(client.get(f"/tasks/{task['id']}", headers=team["otto"]))["may_resolve"] is True


def test_a_supervisor_records_what_was_found_beside_what_the_stock_record_said(client, team):
    before = stock_total()
    task = investigated(client, team)
    out = ok(resolve(client, team, task, outcome="record_error_found", evidence_ref="count sheet 14"))
    entry, = out["resolutions"]
    assert entry["current"] is True and entry["by"] == "otto" and entry["outcome"] == "record_error_found" and entry["evidence_ref"] == "count sheet 14"
    assert entry["stock_record"]["on_hand"] >= 0 and entry["stock_record"]["as_of"]
    assert out["state"] == "done" and out["version"] == task["version"] + 1          # recording is a change others must have seen
    assert [e["action"] for e in out["history"]][-1] == "resolve"
    assert stock_total() == before


def test_only_a_supervisor_of_that_location_or_an_administrator_may_record_one(client, team):
    task = investigated(client, team)
    assert resolve(client, team, task, who="vera").status_code == 403          # did the work, but confirming is not hers
    assert resolve(client, team, task, who="ana").status_code == 404           # another location: as if there were no such task
    assert client.post(f"/tasks/{task['id']}/resolutions", json={}).status_code == 401
    assert ok(client.get(f"/tasks/{task['id']}", headers=team["vera"]))["resolutions"] == []
    ok(resolve(client, team, task, who="adam"))


def test_a_revoked_supervisor_can_no_longer_record_or_read(client, team):
    from pharmacortex.api import db
    task = investigated(client, team)
    with db.session() as s:
        s.execute(text("delete from task_grants where user_id = (select id from users where username = 'otto')"))
        s.commit()
    assert resolve(client, team, task).status_code == 404
    assert client.get(f"/tasks/{task['id']}", headers=team["otto"]).status_code == 404


def test_a_supervisor_made_an_ordinary_member_may_read_but_not_confirm(client, team):
    from pharmacortex.api import db
    task = investigated(client, team)
    with db.session() as s:
        s.execute(text("update task_grants set supervisor = false where user_id = (select id from users where username = 'otto')"))
        s.commit()
    assert resolve(client, team, task).status_code == 403
    assert ok(client.get(f"/tasks/{task['id']}", headers=team["otto"]))["may_resolve"] is False


@pytest.mark.parametrize("over, status", [
    ({"note": "  "}, 422), ({"outcome": "corrected"}, 422), ({"outcome": "correction_attested"}, 422), ({"task_version": 1}, 409), ({"evidence_ref": "x" * 121}, 422)])
def test_what_is_missing_or_stale_is_refused(client, team, over, status):
    assert resolve(client, team, investigated(client, team), **over).status_code == status


def test_only_a_completed_discrepancy_investigation_can_be_resolved(client, team):
    open_one = ok(make(client, team, kind="inventory_discrepancy"))
    assert resolve(client, team, open_one).status_code == 409
    other = ok(make(client, team, kind="equipment"))
    finished = ok(act(client, team, ok(act(client, team, other, "claim")), "complete"))
    assert resolve(client, team, finished).status_code == 409


def test_a_repeated_submission_records_once_and_a_second_one_must_say_what_it_replaces(client, team):
    task = investigated(client, team)
    first = ok(resolve(client, team, task, request_id="the-same-form-1"))
    seen = {**task, "version": first["version"]}
    again = ok(resolve(client, team, task, request_id="the-same-form-1"))
    assert len(again["resolutions"]) == 1
    assert resolve(client, team, task, request_id="the-same-form-1", note="Different words").status_code == 409
    assert resolve(client, team, task, outcome="inconclusive", supersedes=first["resolutions"][0]["id"]).status_code == 409       # read before the first was recorded
    assert resolve(client, team, seen, outcome="inconclusive").status_code == 409
    assert resolve(client, team, seen, outcome="inconclusive", supersedes=999999).status_code == 409
    changed = ok(resolve(client, team, seen, outcome="inconclusive", supersedes=first["resolutions"][0]["id"]))
    assert [(r["outcome"], r["current"]) for r in changed["resolutions"]] == [("no_discrepancy", False), ("inconclusive", True)]


def test_reopening_supersedes_the_resolution_and_only_a_supervisor_may_then_reopen(client, team):
    task = investigated(client, team)
    task = ok(resolve(client, team, task))
    refused = act(client, team, task, "reopen", "vera", note="I disagree")          # vera created and owned it, but it has been confirmed
    assert refused.status_code == 403
    reopened = ok(act(client, team, task, "reopen", "otto", note="Count again"))
    assert [r["current"] for r in reopened["resolutions"]] == [False] and reopened["may_resolve"] is False
    done = ok(act(client, team, ok(act(client, team, reopened, "claim")), "complete"))
    assert [r["current"] for r in done["resolutions"]] == [False]
    assert len(ok(resolve(client, team, done))["resolutions"]) == 2


def test_two_confirmations_at_once_record_one(client, team):
    task = investigated(client, team)
    results = []
    threads = [threading.Thread(target=lambda who=who: results.append(resolve(client, team, task, who=who).status_code)) for who in ("otto", "adam")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(results) == [200, 409]
    assert len(ok(client.get(f"/tasks/{task['id']}", headers=team["otto"]))["resolutions"]) == 1


def test_the_record_and_its_audit_entry_are_written_together(client, team, monkeypatch):
    from pharmacortex.api import audit
    task = investigated(client, team)
    real = audit.add

    def fail(*a, **k):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(audit, "add", fail)
    assert resolve(client, team, task).status_code == 500
    monkeypatch.setattr(audit, "add", real)
    assert ok(client.get(f"/tasks/{task['id']}", headers=team["otto"]))["resolutions"] == []
    ok(resolve(client, team, task, note="Second try, PRIVATE-NOTE"))
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    with db.session() as s:
        row = s.scalars(select(m.AuditLog).where(m.AuditLog.action == "discrepancy.resolve").order_by(m.AuditLog.id.desc())).first()
        assert row.username == "otto" and row.detail["resolution"] == "no_discrepancy" and "PRIVATE" not in str(row.detail)


@pytest.mark.parametrize("statement", ["update discrepancy_resolutions set note = 'rewritten'", "delete from discrepancy_resolutions", "truncate discrepancy_resolutions"])
def test_the_runtime_role_cannot_rewrite_or_erase_a_resolution(client, team, statement):
    from pharmacortex.api import db
    ok(resolve(client, team, investigated(client, team)))
    with db.session() as s, pytest.raises(DBAPIError, match="permission denied for table discrepancy_resolutions"):
        s.execute(text(statement))


def test_a_reseed_removes_resolutions_with_their_tasks(client, team):
    from pharmacortex.api import db, repo
    from pharmacortex.api import models as m
    ok(resolve(client, team, investigated(client, team)))
    with db.session() as s:
        repo.clear_data(s)
        assert s.scalar(select(func.count()).select_from(m.DiscrepancyResolution)) == 0
        s.rollback()


def test_a_reopen_from_a_page_that_had_not_seen_the_resolution_is_refused(client, team):
    task = investigated(client, team)
    ok(resolve(client, team, task))
    assert act(client, team, task, "reopen", "adam", note="Count again").status_code == 409


def test_the_database_will_not_let_one_tasks_resolution_replace_anothers(client, team):
    from sqlalchemy.exc import IntegrityError

    from pharmacortex.api import db
    first = ok(resolve(client, team, investigated(client, team)))
    other = investigated(client, team)
    with db.session() as s, pytest.raises(IntegrityError):
        s.execute(text("insert into discrepancy_resolutions (task_id, task_version, outcome, note, supersedes, recorded_by, request_id, request_hash) "
                       "select :task, 1, 'inconclusive', 'direct', :old, id, 'direct-insert-1', 'x' from users where username = 'otto'"),
                  {"task": other["id"], "old": first["resolutions"][0]["id"]})
