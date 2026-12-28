"""Shift handoffs: an unchanging snapshot of a location's unfinished tasks, acknowledged by a different person."""
import threading

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

import test_tasks
from test_tasks import act, make, ok

world = test_tasks.world      # the same users, grants and empty task list

_n = iter(range(1, 10_000))


@pytest.fixture(autouse=True)
def no_earlier_handoffs(world):
    from pharmacortex.api import db
    with db.session() as s:
        s.execute(text("delete from handoffs"))
        s.commit()


def hand(client, world, who="vera", **over):
    body = {"request_id": f"handoff-request-{next(_n)}", "location_id": "LOC-A"} | over
    return client.post("/handoffs", headers=world[who], json=body)


def ack(client, world, handoff, who="otto"):
    return client.post(f"/handoffs/{handoff['id']}/acknowledge", headers=world[who])


def test_snapshot_lists_only_unfinished_tasks_of_the_location_and_never_changes(client, world):
    urgent = ok(make(client, world, title="Urgent one", priority="urgent"))
    normal = ok(make(client, world, title="Normal one"))
    done = ok(make(client, world, title="Finished one"))
    ok(act(client, world, ok(act(client, world, done, "claim")), "complete"))
    ok(make(client, world, who="ana", location_id="LOC-B", title="Elsewhere"))
    h = ok(hand(client, world, note="Fridge check still open"))
    assert [i["title"] for i in h["items"]] == ["Urgent one", "Normal one"] and h["omitted"] == 0
    assert h["created_by"] == "vera" and h["acknowledged_by"] is None and h["note"] == "Fridge check still open"
    ok(act(client, world, urgent, "cancel", note="not needed"))
    again = ok(client.get(f"/handoffs/{h['id']}", headers=world["otto"]))
    assert again["items"] == h["items"] and again["items"][0]["state"] == "open"
    assert normal["id"] in [i["task_id"] for i in again["items"]]


def test_empty_location_can_be_handed_over(client, world):
    h = ok(hand(client, world))
    assert h["items"] == [] and h["note"] is None


def test_reading_and_writing_need_membership_of_the_location(client, world):
    assert hand(client, world, who="ana").status_code == 403
    assert hand(client, world, location_id="LOC-Z").status_code == 422
    ok(make(client, world, title="Private to LOC-A"))
    h = ok(hand(client, world, note="LOC-A note"))
    assert client.get("/handoffs").status_code == 401
    hidden = client.get(f"/handoffs/{h['id']}", headers=world["ana"])
    missing = client.get("/handoffs/999999", headers=world["ana"])
    assert hidden.status_code == missing.status_code == 404 and hidden.json() == missing.json()
    r = ack(client, world, h, who="ana")
    assert r.status_code == 404 and "LOC-A" not in r.text
    listed = ok(client.get("/handoffs", headers=world["ana"]))
    assert (listed["items"], listed["total"], listed["locations"]) == ([], 0, ["LOC-B"])
    for query in ("?location=LOC-A", "?location=LOC-A&pending=true"):
        r = client.get(f"/handoffs{query}", headers=world["ana"])
        assert r.status_code == 403 and "LOC-A note" not in r.text
    assert ok(client.get(f"/handoffs/{h['id']}", headers=world["adam"]))["note"] == "LOC-A note"


def test_reading_stops_with_the_membership_and_refusals_are_audited(client, world):
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    h = ok(hand(client, world, request_id="kept-request-id"))
    with db.session() as s:
        s.execute(text("delete from task_grants where user_id = (select id from users where username = 'vera')"))
        s.commit()
    assert client.get(f"/handoffs/{h['id']}", headers=world["vera"]).status_code == 404
    assert ok(client.get("/handoffs", headers=world["vera"]))["total"] == 0
    with db.session() as s:
        last = s.scalars(select(m.AuditLog).where(m.AuditLog.username == "vera", m.AuditLog.entity == "handoff", m.AuditLog.action == "forbidden").order_by(m.AuditLog.id.desc()).limit(1)).one()
    assert last.entity_id == str(h["id"])


def test_acknowledgement_is_by_someone_else_and_only_once(client, world):
    h = ok(hand(client, world))
    assert ack(client, world, h, who="vera").status_code == 409
    done = ok(ack(client, world, h))
    assert done["acknowledged_by"] == "otto" and done["acknowledged_at"]
    assert ack(client, world, h, who="adam").status_code == 409
    assert client.post("/handoffs/999999/acknowledge", headers=world["otto"]).status_code == 404


def test_repeated_submission_records_one_handoff_and_refuses_different_details(client, world):
    first = ok(hand(client, world, request_id="same-request-id", note="one"*2))
    second = ok(hand(client, world, request_id="same-request-id", note="one"*2))
    assert second["id"] == first["id"] and second["duplicate"] and not first["duplicate"]
    assert hand(client, world, request_id="same-request-id", note="something else").status_code == 409


@pytest.mark.parametrize("bad", ["x\u200by z", "ab\u0000cd", "n" * 501])
def test_notes_reject_invisible_characters_and_excess_length(client, world, bad):
    assert hand(client, world, note=bad).status_code == 422


def test_listing_filters_pages_and_validates(client, world):
    a = ok(hand(client, world))
    b = ok(hand(client, world))
    ok(hand(client, world, who="ana", location_id="LOC-B"))
    ok(ack(client, world, a))
    get = lambda q: ok(client.get(f"/handoffs{q}", headers=world["vera"]))
    assert [h["id"] for h in get("")["items"]] == [b["id"], a["id"]]                  # LOC-B's is not counted
    assert [h["id"] for h in get("?location=LOC-A")["items"]] == [b["id"], a["id"]]
    assert [h["id"] for h in get("?location=LOC-A&pending=true")["items"]] == [b["id"]]
    page = get("?location=LOC-A&page=2&page_size=1")
    assert page["total"] == 2 and [h["id"] for h in page["items"]] == [a["id"]]
    assert client.get("/handoffs?location=LOC-Z", headers=world["vera"]).status_code == 404
    assert client.get("/handoffs/0", headers=world["vera"]).status_code == 404


def test_concurrent_acknowledgements_let_exactly_one_through(client, world):
    h = ok(hand(client, world))
    codes = []
    threads = [threading.Thread(target=lambda w=w: codes.append(ack(client, world, h, who=w).status_code)) for w in ("otto", "adam")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(codes) == [200, 409]


def test_audit_records_the_action_without_the_note(client, world):
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    h = ok(hand(client, world, note="private wording here"))
    ok(ack(client, world, h))
    with db.session() as s:
        rows = list(s.scalars(select(m.AuditLog).where(m.AuditLog.entity == "handoff", m.AuditLog.entity_id == str(h["id"]))))
    assert sorted(r.action for r in rows) == ["handoff.acknowledge", "handoff.create"]
    assert all("private wording" not in str(r.detail) for r in rows)


def test_the_application_cannot_rewrite_a_handoff(client, world):
    from pharmacortex.api import db
    h = ok(hand(client, world, note="as written"))
    for statement in ("update handoffs set note = 'changed'", "update handoffs set items = '[]'", "update handoffs set created_by = created_by"):
        with db.session() as s, pytest.raises(DBAPIError, match="permission denied"):
            s.execute(text(statement))
    assert ok(client.get(f"/handoffs/{h['id']}", headers=world["vera"]))["note"] == "as written"


def test_reseed_removes_handoffs(client, world):
    from pharmacortex.api import db, repo
    from pharmacortex.api import models as m
    ok(hand(client, world))
    with db.session() as s:
        repo.clear_data(s)
        assert s.scalar(select(func.count()).select_from(m.Handoff)) == 0
        s.rollback()
