"""The guided lookup over operational tasks: read-only, location-scoped, no free text, never an all-clear."""
import test_tasks
from test_tasks import act, make, ok

world = test_tasks.world


def look(client, world, **params):
    return client.get("/assistant/query", headers=world["vera"], params={"category": "tasks", "location_id": "LOC-A"} | params)


def test_lists_unfinished_tasks_of_one_location_without_their_free_text(client, world):
    first = ok(make(client, world, title="Secret wording", note="More wording", priority="urgent", due_date="2000-01-01"))
    done = ok(make(client, world, title="Finished"))
    ok(act(client, world, ok(act(client, world, done, "claim")), "complete"))
    ok(make(client, world, who="ana", location_id="LOC-B"))
    out = ok(look(client, world))
    assert [r["id"] for r in out["tables"][0]["rows"]] == [first["id"]]
    assert out["summary"][0].startswith("1 unfinished tasks are recorded at LOC-A now: 1 overdue, 0 with an escalation waiting, 1 without an owner.")
    assert "wording" not in str(out)
    assert out["evidence"] == [f"task:{first['id']}"]
    assert any("today" in x for x in out["limitations"])


def test_nothing_recorded_is_not_reported_as_nothing_to_do(client, world):
    out = ok(look(client, world))
    assert out["tables"][0]["rows"] == [] and any("does not mean" in x for x in out["limitations"])


def test_filters_are_validated(client, world):
    assert look(client, world, location_id="LOC-Z").status_code == 422
    assert look(client, world, days=30, supplier_id="SUP-1").status_code == 422
