"""Administering task-team membership: administrators only, location grants only, never a role; a change from a stale screen is refused."""
import threading

import pytest
from sqlalchemy import select, text

import test_tasks
from test_tasks import act, make, ok

world = test_tasks.world


def change(client, world, username, level, expected, location="LOC-A", who="adam"):
    return client.post("/admin/task-access", headers=world[who], json={"username": username, "location_id": location, "level": level, "expected": expected})


def row(client, world, username):
    return next(u for u in ok(client.get("/admin/task-access", headers=world["adam"]))["users"] if u["username"] == username)


@pytest.mark.parametrize("who", ["vera", "ana", "otto"])
def test_only_administrators_may_read_or_change_access(client, world, who):
    assert client.get("/admin/task-access", headers=world[who]).status_code == 403
    assert client.get("/admin/task-access/history", headers=world[who]).status_code == 403
    assert change(client, world, "ana", "supervisor", "none", who=who).status_code == 403
    assert row(client, world, "ana")["grants"] == {"LOC-B": "member"}


def test_signed_out_callers_are_refused(client, world):
    assert client.get("/admin/task-access").status_code == 401
    assert client.post("/admin/task-access", json={}).status_code == 401


def test_the_list_shows_effective_access(client, world):
    out = ok(client.get("/admin/task-access", headers=world["adam"]))
    assert out["locations"] == ["LOC-A", "LOC-B", "LOC-C"]
    assert row(client, world, "adam")["effective"] == {x: "administrator" for x in out["locations"]}
    assert row(client, world, "vera") == {"username": "vera", "role": "viewer", "active": True, "grants": {"LOC-A": "member"}, "effective": {"LOC-A": "member"}}
    assert "password" not in str(out)


def test_grant_and_revoke_take_effect_at_once_and_are_audited_with_the_actor(client, world):
    task = ok(make(client, world, title="Private wording"))
    assert client.get(f"/tasks/{task['id']}", headers=world["ana"]).status_code == 404
    assert ok(change(client, world, "ana", "member", "none"))["level"] == "member"
    assert client.get(f"/tasks/{task['id']}", headers=world["ana"]).status_code == 200
    assert ok(change(client, world, "ana", "supervisor", "member"))["level"] == "supervisor"
    assert "LOC-A" in ok(client.get("/tasks/access", headers=world["ana"]))["supervises"]
    assert ok(change(client, world, "ana", "none", "supervisor"))["level"] == "none"
    assert client.get(f"/tasks/{task['id']}", headers=world["ana"]).status_code == 404
    assert client.get("/assistant/query", headers=world["ana"], params={"category": "tasks", "location_id": "LOC-A"}).status_code == 403
    entries = ok(client.get("/admin/task-access/history", headers=world["adam"]))["items"][:3]
    assert [(e["by"], e["username"], e["location_id"], e["level"], e["previous"]) for e in entries] == [
        ("adam", "ana", "LOC-A", "none", "supervisor"), ("adam", "ana", "LOC-A", "supervisor", "member"), ("adam", "ana", "LOC-A", "member", "none")]


def test_revoking_reports_the_unfinished_work_left_with_the_person(client, world):
    for _ in range(2):
        t = ok(make(client, world))
        ok(act(client, world, t, "assign", owner="vera"))
    assert ok(change(client, world, "vera", "none", "member"))["unfinished_owned"] == 2


def test_a_change_from_a_stale_screen_is_refused_and_changes_nothing(client, world):
    ok(change(client, world, "ana", "supervisor", "none"))
    stale = change(client, world, "ana", "member", "none")              # this screen still shows "no access"
    assert stale.status_code == 409 and "reload" in stale.text
    assert row(client, world, "ana")["grants"]["LOC-A"] == "supervisor"


def test_asking_for_what_is_already_so_changes_and_records_nothing(client, world):
    before = len(ok(client.get("/admin/task-access/history", headers=world["adam"]))["items"])
    assert ok(change(client, world, "vera", "member", "none"))["changed"] is False
    assert len(ok(client.get("/admin/task-access/history", headers=world["adam"]))["items"]) == before


def test_two_administrators_changing_the_same_person_at_once_cannot_both_win(client, world):
    barrier, replies = threading.Barrier(2), []

    def run(level):
        barrier.wait()
        replies.append((level, change(client, world, "ana", level, "none")))

    threads = [threading.Thread(target=run, args=(level,)) for level in ("member", "supervisor")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(r.status_code for _, r in replies) == [200, 409], [r.text for _, r in replies]
    won = next(level for level, r in replies if r.status_code == 200)
    assert row(client, world, "ana")["grants"]["LOC-A"] == won


@pytest.mark.parametrize("over, status", [
    ({"username": "nobody"}, 404), ({"location_id": "LOC-Z"}, 404), ({"level": "admin"}, 422), ({"role": "admin"}, 422), ({"username": "adam"}, 422)])
def test_only_existing_people_places_and_levels_and_never_a_role(client, world, over, status):
    body = {"username": "ana", "location_id": "LOC-A", "level": "member", "expected": "none"} | over
    assert client.post("/admin/task-access", headers=world["adam"], json=body).status_code == status
    from pharmacortex.api import db
    with db.session() as s:
        assert s.scalar(text("select role from users where username = 'ana'")) == "analyst"


def test_an_inactive_account_has_no_effective_access_and_can_only_lose_grants(client, world):
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    with db.session() as s:
        s.scalar(select(m.User).where(m.User.username == "otto")).is_active = False
        s.commit()
    try:
        assert row(client, world, "otto")["effective"] == {} and row(client, world, "otto")["grants"] == {"LOC-A": "member"}
        assert change(client, world, "otto", "supervisor", "member").status_code == 422
        assert change(client, world, "otto", "none", "member").status_code == 200
    finally:
        with db.session() as s:
            s.scalar(select(m.User).where(m.User.username == "otto")).is_active = True
            s.commit()


@pytest.mark.parametrize("change_to", ["none", "supervisor"])
def test_a_change_to_access_waits_for_a_write_in_progress_and_neither_is_lost(client, world, change_to):
    """A real write: it holds a shared lock on the grant and then needs the user row for its foreign keys. The administrator must not hold that row against it."""
    from pharmacortex.api import db, tasks
    from pharmacortex.api import models as m
    task = ok(make(client, world))
    replies = []
    with db.session() as writing:
        vera = writing.scalar(select(m.User).where(m.User.username == "vera"))
        assert tasks.may_write(writing, vera, "LOC-A")
        t = threading.Thread(target=lambda: replies.append(change(client, world, "vera", change_to, "member")))
        t.start()
        t.join(timeout=1.5)
        assert t.is_alive() and not replies
        writing.add(m.TaskEvent(task_id=task["id"], actor_id=vera.id, action="comment", from_state="open", to_state="open", owner_id=None, note="written while waiting"))
        writing.commit()
    t.join(timeout=30)
    assert replies and replies[0].status_code == 200, [r.text for r in replies]
    assert "written while waiting" in client.get(f"/tasks/{task['id']}", headers=world["adam"]).text


def test_a_name_with_an_invisible_character_is_refused_as_input(client, world):
    assert change(client, world, "ve\x00ra", "member", "none").status_code == 422
