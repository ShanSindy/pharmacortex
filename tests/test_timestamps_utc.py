"""The pages print "UTC" after the times the API sends, so the API must send UTC whatever zone the database server is set to."""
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
