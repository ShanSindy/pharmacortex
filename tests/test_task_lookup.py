"""The guided lookup over operational tasks: read-only, location-scoped, no free text, never an all-clear."""
import test_tasks
from test_tasks import act, make, ok

world = test_tasks.world


def look(client, world, **params):
    return client.get("/assistant/query", headers=world["vera"], params={"category": "tasks", "location_id": "LOC-A"} | params)


def test_lists_unfinished_tasks_of_one_location_without_their_free_text(client, world):
    first = ok(make(client, world, title="Secret wording", note="More wording", priority="urgent", due_date="2000-01-01"))
    done = ok(make(client, world, title="Finished"))
    ok(act(client, world, ok(act(client, world, done, "claim")), "complete"))
    ok(make(client, world, who="ana", location_id="LOC-B"))
    out = ok(look(client, world))
    assert [r["id"] for r in out["tables"][0]["rows"]] == [first["id"]]
    assert out["summary"][0].startswith("1 unfinished tasks are recorded at LOC-A now: 1 overdue, 0 with an escalation waiting, 1 without an owner.")
    assert "wording" not in str(out)
    assert out["evidence"] == [f"task:{first['id']}"]
    assert any("today" in x for x in out["limitations"])


def test_nothing_recorded_is_not_reported_as_nothing_to_do(client, world):
    out = ok(look(client, world))
    assert out["tables"][0]["rows"] == [] and any("does not mean" in x for x in out["limitations"])


def test_filters_are_validated(client, world):
    assert look(client, world, location_id="LOC-Z").status_code == 422
    assert look(client, world, days=30, supplier_id="SUP-1").status_code == 422


def test_the_lookup_has_the_same_location_boundary_as_the_task_list(client, world):
    from sqlalchemy import select

    from pharmacortex.api import db
    from pharmacortex.api import models as m
    ok(make(client, world, title="Secret wording", note="More wording"))
    r = client.get("/assistant/query", headers=world["ana"], params={"category": "tasks", "location_id": "LOC-A"})
    assert r.status_code == 403 and "wording" not in r.text and "unfinished tasks are recorded" not in r.text
    with db.session() as s:
        last = s.scalars(select(m.AuditLog).where(m.AuditLog.username == "ana", m.AuditLog.action == "forbidden", m.AuditLog.entity == "task").order_by(m.AuditLog.id.desc()).limit(1)).one()
    assert last.outcome == "denied"
    assert client.get("/assistant/query", headers=world["adam"], params={"category": "tasks", "location_id": "LOC-A"}).status_code == 200


def test_missing_or_unknown_arguments_are_refused_rather_than_guessed(client, world):
    assert client.get("/assistant/query", headers=world["vera"], params={"category": "tasks"}).status_code == 422
    assert look(client, world, med_id="MED-999").status_code == 422
    assert client.get("/assistant/query", params={"category": "tasks", "location_id": "LOC-A"}).status_code == 401


def test_a_typed_question_about_tasks_is_not_answered_with_task_content(client, world):
    ok(make(client, world, title="Secret wording", note="More wording"))
    for who in ("vera", "ana"):
        out = ok(client.post("/assistant/ask", headers=world[who], json={"question": "Which operational tasks are unresolved at LOC-A?"}))
        assert "wording" not in str(out) and not any("task" in str(t) for t in out.get("tool_calls", []))


def test_the_row_limit_cannot_turn_a_medication_with_tasks_into_zero(client, world, monkeypatch):
    from pharmacortex import insights
    ok(make(client, world, title="First", priority="urgent"))
    wanted = ok(make(client, world, title="Lower", med_id="MED-002"))
    monkeypatch.setattr(insights, "ROW_LIMIT", 1)
    out = ok(look(client, world, med_id="MED-002"))
    assert [r["id"] for r in out["tables"][0]["rows"]] == [wanted["id"]]
    assert out["summary"][0].startswith("MED-002 only: At least 1 unfinished tasks are recorded")      # as many as the limit were read, so there may be more


def test_tasks_that_were_not_read_are_refused_rather_than_counted_as_none(client, world):
    import pytest

    from pharmacortex import insights
    from pharmacortex.api import services
    ok(look(client, world))
    with pytest.raises(insights.QueryError):
        insights.query(services.STATE.snap, "tasks", location_id="LOC-A", tasks=None)
