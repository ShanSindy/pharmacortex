"""The read surfaces a team opens through the day must do the same number of database statements whatever the amount of recorded work: a statement per row
would hold a pool connection longer with every task, which is how simultaneous page loads exhaust the pool."""
import pytest
from sqlalchemy import event

import test_tasks
from test_tasks import act, make, ok

world = test_tasks.world


def statements(client, headers, path):
    from pharmacortex.api import db
    seen = []

    def record(*args):
        seen.append(1)

    event.listen(db.engine(), "before_cursor_execute", record)
    try:
        ok(client.get(path, headers=headers))
    finally:
        event.remove(db.engine(), "before_cursor_execute", record)
    return len(seen)


def add_work(client, world, n):
    """Tasks of several states, owners, kinds and medications, so that lookups done per row would show."""
    for i in range(n):
        task = ok(make(client, world, "vera", title=f"Synthetic work {i}", kind=("restock", "expiry_review", "inventory_discrepancy")[i // 3 % 3], med_id=f"MED-{i % 8 + 1:03d}"))      # the test data has eight
        if i % 3:
            task = ok(act(client, world, task, "claim", "vera" if i % 3 == 1 else "otto"))
        if i % 3 == 2:
            ok(act(client, world, task, "complete", "otto"))


@pytest.fixture()
def handed_over(client, world):
    add_work(client, world, 3)
    ok(client.post("/handoffs", headers=world["vera"], json={"request_id": "query-count-handoff", "location_id": "LOC-A"}))
    return world


@pytest.mark.parametrize("path", ["/tasks?state=all&page_size=100", "/handoffs?page_size=20", "/handoffs/since?location=LOC-A", "/tasks/access", "/tasks/summary", "/tasks/follow-ups"])
def test_statements_do_not_grow_with_recorded_work(client, handed_over, path):
    headers = handed_over["vera"]
    add_work(client, handed_over, 9)        # enough that every group of every answer has something in it: an empty group skips its name lookup
    before = statements(client, headers, path)
    add_work(client, handed_over, 24)
    assert statements(client, headers, path) == before


def test_a_long_history_costs_one_task_no_extra_statements(client, world):
    task = ok(make(client, world, "vera"))
    task = ok(act(client, world, task, "comment", "vera", note="First"))
    before = statements(client, world["vera"], f"/tasks/{task['id']}")
    for i in range(10):
        ok(act(client, world, task, "comment", "vera" if i % 2 else "otto", note=f"Note {i}"))
    assert statements(client, world["vera"], f"/tasks/{task['id']}") == before
