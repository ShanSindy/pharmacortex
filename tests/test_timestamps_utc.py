"""The pages print "UTC" after the times the API sends, so the API must send UTC whatever zone the database server is set to."""
import pytest
from sqlalchemy import text

import test_tasks
from test_tasks import make, ok

world = test_tasks.world


def test_database_sessions_answer_in_utc(client):
    from pharmacortex.api import db
    with db.session() as s:
        assert s.scalar(text("show timezone")) == "UTC"


def test_the_times_the_api_sends_carry_no_other_offset(client, world):
    task = ok(make(client, world, title="When"))
    handoff = ok(client.post("/handoffs", headers=world["vera"], json={"request_id": "utc-check-0001", "location_id": "LOC-A"}))
    assert task["created_at"].endswith("+00:00") and handoff["created_at"].endswith("+00:00")


# Instants either side of both United States clock changes of 2026, and one whose UTC form falls on another calendar day in a half-hour zone.
@pytest.mark.parametrize("zone", ["America/Chicago", "Asia/Kolkata", "Pacific/Auckland"])
def test_an_instant_reads_back_in_utc_whatever_zone_the_server_or_the_shell_asks_for(client, monkeypatch, zone):
    from pharmacortex.api import db
    monkeypatch.setenv("PGTZ", zone)        # libpq sends this as its own start-up setting, after the engine's options
    db.engine().dispose()
    try:
        with db.session() as s:
            assert s.scalar(text("show timezone")) == "UTC"
            for instant in ("2026-03-08T07:59:59+00:00", "2026-03-08T08:00:00+00:00", "2026-11-01T06:30:00+00:00", "2026-11-01T07:30:00+00:00",
                            "2026-12-31T20:00:00+00:00"):
                assert s.scalar(text("select cast(:t as timestamptz)"), {"t": instant}).isoformat() == instant
    finally:
        monkeypatch.undo()
        db.engine().dispose()           # later tests get connections opened without the variable


def test_a_due_date_is_a_calendar_date_and_is_not_shifted(client, world):
    task = ok(make(client, world, title="Due", due_date="2026-03-08"))
    assert task["due_date"] == "2026-03-08"
