"""What changed at a location since its latest handoff: derived from recorded tasks and their history, under the same membership as the handoffs."""
import pytest
from sqlalchemy import text

import test_tasks
from test_tasks import act, make, ok

world = test_tasks.world

_n = iter(range(1, 10_000))


@pytest.fixture(autouse=True)
def no_earlier_handoffs(world):
    from pharmacortex.api import db
    with db.session() as s:
        s.execute(text("delete from handoffs"))
        s.commit()


def hand(client, world, location="LOC-A", who="vera"):
    return ok(client.post("/handoffs", headers=world[who], json={"request_id": f"since-request-{next(_n)}", "location_id": location}))


def since(client, world, location="LOC-A", who="otto"):
    return client.get("/handoffs/since", headers=world[who], params={"location": location})


def finish(client, world, task, how="complete"):
    if how == "complete":
        task = ok(act(client, world, task, "claim"))
        return ok(act(client, world, task, "complete"))
    return ok(act(client, world, task, "cancel", note="not needed"))


def titles(rows):
    return [r["title"] for r in rows]


def test_without_a_handoff_nothing_is_claimed_to_have_changed(client, world):
    ok(make(client, world, title="Open one"))
    out = ok(since(client, world))
    assert out["handoff"] is None and all(out[k] == {"total": 0, "items": []} for k in ("finished", "added", "carried", "unlisted"))


def test_work_is_sorted_by_what_happened_to_it_since_the_handoff(client, world):
    before = ok(make(client, world, title="Finished before"))
    finish(client, world, before)
    done = ok(make(client, world, title="Done since"))
    dropped = ok(make(client, world, title="Cancelled since"))
    ok(make(client, world, title="Still open"))
    again = finish(client, world, ok(make(client, world, title="Reopened since")))
    h = hand(client, world)
    finish(client, world, done)
    finish(client, world, dropped, "cancel")
    ok(act(client, world, again, "reopen", note="not actually done"))
    ok(make(client, world, title="New since"))
    finish(client, world, ok(make(client, world, title="New and already done")))
    ok(make(client, world, who="ana", location_id="LOC-B", title="Elsewhere"))
    out = ok(since(client, world))
    assert out["handoff"]["id"] == h["id"] and out["handoff"]["created_by"] == "vera" and out["location_id"] == "LOC-A"
    assert sorted(titles(out["finished"]["items"])) == ["Cancelled since", "Done since", "New and already done"]
    assert titles(out["added"]["items"]) == ["New since"]
    assert titles(out["carried"]["items"]) == ["Still open"]
    assert titles(out["unlisted"]["items"]) == ["Reopened since"]
    assert {r["state"] for r in out["finished"]["items"]} == {"done", "cancelled"}


def test_the_latest_handoff_of_that_location_is_the_reference(client, world):
    ok(make(client, world, title="Open one"))
    hand(client, world)
    second = hand(client, world)
    hand(client, world, location="LOC-B", who="ana")
    assert ok(since(client, world))["handoff"]["id"] == second["id"]


def test_long_lists_are_cut_but_counted(client, world, monkeypatch):
    from pharmacortex.api import handoffs
    monkeypatch.setattr(handoffs, "SHOWN", 2)
    hand(client, world)
    for i in range(3):
        ok(make(client, world, title=f"New {i}"))
    added = ok(since(client, world))["added"]
    assert added["total"] == 3 and len(added["items"]) == 2


def test_work_left_out_of_a_full_handoff_is_not_called_new_and_finished_work_is_latest_first(client, world, monkeypatch):
    from pharmacortex.api import handoffs
    monkeypatch.setattr(handoffs, "MAX_ITEMS", 1)
    first = ok(make(client, world, title="Listed", priority="urgent"))
    second = ok(make(client, world, title="Left out"))
    assert hand(client, world)["omitted"] == 1
    assert titles(ok(since(client, world))["unlisted"]["items"]) == ["Left out"]
    finish(client, world, first)
    finish(client, world, second, "cancel")
    out = ok(since(client, world))
    assert titles(out["finished"]["items"]) == ["Left out", "Listed"] and out["handoff"]["omitted"] == 1 and out["unlisted"]["total"] == 0


def test_membership_is_required_and_revocation_applies_at_once(client, world):
    hand(client, world)
    assert since(client, world, who="ana").status_code == 403
    assert since(client, world, location="LOC-Z").status_code == 404
    assert client.get("/handoffs/since", headers=world["otto"]).status_code == 422
    assert client.get("/handoffs/since", params={"location": "LOC-A"}).status_code == 401
    ok(since(client, world))
    from pharmacortex.api import db
    with db.session() as s:
        s.execute(text("delete from task_grants where user_id = (select id from users where username = 'otto')"))
        s.commit()
    assert since(client, world).status_code == 403


def test_a_task_carried_over_says_what_changed_about_it_and_changed_ones_come_first(client, world, monkeypatch):
    from pharmacortex.api import handoffs
    ok(make(client, world, title="Untouched", priority="urgent"))
    taken = ok(make(client, world, title="Taken on"))
    raised = ok(make(client, world, title="Raised", due_date="2000-01-01"))
    hand(client, world)
    ok(act(client, world, taken, "claim"))
    ok(act(client, world, raised, "update", priority="high"))
    carried = ok(since(client, world))["carried"]
    rows = {r["title"]: r for r in carried["items"]}
    assert rows["Untouched"]["was"] == {} and rows["Untouched"]["overdue"] is False and rows["Untouched"]["reopened"] is False
    assert rows["Taken on"]["was"] == {"owner": None, "state": "open"} and rows["Taken on"]["owner"] is not None
    assert rows["Raised"]["was"] == {"priority": "normal"} and rows["Raised"]["priority"] == "high" and rows["Raised"]["overdue"] is True
    assert carried["changed"] == 2
    monkeypatch.setattr(handoffs, "SHOWN", 2)                       # a change must not be hidden behind a more urgent unchanged task
    cut = ok(since(client, world))["carried"]
    assert cut["total"] == 3 and sorted(titles(cut["items"])) == ["Raised", "Taken on"]


def test_work_reopened_since_the_handoff_is_marked_as_reopened(client, world):
    again = finish(client, world, ok(make(client, world, title="Back again")))
    hand(client, world)
    ok(act(client, world, again, "reopen", note="not actually done"))
    row, = ok(since(client, world))["unlisted"]["items"]
    assert row["reopened"] is True


def test_a_moved_due_date_and_a_newly_raised_or_answered_escalation_count_as_changes(client, world):
    moved = ok(make(client, world, title="Moved", due_date="2000-01-01"))
    cleared = ok(make(client, world, title="Cleared", due_date="2000-01-01"))
    raised = ok(make(client, world, title="Escalated since"))
    answered = ok(act(client, world, ok(make(client, world, title="Answered since")), "escalate", note="please look"))
    hand(client, world)
    ok(act(client, world, moved, "update", due_date="2999-01-01"))
    ok(act(client, world, cleared, "update", clear_due_date=True))
    ok(act(client, world, raised, "escalate", note="needs someone"))
    ok(act(client, world, answered, "acknowledge", who="otto"))
    carried = ok(since(client, world))["carried"]
    rows = {r["title"]: r for r in carried["items"]}
    assert rows["Moved"]["was"] == {"due_date": "2000-01-01"} and rows["Moved"]["overdue"] is False
    assert rows["Cleared"]["was"] == {"due_date": "2000-01-01"} and rows["Cleared"]["due_date"] is None
    assert rows["Escalated since"]["was"] == {"escalation_waiting": False} and rows["Escalated since"]["escalation_waiting"] is True
    assert rows["Answered since"]["was"] == {"escalation_waiting": True} and rows["Answered since"]["escalation_waiting"] is False
    assert carried["changed"] == 4


def test_the_groups_are_read_from_one_snapshot(client, world, monkeypatch):
    from pharmacortex.api import handoffs
    seen = []
    real = handoffs.changes
    monkeypatch.setattr(handoffs, "changes", lambda session, location: seen.append(session.scalar(text("show transaction_isolation"))) or real(session, location))
    ok(since(client, world))
    assert seen == ["repeatable read"]
