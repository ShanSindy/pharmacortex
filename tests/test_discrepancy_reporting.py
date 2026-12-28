"""Counts for the resolution workflow in the team summary. A completed investigation and a recorded resolution are counted separately."""
import datetime as dt
import os

import pytest
from sqlalchemy import create_engine, text

import test_tasks
from test_resolutions import investigated, resolve
from test_tasks import act, make, ok, supervise

world = test_tasks.world
NOTHING = {"open": 0, "in_progress": 0, "awaiting_resolution": 0, "record_wrong_not_checked": 0, "investigations_completed": 0, "resolutions_recorded": 0,
           "resolutions_inconclusive": 0, "reopenings": 0, "median_days_to_resolution": None}


def found(client, world, who="vera", location="LOC-A"):
    items = ok(client.get("/tasks/summary", headers=world[who]))["items"]
    return next(r["discrepancy"] for r in items if r["location_id"] == location)


@pytest.fixture()
def team(client, world):
    supervise("otto")
    return world


def test_nothing_recorded_is_zero_and_an_unknown_duration(client, team):
    assert found(client, team) == NOTHING


def test_open_in_progress_completed_and_resolved_are_counted_apart(client, team):
    ok(make(client, team, kind="inventory_discrepancy", title="Not started"))
    ok(act(client, team, ok(make(client, team, kind="inventory_discrepancy", title="Being counted")), "claim"))
    investigated(client, team)                                                    # completed, nothing recorded
    ok(resolve(client, team, investigated(client, team), outcome="record_error_found"))
    ok(resolve(client, team, investigated(client, team), outcome="inconclusive"))
    ok(make(client, team, title="Another kind of work"))
    assert found(client, team) == {**NOTHING, "open": 2, "in_progress": 1, "awaiting_resolution": 1, "record_wrong_not_checked": 1, "investigations_completed": 3,
                                   "resolutions_recorded": 2, "resolutions_inconclusive": 1, "median_days_to_resolution": 0.0}


def test_a_replaced_resolution_counts_once_and_a_reopened_one_no_longer(client, team):
    task = investigated(client, team)
    first = ok(resolve(client, team, task, outcome="inconclusive"))
    second = ok(resolve(client, team, {**task, "version": first["version"]}, outcome="no_discrepancy", supersedes=first["resolutions"][0]["id"]))
    now = found(client, team)
    assert (now["resolutions_recorded"], now["resolutions_inconclusive"]) == (1, 0)
    ok(act(client, team, second, "reopen", "otto", note="Count again"))
    now = found(client, team)
    assert (now["resolutions_recorded"], now["awaiting_resolution"], now["open"], now["reopenings"]) == (0, 0, 1, 1)


def test_the_duration_runs_from_raising_to_the_standing_resolution(client, team):
    from pharmacortex.api import db
    task = investigated(client, team)
    with db.session() as s:
        s.execute(text("update tasks set created_at = :then where id = :id"), {"then": dt.datetime.now(dt.UTC) - dt.timedelta(days=3), "id": task["id"]})
        s.commit()
    ok(resolve(client, team, task))
    assert found(client, team)["median_days_to_resolution"] == pytest.approx(3.0, abs=0.1)


def test_another_locations_discrepancies_are_not_counted(client, team):
    ok(make(client, team, who="ana", location_id="LOC-B", kind="inventory_discrepancy", title="Elsewhere"))
    assert found(client, team) == NOTHING
    assert found(client, team, "adam", "LOC-B")["open"] == 1


def test_current_figures_keep_old_work_that_the_period_figures_leave_out(client, team):
    from pharmacortex.api import db
    investigated(client, team)                                                    # completed, never resolved
    ok(resolve(client, team, investigated(client, team), outcome="record_error_found"))
    then = {"then": dt.datetime.now(dt.UTC) - dt.timedelta(days=60)}
    with db.session() as s:      # the runtime role may not rewrite history, so only the tasks and their events are aged here
        s.execute(text("update tasks set created_at = :then"), then)
        s.commit()
    migration = create_engine(os.environ["PHARMACORTEX_MIGRATION_DATABASE_URL"].replace("postgresql://", "postgresql+psycopg://"))
    with migration.begin() as owner:
        owner.execute(text("update task_events set at = :then"), then)
        owner.execute(text("update discrepancy_resolutions set recorded_at = :then"), then)
    migration.dispose()
    assert found(client, team) == {**NOTHING, "awaiting_resolution": 1, "record_wrong_not_checked": 1}
