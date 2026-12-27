"""The follow-up already recorded beside a risk row: read only, for the caller's own locations, and never a claim that the risk or discrepancy is resolved."""
import datetime as dt
import os

from sqlalchemy import create_engine, event, text

import test_tasks
from test_resolutions import investigated, resolve
from test_tasks import act, make, ok, supervise

world = test_tasks.world


def rows(client, world, who="vera"):
    return ok(client.get("/tasks/follow-ups", headers=world[who]))["items"]


def raise_task(client, world, kind="restock", med="MED-001", **over):
    return ok(make(client, world, "vera", kind=kind, med_id=med, title="Check the shelf", **over))


def test_an_item_with_no_task_has_no_follow_up(client, world):
    assert rows(client, world) == []


def test_the_state_of_each_follow_up_is_the_tasks_own(client, world):
    task = raise_task(client, world)
    assert [(r["location_id"], r["med_id"], r["kind"], r["task_id"], r["state"], r["owner"], r["resolution"]) for r in rows(client, world)] == [
        ("LOC-A", "MED-001", "restock", task["id"], "open", None, None)]
    task = ok(act(client, world, task, "claim", "vera"))
    assert (rows(client, world)[0]["state"], rows(client, world)[0]["owner"]) == ("in_progress", "vera")
    ok(act(client, world, task, "complete", "vera"))
    assert rows(client, world)[0]["state"] == "done"


def test_unfinished_work_is_shown_in_preference_to_a_newer_finished_task_and_others_are_counted(client, world):
    first = raise_task(client, world)
    raise_task(client, world)
    finished = raise_task(client, world)
    ok(act(client, world, finished, "cancel", "vera", note="Raised twice"))
    [row] = rows(client, world)
    assert row["task_id"] != finished["id"] and row["state"] == "open" and row["more_unfinished"] == 1
    assert first["id"] < finished["id"]


def test_a_completed_investigation_is_not_a_resolution_until_one_is_recorded(client, world):
    supervise("otto")
    task = investigated(client, world)
    assert (rows(client, world)[0]["state"], rows(client, world)[0]["resolution"]) == ("done", None)
    ok(resolve(client, world, task, outcome="inconclusive"))
    assert rows(client, world)[0]["resolution"] == "inconclusive"


def test_old_finished_work_drops_off_but_an_unresolved_investigation_stays(client, world):
    from pharmacortex.api import db
    old = raise_task(client, world)
    ok(act(client, world, old, "cancel", "vera", note="Not needed"))
    stale = investigated(client, world)
    with db.session() as s:
        s.execute(text("update tasks set updated_at = :then"), {"then": dt.datetime.now(dt.UTC) - dt.timedelta(days=60)})
        s.commit()
    assert [r["task_id"] for r in rows(client, world)] == [stale["id"]]


def test_an_old_task_resolved_today_is_shown_as_resolved(client, world):
    from pharmacortex.api import db
    supervise("otto")
    task = investigated(client, world)
    with db.session() as s:
        s.execute(text("update tasks set updated_at = :then"), {"then": dt.datetime.now(dt.UTC) - dt.timedelta(days=60)})
        s.commit()
    ok(resolve(client, world, task))
    assert [(r["task_id"], r["resolution"]) for r in rows(client, world)] == [(task["id"], "no_discrepancy")]


def test_work_in_progress_is_shown_before_a_newer_unclaimed_task(client, world):
    claimed = ok(act(client, world, raise_task(client, world), "claim", "vera"))
    raise_task(client, world)
    [row] = rows(client, world)
    assert (row["task_id"], row["state"], row["more_unfinished"]) == (claimed["id"], "in_progress", 1)


def test_it_says_when_the_data_has_moved_on_since_the_task_was_raised(client, world):
    from pharmacortex.api import db
    raise_task(client, world)
    assert rows(client, world)[0]["data_moved_on"] is False
    with db.session() as s:
        s.execute(text("update tasks set source_data_date = source_data_date - 7"))
        s.commit()
    assert rows(client, world)[0]["data_moved_on"] is True


def test_only_the_callers_locations_are_returned_and_a_revocation_removes_them(client, world):
    from pharmacortex.api import db
    raise_task(client, world)
    assert rows(client, world, "ana") == []          # a member of LOC-B only
    assert len(rows(client, world, "adam")) == 1
    with db.session() as s:
        s.execute(text("delete from task_grants where user_id = (select id from users where username = 'vera')"))
        s.commit()
    assert rows(client, world) == []


def test_the_number_of_queries_does_not_grow_with_the_number_of_rows(client, world):
    from pharmacortex.api import db
    supervise("otto")

    def count():
        seen = []
        record = lambda *a: seen.append(1)      # noqa: E731
        event.listen(db.engine(), "before_cursor_execute", record)
        try:
            rows(client, world)
        finally:
            event.remove(db.engine(), "before_cursor_execute", record)
        return len(seen)

    investigated(client, world)
    one = count()
    for med in ("MED-002", "MED-003", "MED-004"):
        raise_task(client, world, med=med)
        task = raise_task(client, world, kind="inventory_discrepancy", med=med)
        ok(act(client, world, ok(act(client, world, task, "claim", "vera")), "complete", "vera"))
    assert len(rows(client, world)) == 7 and count() == one


def aged(days=60):
    from pharmacortex.api import db
    with db.session() as s:
        s.execute(text("update tasks set updated_at = :then"), {"then": dt.datetime.now(dt.UTC) - dt.timedelta(days=days)})
        s.commit()


def test_a_record_found_wrong_stays_beside_the_row_until_something_else_is_recorded(client, world):
    """The team summary counts it at any age, so the row must not drop it."""
    supervise("otto")
    task = investigated(client, world)
    ok(resolve(client, world, task, outcome="record_error_found"))
    aged()
    owner = create_engine(os.environ["PHARMACORTEX_MIGRATION_DATABASE_URL"].replace("postgresql://", "postgresql+psycopg://"))
    with owner.begin() as c:
        c.execute(text("update discrepancy_resolutions set recorded_at = recorded_at - interval '60 days'"))
    owner.dispose()
    assert [(r["task_id"], r["resolution"]) for r in rows(client, world)] == [(task["id"], "record_error_found")]


def test_newer_work_does_not_hide_a_finding_that_is_still_outstanding(client, world):
    supervise("otto")
    waiting = investigated(client, world)
    wrong = investigated(client, world)
    ok(resolve(client, world, wrong, outcome="record_error_found"))
    newer = raise_task(client, world, kind="inventory_discrepancy")
    [row] = rows(client, world)
    assert (row["task_id"], row["more_unfinished"], row["more_outstanding"]) == (newer["id"], 0, 2)
    assert waiting["id"] != newer["id"]


def test_a_single_outstanding_finding_is_not_counted_twice(client, world):
    investigated(client, world)
    assert rows(client, world)[0]["more_outstanding"] == 0


def test_a_reopened_task_is_said_to_be_reopened(client, world):
    task = raise_task(client, world)
    assert rows(client, world)[0]["reopened"] is False
    task = ok(act(client, world, task, "cancel", "vera", note="Not needed"))
    ok(act(client, world, task, "reopen", "vera", note="Needed after all"))
    assert (rows(client, world)[0]["state"], rows(client, world)[0]["reopened"]) == ("open", True)


def test_a_task_cancelled_later_does_not_hide_a_completed_one_and_its_resolution(client, world):
    supervise("otto")
    task = investigated(client, world)
    duplicate = raise_task(client, world, kind="inventory_discrepancy")
    ok(act(client, world, duplicate, "cancel", "vera", note="Raised twice"))
    ok(resolve(client, world, task))
    assert [(r["task_id"], r["resolution"]) for r in rows(client, world)] == [(task["id"], "no_discrepancy")]
