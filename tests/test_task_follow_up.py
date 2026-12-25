"""One piece of evidence, one open follow-up: a second task for the same order or recommended item is refused and the first is named."""
import datetime as dt
import threading

import pytest
from sqlalchemy import select

import test_tasks
from test_tasks import act, make, ok

world = test_tasks.world


def a_po(location="LOC-A"):
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    with db.session() as s:
        return s.scalar(select(m.PurchaseOrder.po_id).where(m.PurchaseOrder.location_id == location).order_by(m.PurchaseOrder.po_id))


def two_recommendations(client, world):
    """Advice given twice for one item: different numbers, one situation."""
    from pharmacortex.api import db, repo
    from pharmacortex.api import models as m
    ok(client.get("/overview", headers=world["vera"]))
    with db.session() as s:
        rows = [m.Recommendation(as_of=repo.data_as_of(s) - dt.timedelta(days=days), location_id="LOC-A", med_id="MED-001", advised_qty=10, rationale={}) for days in (401, 400)]
        s.add_all(rows)
        s.commit()
        return rows[0].id, rows[1].id


def test_a_second_follow_up_for_the_same_order_names_the_first(client, world):
    po = a_po()
    first = ok(make(client, world, po_id=po))
    again = make(client, world, "otto", po_id=po, title="Chase the delivery")
    assert again.status_code == 409 and again.json()["error"]["message"]["task_id"] == first["id"]


def test_a_regenerated_recommendation_is_the_same_evidence(client, world):
    older, newer = two_recommendations(client, world)
    first = ok(make(client, world, recommendation_id=older))
    again = make(client, world, "otto", recommendation_id=newer)
    assert again.status_code == 409 and again.json()["error"]["message"]["task_id"] == first["id"]


@pytest.mark.parametrize("end", ["cancel", "complete"])
def test_a_finished_follow_up_allows_a_new_one_and_cannot_be_reopened_beside_it(client, world, end):
    po = a_po()
    first = ok(make(client, world, po_id=po))
    if end == "complete":
        first = ok(act(client, world, first, "claim"))
    first = ok(act(client, world, first, end, note="No longer needed"))
    second = ok(make(client, world, po_id=po))
    reopened = act(client, world, first, "reopen", note="Still needed")
    assert reopened.status_code == 409 and str(second["id"]) in reopened.text


def test_two_people_raising_the_same_follow_up_at_once_get_one_task(client, world):
    po = a_po()
    barrier, replies = threading.Barrier(4), []

    def run(who):
        barrier.wait()
        replies.append(make(client, world, who, po_id=po))

    threads = [threading.Thread(target=run, args=(who,)) for who in ("vera", "otto", "adam", "vera")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(r.status_code for r in replies) == [200, 409, 409, 409], [r.text for r in replies]


def test_tasks_without_a_linked_record_are_not_restricted_and_can_be_listed_by_medication(client, world):
    for _ in range(2):
        ok(make(client, world, med_id="MED-002"))
    ok(make(client, world, med_id="MED-003"))
    found = ok(client.get("/tasks", headers=world["vera"], params={"location": "LOC-A", "med": "MED-002"}))
    assert found["total"] == 2 and {t["med_id"] for t in found["items"]} == {"MED-002"}
    assert client.get("/tasks", headers=world["ana"], params={"location": "LOC-A", "med": "MED-002"}).status_code == 403


def test_one_submission_sent_twice_at_once_gets_its_own_task_back(client, world):
    po = a_po()
    barrier, replies = threading.Barrier(4), []

    def run():
        barrier.wait()
        replies.append(make(client, world, po_id=po, request_id="same-form-sent-4-times"))

    threads = [threading.Thread(target=run) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert [r.status_code for r in replies] == [200] * 4, [r.text for r in replies]
    assert len({r.json()["id"] for r in replies}) == 1
