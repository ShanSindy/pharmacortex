"""The read surfaces a team opens through the day must do the same number of database statements whatever the amount of recorded work: a statement per row
would hold a pool connection longer with every task, which is how simultaneous page loads exhaust the pool.

Each surface is read at a small and at a larger size, with every part of its answer holding something both times: an empty part skips its lookups, and a part
that does not grow cannot show a statement per row."""
import pytest
from sqlalchemy import event, select, text

import test_tasks
from test_resolutions import resolve
from test_tasks import act, make, ok, supervise

world = test_tasks.world
MEDS = 8        # the test data has eight


@pytest.fixture(autouse=True)
def no_earlier_handoffs(world):
    from pharmacortex.api import db
    with db.session() as s:
        s.execute(text("delete from handoffs"))
        s.commit()


def statements(client, headers, path):
    from pharmacortex.api import db
    seen = []

    def record(*args):
        seen.append(1)

    event.listen(db.engine(), "before_cursor_execute", record)
    try:
        answer = ok(client.get(path, headers=headers))
    finally:
        event.remove(db.engine(), "before_cursor_execute", record)
    return len(seen), answer


def task(client, world, **over):
    return ok(make(client, world, "vera", **over))


def step(client, world, t, action, who="vera", **over):
    return ok(act(client, world, t, action, who, **over))


def done(client, world, t, who="vera"):
    return step(client, world, step(client, world, t, "claim", who), "complete", who)


def grow(client, world, round_, size):
    """One shift: work, a handoff acknowledged by a colleague, then changes of every kind the pages report."""
    open_ = [task(client, world, title=f"Waiting {round_}-{i}", med_id=f"MED-{i % MEDS + 1:03d}") for i in range(2 * size)]
    # a colleague owns some of everything: the reader's own name is already loaded, so only someone else's shows a lookup per row
    claimed = [step(client, world, task(client, world, title=f"Held {round_}-{i}"), "claim", "otto") for i in range(2 * size)]
    finished = [done(client, world, task(client, world, title=f"Closed {round_}-{i}"), "otto") for i in range(2 * size)]
    for t in open_[:size]:
        step(client, world, t, "escalate", note="Needs a second look")
    for i in range(size):
        found = done(client, world, task(client, world, kind="inventory_discrepancy", title=f"Count {round_}-{i}", med_id=f"MED-{(round_ + i) % MEDS + 1:03d}"))
        ok(resolve(client, world, found, outcome="inconclusive"))
        done(client, world, task(client, world, kind="expiry_review", title=f"Shelf {round_}-{i}", med_id=f"MED-{(round_ + i) % MEDS + 1:03d}"), "otto")
    for i in range(size):
        handoff = ok(client.post("/handoffs", headers=world["vera"], json={"request_id": f"query-count-{round_}-{i}", "location_id": "LOC-A"}))
        ok(client.post(f"/handoffs/{handoff['id']}/acknowledge", headers=world["otto"]))
    for t in claimed[:size]:
        step(client, world, t, "release", "otto")                       # carried over and changed; the rest stay his
    for i in range(size):
        done(client, world, task(client, world, title=f"New and closed {round_}-{i}"), "otto")
        step(client, world, task(client, world, title=f"New {round_}-{i}"), "claim", "otto")
        step(client, world, finished[i], "reopen", "otto", note="Count differs again")      # neither listed nor new


def also_member_of(who, *locations):
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    with db.session() as s:
        user = s.scalar(select(m.User.id).where(m.User.username == who))
        s.add_all(m.TaskGrant(user_id=user, location_id=location) for location in locations)
        s.commit()


def sizes(answer):
    """The length of every list in an answer, so a surface that did not grow is not mistaken for one that passed."""
    if isinstance(answer, list):
        return len(answer)
    return sum(len(v) if isinstance(v, list) else sizes(v) for v in answer.values() if isinstance(v, (list, dict)))


PATHS = ["/tasks?state=all&page_size=100", "/handoffs?page_size=50", "/handoffs/since?location=LOC-A", "/tasks/follow-ups"]


@pytest.mark.parametrize("path", PATHS)
def test_statements_do_not_grow_with_recorded_work(client, world, path):
    supervise("otto")
    grow(client, world, 0, 1)
    before, small = statements(client, world["vera"], path)
    grow(client, world, 1, 4)
    after, large = statements(client, world["vera"], path)
    assert sizes(large) > sizes(small)
    if path != "/handoffs?page_size=50":
        assert "otto" in str(small) and str(large).count("otto") > str(small).count("otto")
    assert after == before


def test_every_group_of_changes_since_a_handoff_grows(client, world):
    """What the test above relies on for the handoff page."""
    supervise("otto")
    path = "/handoffs/since?location=LOC-A"
    grow(client, world, 0, 1)
    small = statements(client, world["vera"], path)[1]
    grow(client, world, 1, 4)
    large = statements(client, world["vera"], path)[1]
    for group in ("finished", "added", "carried", "unlisted"):
        assert 0 < small[group]["total"] < large[group]["total"], group
    for group in ("finished", "carried"):
        assert any(t["owner"] == "otto" for t in small[group]["items"]), group


@pytest.mark.parametrize("path", ["/tasks/access", "/tasks/summary", "/tasks/follow-ups"])
def test_statements_do_not_grow_with_the_readers_locations(client, world, path):
    supervise("otto")
    grow(client, world, 0, 1)
    before = statements(client, world["vera"], path)[0]
    also_member_of("vera", "LOC-B", "LOC-C")
    assert statements(client, world["vera"], path)[0] == before


def test_the_summary_does_not_grow_with_recorded_work(client, world):
    supervise("otto")
    grow(client, world, 0, 1)
    before = statements(client, world["vera"], "/tasks/summary")[0]
    grow(client, world, 1, 4)
    assert statements(client, world["vera"], "/tasks/summary")[0] == before


def test_a_long_history_costs_one_task_no_extra_statements(client, world):
    one = task(client, world)
    one = step(client, world, one, "comment", note="First")
    before = statements(client, world["vera"], f"/tasks/{one['id']}")[0]
    for i in range(10):
        step(client, world, one, "comment", "vera" if i % 2 else "otto", note=f"Note {i}")
    assert statements(client, world["vera"], f"/tasks/{one['id']}")[0] == before
