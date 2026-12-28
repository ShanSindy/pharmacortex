"""Team work summary and unowned work: counts per location, defined once, with nothing about individuals and nothing from a location the reader is not in."""
import pytest
from sqlalchemy import select, text

import test_tasks
from pharmacortex.api.tasks import today as tasks_today
from test_tasks import act, make, ok

world = test_tasks.world


@pytest.fixture(autouse=True)
def no_earlier_handoffs(world):
    from pharmacortex.api import db
    with db.session() as s:
        s.execute(text("delete from handoffs"))
        s.commit()


def summary(client, world, who="otto", **params):
    return client.get("/tasks/summary", headers=world[who], params=params)


def done(client, world, task):
    return ok(act(client, world, ok(act(client, world, task, "claim")), "complete"))


def raised_days_ago(task, days):
    from pharmacortex.api import db
    with db.session() as s:
        s.execute(text("update tasks set created_at = created_at - make_interval(days => :d) where id = :i"), {"d": days, "i": task["id"]})
        s.commit()


def test_nothing_recorded_is_zero_counts_and_an_unknown_duration(client, world):
    out = ok(summary(client, world))
    assert out["days"] == 30 and out["locations"] == ["LOC-A"]
    row, = out["items"]
    assert row["location_id"] == "LOC-A" and set(row["now"].values()) == {0}
    assert row["period"]["median_days_to_complete"] is None and row["period"]["completed"] == 0 and row["period"]["handoffs_written"] == 0


def test_counts_what_is_open_now_and_what_happened_in_the_period(client, world):
    ok(make(client, world, title="Late and unowned", due_date="2000-01-01", kind="inventory_discrepancy"))
    ok(act(client, world, ok(make(client, world, title="Owned")), "claim"))
    ok(act(client, world, ok(make(client, world, title="Escalated")), "escalate", note="look please"))
    quick, slow = ok(make(client, world, title="Quick")), ok(make(client, world, title="Slow"))
    raised_days_ago(quick, 2)
    raised_days_ago(slow, 6)
    done(client, world, quick)
    ok(act(client, world, done(client, world, slow), "reopen", note="not done"))
    ok(act(client, world, ok(make(client, world, title="Dropped")), "cancel", note="not needed"))
    ok(client.post("/handoffs", headers=world["vera"], json={"request_id": "summary-handoff-1", "location_id": "LOC-A"}))
    ok(make(client, world, who="ana", location_id="LOC-B", title="Elsewhere"))
    row, = ok(summary(client, world))["items"]
    assert row["now"] == {"unfinished": 4, "unowned": 3, "overdue": 1, "escalations_waiting": 1, "discrepancies_unfinished": 1}
    period = row["period"]
    assert (period["raised"], period["completed"], period["reopened"], period["cancelled"]) == (6, 2, 1, 1)
    assert period["median_days_to_complete"] == pytest.approx(2.0, abs=0.1)          # only tasks that are still complete: the reopened one does not count
    assert (period["handoffs_written"], period["handoffs_unacknowledged"]) == (1, 1)
    assert not any(name in str(row) for name in ("vera", "otto"))


def test_the_period_is_bounded_and_older_events_are_outside_it(client, world):
    old = ok(make(client, world, title="Raised long ago"))
    raised_days_ago(old, 45)
    row, = ok(summary(client, world, days=30))["items"]
    assert row["period"]["raised"] == 0 and row["now"]["unfinished"] == 1
    assert ok(summary(client, world, days=60))["items"][0]["period"]["raised"] == 1
    assert summary(client, world, days=0).status_code == 422 and summary(client, world, days=91).status_code == 422


def test_only_the_readers_own_locations_are_summarised(client, world):
    ok(make(client, world, who="ana", location_id="LOC-B", title="Elsewhere"))
    assert [r["location_id"] for r in ok(summary(client, world))["items"]] == ["LOC-A"]
    assert [r["location_id"] for r in ok(summary(client, world, who="adam"))["items"]] == ["LOC-A", "LOC-B", "LOC-C"]
    assert summary(client, world, location="LOC-B").status_code == 403
    assert summary(client, world, location="LOC-Z").status_code == 404
    assert client.get("/tasks/summary").status_code == 401


def test_work_with_no_owner_can_be_listed(client, world):
    ok(make(client, world, title="Nobody has it"))
    ok(act(client, world, ok(make(client, world, title="Taken")), "claim"))
    done(client, world, ok(make(client, world, title="Finished")))
    out = ok(client.get("/tasks", headers=world["otto"], params={"unowned": "true"}))
    assert [t["title"] for t in out["items"]] == ["Nobody has it"] and out["total"] == 1


def test_another_locations_work_is_in_no_figure_and_no_list(client, world):
    ok(make(client, world, title="Here, unowned"))
    elsewhere = ok(make(client, world, who="ana", location_id="LOC-B", title="There, unowned"))
    finished = ok(make(client, world, who="ana", location_id="LOC-B", title="There, finished"))
    ok(act(client, world, ok(act(client, world, finished, "claim", "ana")), "complete", "ana"))
    listed = ok(client.get("/tasks", headers=world["otto"], params={"unowned": "true"}))
    assert [t["title"] for t in listed["items"]] == ["Here, unowned"] and listed["total"] == 1
    assert client.get("/tasks", headers=world["otto"], params={"unowned": "true", "location": elsewhere["location_id"]}).status_code == 403
    by_place = {r["location_id"]: r for r in ok(summary(client, world, who="adam"))["items"]}
    assert (by_place["LOC-A"]["now"]["unowned"], by_place["LOC-A"]["period"]["completed"], by_place["LOC-A"]["period"]["median_days_to_complete"]) == (1, 0, None)
    assert (by_place["LOC-B"]["now"]["unowned"], by_place["LOC-B"]["period"]["completed"]) == (1, 1)


def test_a_withdrawn_member_gets_no_counts_on_the_next_read(client, world):
    from pharmacortex.api import db
    ok(make(client, world, title="Before withdrawal"))
    assert ok(summary(client, world))["items"][0]["now"]["unfinished"] == 1
    with db.session() as s:
        s.execute(text("delete from task_grants where user_id = (select id from users where username = 'otto')"))
        s.commit()
    assert ok(summary(client, world)) == {"days": 30, "today": str(tasks_today()), "locations": [], "items": []}
    assert summary(client, world, location="LOC-A").status_code == 403


def test_the_counts_are_read_from_one_snapshot(client, world):
    from pharmacortex.api import db, work_summary
    from pharmacortex.api import models as m
    with db.session() as s:
        work_summary.summary(s, s.scalar(select(m.User).where(m.User.username == "otto")), None, 30)
        assert s.scalar(text("show transaction_isolation")) == "repeatable read"


def test_the_outstanding_figures_match_what_the_risk_rows_show(client, world):
    """One definition of outstanding, read two ways: the summary counts tasks, the rows name one and count the rest."""
    from test_resolutions import investigated, resolve
    from test_tasks import supervise
    supervise("otto")
    investigated(client, world)
    ok(resolve(client, world, investigated(client, world), outcome="record_error_found"))
    ok(resolve(client, world, investigated(client, world), outcome="no_discrepancy"))
    counted = next(i for i in ok(summary(client, world))["items"] if i["location_id"] == "LOC-A")["discrepancy"]
    [row] = [r for r in ok(client.get("/tasks/follow-ups", headers=world["otto"]))["items"] if r["kind"] == "inventory_discrepancy"]
    assert (counted["awaiting_resolution"], counted["record_wrong_not_checked"]) == (1, 1)
    assert row["more_outstanding"] + 1 == counted["awaiting_resolution"] + counted["record_wrong_not_checked"]
