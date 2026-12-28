"""Operational tasks: who may write, which transitions exist, concurrent and repeated requests, history, database privileges and reseeding."""
import datetime as dt
import itertools
import threading

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

_ids = itertools.count(1)


@pytest.fixture()
def world(client, tokens):
    """vera (viewer) may write at LOC-A, ana (analyst) at LOC-B; otto (viewer) at LOC-A; adam is the administrator. No tasks."""
    from pharmacortex.api import db, security
    from pharmacortex.api import models as m
    with db.session() as s:
        if s.scalar(select(m.User).where(m.User.username == "otto")) is None:
            s.add(m.User(username="otto", password_hash=security.hash_password("otto-test-password-123"), role="viewer"))
            s.flush()
        s.execute(text("delete from tasks"))
        s.execute(text("delete from task_grants"))
        for name, location in (("vera", "LOC-A"), ("otto", "LOC-A"), ("ana", "LOC-B")):
            s.add(m.TaskGrant(user_id=s.scalar(select(m.User.id).where(m.User.username == name)), location_id=location))
        s.commit()
    r = client.post("/auth/login", json={"username": "otto", "password": "otto-test-password-123"})
    yield {**tokens, "otto": {"Authorization": f"Bearer {r.json()['access_token']}"}}
    with db.session() as s:
        s.execute(text("delete from tasks"))
        s.execute(text("delete from task_grants"))
        s.commit()


def make(client, world, who="vera", **over):
    body = {"request_id": f"test-request-{next(_ids)}", "location_id": "LOC-A", "kind": "restock", "title": "Check the shelf"} | over
    return client.post("/tasks", headers=world[who], json=body)


def act(client, world, task, action, who="vera", **over):
    return client.post(f"/tasks/{task['id']}/actions", headers=world[who], json={"action": action, "version": task["version"]} | over)


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def count(model, *where):
    from pharmacortex.api import db
    with db.session() as s:
        return s.scalar(select(func.count()).select_from(model).where(*where))


def test_every_task_route_needs_a_token(client):
    for method, path in (("get", "/tasks"), ("get", "/tasks/1"), ("get", "/tasks/access"), ("get", "/tasks/assignees?location=LOC-A"), ("post", "/tasks"),
                         ("post", "/tasks/1/actions")):
        assert getattr(client, method)(path).status_code == 401, path


def supervise(who, location="LOC-A"):
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    with db.session() as s:
        s.get(m.TaskGrant, (s.scalar(select(m.User.id).where(m.User.username == who)), location)).supervisor = True
        s.commit()


def test_reading_and_writing_are_both_limited_to_the_members_of_the_location(client, world):
    assert make(client, world, "vera", location_id="LOC-B").status_code == 403
    assert make(client, world, "ana", location_id="LOC-A").status_code == 403         # a higher role is not membership
    task = ok(make(client, world, "vera", title="Only for LOC-A", note="LOC-A note"))
    elsewhere = ok(make(client, world, "ana", location_id="LOC-B", title="Only for LOC-B"))
    hidden = client.get(f"/tasks/{task['id']}", headers=world["ana"])
    missing = client.get("/tasks/999999", headers=world["ana"])
    assert hidden.status_code == missing.status_code == 404 and hidden.json() == missing.json()      # existence is not disclosed
    for action, extra in (("claim", {}), ("comment", {"note": "seen"}), ("escalate", {"note": "urgent"}), ("cancel", {"note": "not needed"})):
        r = act(client, world, task, action, "ana", **extra)
        assert r.status_code == 404 and "LOC-A" not in r.text, action
    assert [x["id"] for x in ok(client.get("/tasks?state=all", headers=world["ana"]))["items"]] == [elsewhere["id"]]
    for query in ("?location=LOC-A", "?location=LOC-A&state=all&escalated=true", "?location=LOC-A&overdue=true"):
        r = client.get(f"/tasks{query}", headers=world["ana"])
        assert r.status_code == 403 and "Only for LOC-A" not in r.text, query
    assert ok(client.get("/tasks?state=all", headers=world["adam"]))["total"] == 2      # an administrator covers every location
    assert ok(act(client, world, task, "claim", "adam"))["owner"] == "adam"


def test_someone_without_any_location_sees_no_task_and_is_told_the_scope(client, world):
    from pharmacortex.api import db
    ok(make(client, world))
    with db.session() as s:
        s.execute(text("delete from task_grants where user_id = (select id from users where username = 'ana')"))
        s.commit()
    listed = ok(client.get("/tasks?state=all", headers=world["ana"]))
    assert (listed["items"], listed["total"], listed["locations"]) == ([], 0, [])


def test_a_refused_read_is_audited(client, world):
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    task = ok(make(client, world))
    client.get(f"/tasks/{task['id']}", headers=world["ana"])
    client.get("/tasks?location=LOC-A", headers=world["ana"])
    with db.session() as s:
        rows = list(s.scalars(select(m.AuditLog).where(m.AuditLog.username == "ana", m.AuditLog.action == "forbidden", m.AuditLog.entity == "task").order_by(m.AuditLog.id.desc()).limit(2)))
    assert [r.entity_id for r in rows] == [None, str(task["id"])]


def test_a_supervisor_manages_others_tasks_only_at_the_supervised_location(client, world):
    task = ok(act(client, world, ok(make(client, world, "vera")), "claim", "vera"))
    assert act(client, world, task, "complete", "otto").status_code == 403
    supervise("otto")
    assert ok(client.get("/tasks/access", headers=world["otto"]))["supervises"] == ["LOC-A"]
    assert ok(client.get("/tasks/access", headers=world["vera"]))["supervises"] == []
    task = ok(act(client, world, task, "assign", "otto", owner="otto"))
    task = ok(act(client, world, task, "update", "otto", priority="urgent"))
    task = ok(act(client, world, task, "cancel", "otto", note="not needed"))
    assert ok(act(client, world, task, "reopen", "otto", note="needed after all"))["state"] == "open"
    other = ok(make(client, world, "ana", location_id="LOC-B"))
    assert act(client, world, other, "cancel", "otto", note="not mine").status_code == 404


def test_only_the_owner_creator_or_an_administrator_may_change_someone_elses_task(client, world):
    task = ok(make(client, world, "vera"))
    task = ok(act(client, world, task, "claim", "vera"))
    for action, extra in (("complete", {}), ("release", {}), ("cancel", {"note": "not mine"}), ("assign", {"owner": "otto"}), ("update", {"priority": "urgent"})):
        assert act(client, world, task, action, "otto", **extra).status_code == 403, action
    task = ok(act(client, world, task, "comment", "otto", note="I can help"))         # anyone with the grant may comment
    assert ok(act(client, world, task, "complete", "adam"))["state"] == "done"


def test_revoking_a_grant_stops_even_the_owner_and_creator(client, world):
    from pharmacortex.api import db
    task = ok(act(client, world, ok(make(client, world)), "claim"))
    with db.session() as s:
        s.execute(text("delete from task_grants where user_id = (select id from users where username = 'vera')"))
        s.commit()
    assert act(client, world, task, "complete").status_code == 404
    assert client.get(f"/tasks/{task['id']}", headers=world["vera"]).status_code == 404     # reading stops with the membership
    assert ok(client.get("/tasks/access", headers=world["vera"]))["locations"] == []


def test_an_owner_must_be_an_active_user_with_access_to_the_location(client, world):
    task = ok(make(client, world))
    assert ok(client.get("/tasks/assignees?location=LOC-A", headers=world["vera"]))["items"] == ["adam", "otto", "vera"]
    for who in ("ana", "nobody", None):
        assert act(client, world, task, "assign", owner=who).status_code == 422, who
    task = ok(act(client, world, task, "assign", owner="otto"))
    assert (task["owner"], task["state"]) == ("otto", "open")
    assert act(client, world, task, "claim", "adam").status_code == 409               # proposed to someone else: reassign, do not take
    assert ok(act(client, world, task, "claim", "otto"))["state"] == "in_progress"
    assert client.get("/tasks/assignees?location=LOC-B", headers=world["vera"]).status_code == 403


def test_the_lifecycle_allows_only_its_transitions_and_keeps_history(client, world):
    task = ok(make(client, world, note="found on the morning round"))
    for action in ("complete", "release", "reopen"):
        assert act(client, world, task, action, note="too early").status_code == 409, action
    task = ok(act(client, world, task, "claim"))
    task = ok(act(client, world, task, "release"))
    assert (task["state"], task["owner"]) == ("open", None)
    task = ok(act(client, world, ok(act(client, world, task, "claim")), "complete", note="shelf refilled"))
    for action in ("claim", "complete", "cancel", "assign", "escalate", "update"):
        assert act(client, world, task, action, note="after done", owner="vera", priority="high").status_code == 409, action
    assert act(client, world, task, "reopen").status_code == 422                      # reopening needs a reason
    task = ok(act(client, world, task, "reopen", note="shelf empty again"))
    assert (task["state"], task["owner"]) == ("open", None)
    task = ok(act(client, world, task, "cancel", note="handled another way"))
    history = [(e["action"], e["from_state"], e["to_state"]) for e in task["history"]]
    assert history == [("create", None, "open"), ("claim", "open", "in_progress"), ("release", "in_progress", "open"), ("claim", "open", "in_progress"),
                       ("complete", "in_progress", "done"), ("reopen", "done", "open"), ("cancel", "open", "cancelled")]
    assert task["history"][0]["note"] == "found on the morning round"


def test_an_escalation_is_acknowledged_by_someone_else_and_is_not_completion(client, world):
    task = ok(make(client, world))
    assert act(client, world, task, "acknowledge").status_code == 409
    task = ok(act(client, world, task, "escalate", note="needed today"))
    assert task["escalation"]["by"] == "vera" and task["escalation"]["acknowledged_by"] is None and task["state"] == "open"
    assert act(client, world, task, "escalate", note="again").status_code == 409
    assert act(client, world, task, "acknowledge").status_code == 409                 # not by the person who raised it
    assert [t["id"] for t in ok(client.get("/tasks?escalated=true", headers=world["vera"]))["items"]] == [task["id"]]
    task = ok(act(client, world, task, "acknowledge", "otto"))
    assert task["escalation"]["acknowledged_by"] == "otto" and task["state"] == "open"
    assert ok(client.get("/tasks?escalated=true", headers=world["vera"]))["items"] == []


def test_a_stale_version_is_refused_and_a_comment_does_not_make_others_stale(client, world):
    task = ok(make(client, world))
    commented = ok(act(client, world, task, "comment", "otto", note="looking"))
    assert commented["version"] == task["version"]
    claimed = ok(act(client, world, task, "claim"))
    assert claimed["version"] == task["version"] + 1
    assert act(client, world, task, "cancel", note="old page").status_code == 409


def test_concurrent_claims_leave_one_owner(client, world):
    from pharmacortex.api import models as m
    task = ok(make(client, world))
    barrier, results = threading.Barrier(3), []

    def claim(who):
        barrier.wait()
        results.append(act(client, world, task, "claim", who).status_code)

    threads = [threading.Thread(target=claim, args=(w,)) for w in ("vera", "otto", "adam")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(results) == [200, 409, 409]
    assert count(m.TaskEvent, m.TaskEvent.task_id == task["id"], m.TaskEvent.action == "claim") == 1


def test_a_repeated_submission_creates_one_task_even_when_concurrent(client, world):
    from pharmacortex.api import models as m
    barrier, results = threading.Barrier(4), []

    def submit():
        barrier.wait()
        results.append(make(client, world, request_id="same-request-id-1"))

    threads = [threading.Thread(target=submit) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert [r.status_code for r in results] == [200] * 4, [r.text for r in results]
    assert len({r.json()["id"] for r in results}) == 1 and sorted(r.json()["duplicate"] for r in results) == [False, True, True, True]
    assert count(m.Task) == 1 and count(m.TaskEvent) == 1
    first = results[0].json()["id"]
    for over in ({"title": "Something else"}, {"priority": "urgent"}, {"due_date": "2030-01-01"}, {"note": "added on retry"}, {"med_id": "MED-001"}):
        r = make(client, world, request_id="same-request-id-1", **over)
        assert r.status_code == 409 and r.json()["error"]["message"]["task_id"] == first, over
    assert count(m.Task) == 1
    assert ok(make(client, world, "otto", request_id="same-request-id-1"))["duplicate"] is False        # ids are per creator


@pytest.mark.parametrize("over", [
    {"title": "  "}, {"title": "a"}, {"title": "x" * 121}, {"title": "two\nlines"}, {"kind": "compounding"}, {"priority": "low"}, {"location_id": "LOC-Z"},
    {"med_id": "MED-999"}, {"request_id": "short"}, {"recommendation_id": 999999}, {"po_id": "PO-NOPE"}, {"recommendation_id": 1, "po_id": "PO-000000"},
    {"note": "x" * 501}, {"patient_id": "123"}, {"state": "done"}, {"title": "abc\u202edef"}, {"title": "abc\u200bdef"}, {"note": "nul\x00here"},
    {"location_id": "LOC-\x00"}, {"po_id": "PO\x00"},
])
def test_bad_or_unexpected_input_is_refused_and_nothing_is_stored(client, world, over):
    from pharmacortex.api import models as m
    assert make(client, world, "adam", **over).status_code == 422
    assert count(m.Task) == 0


def test_missing_tasks_and_locations_are_reported_not_shown_as_empty(client, world):
    assert client.get("/tasks/999999", headers=world["vera"]).status_code == 404
    assert client.get("/tasks/99999999999999", headers=world["vera"]).status_code == 404
    assert client.post("/tasks/999999/actions", headers=world["vera"], json={"action": "claim", "version": 1}).status_code == 404
    assert client.get("/tasks?location=LOC-Z", headers=world["vera"]).status_code == 404


def test_filters_ordering_pagination_and_overdue_use_the_server_date(client, world):
    today = dt.datetime.now(dt.UTC).date()
    late = ok(make(client, world, title="late one", due_date=str(today - dt.timedelta(days=1))))
    due = ok(make(client, world, title="due today", due_date=str(today), kind="equipment"))
    urgent = ok(make(client, world, title="urgent one", priority="urgent"))
    done = ok(act(client, world, ok(act(client, world, ok(make(client, world, title="finished", due_date=str(today - dt.timedelta(days=9)))), "claim")), "complete"))
    ok(act(client, world, due, "claim", "otto"))

    def ids(query, who="vera"):
        return [t["id"] for t in ok(client.get(f"/tasks{query}", headers=world[who]))["items"]]

    assert ids("") == [urgent["id"], late["id"], due["id"]]
    assert ids("?overdue=true") == [late["id"]]                                        # due today is not overdue; finished tasks never are
    assert ids("?state=done") == [done["id"]] and done["overdue"] is False
    assert ids("?kind=equipment") == [due["id"]] and ids("?priority=urgent") == [urgent["id"]]
    assert ids("?mine=true", "otto") == [due["id"]] and ids("?mine=true") == []
    body = ok(client.get("/tasks?state=all&page=2&page_size=3", headers=world["vera"]))
    assert body["total"] == 4 and len(body["items"]) == 1 and body["today"] == str(today) and body["data_as_of"]
    assert client.get("/tasks?location=LOC-B", headers=world["vera"]).status_code == 403      # refused, not shown as empty
    assert client.get("/tasks?page_size=100000", headers=world["vera"]).status_code == 422


def test_a_restock_task_points_at_a_recommendation_and_changes_nothing_else(client, world):
    from pharmacortex.api import db, repo
    from pharmacortex.api import models as m
    with db.session() as s:
        as_of = repo.data_as_of(s)
        rec = s.scalar(select(m.Recommendation).limit(1))
        if rec is None:
            rec = m.Recommendation(as_of=as_of, location_id="LOC-A", med_id="MED-001", advised_qty=10, rationale={})
            s.add(rec)
            s.commit()
        rid, location, med, status = rec.id, rec.location_id, rec.med_id, rec.status
        signature = repo.data_signature(s)
    other = "LOC-B" if location != "LOC-B" else "LOC-A"
    assert make(client, world, "adam", location_id=other, recommendation_id=rid).status_code == 422
    assert make(client, world, "adam", location_id=location, recommendation_id=rid, med_id="MED-002" if med != "MED-002" else "MED-001").status_code == 422
    task = ok(make(client, world, "adam", location_id=location, recommendation_id=rid))
    assert task["med_id"] == med and task["source_data_date"] == str(as_of)
    assert task["source"]["status"] == status and task["source"]["kind"] == "recommendation"
    ok(act(client, world, ok(act(client, world, task, "claim", "adam")), "complete", "adam"))
    with db.session() as s:
        assert s.get(m.Recommendation, rid).status == status
        assert repo.data_signature(s) == signature


def test_audit_entries_commit_with_the_change_and_never_carry_free_text(client, world, monkeypatch):
    from pharmacortex.api import audit, db
    from pharmacortex.api import models as m
    task = ok(make(client, world, title="SECRET-TITLE", note="SECRET-NOTE"))
    ok(act(client, world, task, "escalate", note="SECRET-REASON"))
    with db.session() as s:
        rows = s.scalars(select(m.AuditLog).where(m.AuditLog.entity == "task", m.AuditLog.entity_id == str(task["id"])).order_by(m.AuditLog.id)).all()
        assert [r.action for r in rows] == ["task.create", "task.escalate"] and rows[0].username == "vera"
        assert "SECRET" not in str([r.detail for r in rows])
    real = audit.add
    monkeypatch.setattr(audit, "add", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("audit unavailable")))
    assert act(client, world, {**task, "version": 2}, "claim").status_code == 500
    monkeypatch.setattr(audit, "add", real)
    after = ok(client.get(f"/tasks/{task['id']}", headers=world["vera"]))
    assert after["state"] == "open" and len(after["history"]) == 2


@pytest.mark.parametrize("statement", ["update task_events set note = 'rewritten'", "delete from task_events", "truncate task_events"])
def test_the_runtime_role_cannot_rewrite_or_erase_history(client, world, statement):
    from pharmacortex.api import db
    ok(make(client, world, note="original"))
    with db.session() as s:
        with pytest.raises(DBAPIError, match="permission denied for table task_events"):
            s.execute(text(statement))


def test_a_reseed_removes_tasks_and_history_and_keeps_grants_and_audit(client, world):
    """Runs the reseed's own delete step as the runtime role and rolls it back, so the shared test data stays."""
    from pharmacortex.api import db, repo
    from pharmacortex.api import models as m
    ok(make(client, world, note="before reseed"))
    with db.session() as s:
        audited = s.scalar(select(func.count()).select_from(m.AuditLog))
        repo.clear_data(s)
        assert s.scalar(select(func.count()).select_from(m.Task)) == 0
        assert s.scalar(select(func.count()).select_from(m.TaskEvent)) == 0
        assert s.scalar(select(func.count()).select_from(m.TaskGrant)) == 3
        assert s.scalar(select(func.count()).select_from(m.AuditLog)) == audited
        s.rollback()
    assert count(m.Task) == 1


def test_the_operator_grants_and_revokes_task_access_and_it_is_audited(client, world, capsys):
    from pharmacortex import cli
    from pharmacortex.api import db
    from pharmacortex.api import models as m

    def run(cmd, user, location, supervisor=False):
        cli.task_grant(type("A", (), {"cmd": cmd, "username": user, "location": location, "supervisor": supervisor})())

    def supervised():
        return ok(client.get("/tasks/access", headers=world["ana"]))["supervises"]

    run("grant-tasks", "ana", "LOC-C")
    assert ok(client.get("/tasks/access", headers=world["ana"]))["locations"] == ["LOC-B", "LOC-C"]
    run("grant-tasks", "ana", "LOC-C", supervisor=True)
    assert supervised() == ["LOC-C"]
    run("grant-tasks", "ana", "LOC-C")             # granting again without the flag takes supervision away
    assert supervised() == []
    run("revoke-tasks", "ana", "LOC-C")
    run("revoke-tasks", "ana", "LOC-C")
    assert ok(client.get("/tasks/access", headers=world["ana"]))["locations"] == ["LOC-B"]
    with pytest.raises(SystemExit):
        run("grant-tasks", "ana", "LOC-Z")
    with pytest.raises(SystemExit):
        run("grant-tasks", "nobody", "LOC-A")
    with db.session() as s:
        actions = s.scalars(select(m.AuditLog.action).where(m.AuditLog.entity == "user", m.AuditLog.entity_id == "ana").order_by(m.AuditLog.id)).all()
    assert actions[-4:] == ["task.grant", "task.grant", "task.grant", "task.revoke"]
    assert "nothing to change" in capsys.readouterr().out


def test_control_characters_in_queries_are_refused_not_server_errors(client, world):
    for path in ("/tasks?location=%00", "/tasks/assignees?location=%00"):
        assert client.get(path, headers=world["vera"]).status_code == 422, path


def test_an_assigned_open_task_can_be_released_and_an_update_records_what_changed(client, world):
    task = ok(make(client, world))
    assert act(client, world, task, "release").status_code == 409                      # nothing to release
    task = ok(act(client, world, task, "assign", owner="otto"))
    task = ok(act(client, world, task, "release", "otto"))
    assert (task["owner"], task["state"]) == (None, "open")
    task = ok(act(client, world, task, "update", priority="urgent", due_date="2030-01-02"))
    assert task["history"][-1]["changes"] == "priority normal to urgent; due date none to 2030-01-02"
    task = ok(act(client, world, task, "update", clear_due_date=True))
    assert task["history"][-1]["changes"] == "due date 2030-01-02 to none" and task["due_date"] is None
    assert act(client, world, task, "update", priority="urgent").status_code == 422


def test_a_reused_request_id_does_not_point_at_a_task_the_caller_can_no_longer_see(client, world):
    from pharmacortex.api import db
    first = ok(make(client, world, "vera", request_id="reused-form-id"))
    with db.session() as s:
        s.execute(text("update task_grants set location_id = 'LOC-B' where user_id = (select id from users where username = 'vera')"))
        s.commit()
    r = make(client, world, "vera", request_id="reused-form-id", location_id="LOC-B")
    assert r.status_code == 409 and "task_id" not in r.text and f"task {first['id']}" not in r.text


def test_revoking_a_supervisor_records_that_supervision_was_removed(client, world):
    from pharmacortex import cli
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    supervise("otto")
    cli.task_grant(type("A", (), {"cmd": "revoke-tasks", "username": "otto", "location": "LOC-A"})())
    with db.session() as s:
        last = s.scalars(select(m.AuditLog).where(m.AuditLog.action == "task.revoke").order_by(m.AuditLog.id.desc()).limit(1)).one()
    assert last.detail["supervisor"] == "yes"
