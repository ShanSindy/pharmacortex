"""Boundaries of the workflow that reviews noted as untested: replays after leaving a team, concurrent submissions, reseed ordering, revocation between lookups."""
import threading
import time

import pytest
from sqlalchemy import func, select, text

import test_tasks
from test_tasks import make, ok

world = test_tasks.world


@pytest.fixture(autouse=True)
def no_earlier_handoffs(world):
    from pharmacortex.api import db
    with db.session() as s:
        s.execute(text("delete from handoffs"))
        s.commit()


def hand(client, world, request_id, who="vera", **over):
    return client.post("/handoffs", headers=world[who], json={"request_id": request_id, "location_id": "LOC-A"} | over)


def leave(username, location="LOC-A"):
    from pharmacortex.api import db
    with db.session() as s:
        s.execute(text("delete from task_grants where location_id = :l and user_id = (select id from users where username = :u)"), {"u": username, "l": location})
        s.commit()


@pytest.mark.parametrize("send", [
    lambda client, world, **over: make(client, world, request_id="boundary-replay-task", **{"title": "Private wording", **over}),
    lambda client, world, **over: hand(client, world, "boundary-replay-handoff", **{"note": "Private wording", **over}),
], ids=["task", "handoff"])
def test_a_form_reused_elsewhere_after_leaving_reveals_nothing_about_the_first_record(client, world, send):
    """The same request id, sent for a location the caller still belongs to: the earlier record is at one they have left."""
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    with db.session() as s:
        s.add(m.TaskGrant(user_id=s.scalar(select(m.User.id).where(m.User.username == "vera")), location_id="LOC-B"))
        s.commit()
    ok(send(client, world))
    leave("vera")
    again = send(client, world, location_id="LOC-B")
    assert again.status_code == 409, again.text
    assert again.json()["error"]["message"] == "this form was already used; reload and try again"


def lock_waiters():
    """Sessions waiting for a lock on the handoffs table."""
    from pharmacortex.api import db
    with db.session() as s:
        return s.scalar(text("select count(*) from pg_locks where not granted and relation = 'handoffs'::regclass and database = (select oid from pg_database where datname = current_database())"))


def wait_for_lock_waiters(n):
    deadline = time.monotonic() + 10      # below the database's statement timeout of 15 s
    while lock_waiters() < n:
        assert time.monotonic() < deadline, f"{lock_waiters()} of {n} requests reached the lock"
        time.sleep(0.05)


def test_the_same_handoff_submitted_at_once_is_recorded_once(client, world):
    """All four are held at the write lock after each has seen that nothing is recorded yet, so three of them meet the unique constraint."""
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    replies = []
    threads = [threading.Thread(target=lambda: replies.append(hand(client, world, "boundary-same-handoff"))) for _ in range(4)]
    with db.session() as blocker:
        blocker.execute(text("lock table handoffs in exclusive mode"))      # reads are not blocked, writes are
        for t in threads:
            t.start()
        wait_for_lock_waiters(4)
        blocker.rollback()
    for t in threads:
        t.join(timeout=30)
    assert [r.status_code for r in replies] == [200] * 4, [r.text for r in replies]
    assert len({r.json()["id"] for r in replies}) == 1 and sorted(r.json()["duplicate"] for r in replies) == [False, True, True, True]
    with db.session() as s:
        assert s.scalar(select(func.count()).select_from(m.Handoff)) == 1


def while_reseeding(send, change, waiting_on):
    """Start `send` while another transaction holds the reseed's lock, apply `change` there, commit, and return the reply."""
    from pharmacortex.api import db
    replies = []
    worker = threading.Thread(target=lambda: replies.append(send()))
    with db.session() as reseed:
        reseed.execute(text("lock table tasks, handoffs in exclusive mode"))      # the lock the reseed takes
        worker.start()
        deadline = time.monotonic() + 10
        while not reseed.scalar(text("select count(*) from pg_locks where not granted and relation = cast(:t as regclass)"), {"t": waiting_on}):
            assert time.monotonic() < deadline and not replies, "the submission did not wait for the reseed"
            time.sleep(0.05)
        change(reseed)
        reseed.commit()
    worker.join(timeout=30)
    assert replies
    return replies[0]


def test_a_handoff_written_during_a_reseed_copies_what_exists_afterwards(client, world):
    ok(make(client, world, title="Removed by the reseed"))
    reply = while_reseeding(lambda: hand(client, world, "boundary-reseed-handoff"), lambda s: s.execute(text("delete from tasks")), "handoffs")
    assert ok(reply)["items"] == []


def test_a_task_linked_to_an_order_during_a_reseed_is_checked_afterwards(client, world):
    from pharmacortex.api import db
    with db.session() as s:
        order = dict(s.execute(text("select * from purchase_orders where location_id = 'LOC-A' order by po_id limit 1")).mappings().one())
    try:
        reply = while_reseeding(lambda: make(client, world, po_id=order["po_id"], med_id=order["med_id"]),
                                lambda s: s.execute(text("delete from purchase_orders where po_id = :p"), {"p": order["po_id"]}), "tasks")
        assert reply.status_code == 422 and "linked record" in reply.text, reply.text
    finally:
        with db.session() as s:
            if s.execute(text("select 1 from purchase_orders where po_id = :p"), {"p": order["po_id"]}).first() is None:
                s.execute(text(f"insert into purchase_orders ({', '.join(order)}) values ({', '.join(':' + k for k in order)})"), order)
                s.commit()


def test_a_lookup_after_leaving_the_team_is_refused(client, world):
    ok(make(client, world))
    query = {"category": "tasks", "location_id": "LOC-A"}
    assert client.get("/assistant/query", headers=world["vera"], params=query).status_code == 200
    leave("vera")
    assert client.get("/assistant/query", headers=world["vera"], params=query).status_code == 403
