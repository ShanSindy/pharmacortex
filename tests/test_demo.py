"""`cli demo`: a synthetic operation to look around in. Only into a database where no work and no team exists yet; no fixed or printed passwords."""
import json

import pytest
from sqlalchemy import func, select, text

from pharmacortex.api import models as m


@pytest.fixture()
def clean(client):
    """No recorded work, no team membership and none of the demo accounts."""
    from pharmacortex.api import db

    def wipe():
        with db.session() as s:
            for table in ("handoffs", "tasks", "task_grants"):
                s.execute(text(f"delete from {table}"))
            s.execute(text("delete from users where username in ('demo_technician', 'demo_supervisor', 'demo_coordinator', 'demo_admin')"))
            s.commit()

    wipe()
    yield
    wipe()


def count(model):
    from pharmacortex.api import db
    with db.session() as s:
        return s.scalar(select(func.count()).select_from(model))


def test_it_creates_the_four_roles_with_work_that_shows_each_state(client, clean, tmp_path, capsys):
    from pharmacortex import demo
    made = demo.load(tmp_path)
    passwords = json.loads(made["passwords"].read_text())
    assert sorted(passwords) == ["demo_admin", "demo_coordinator", "demo_supervisor", "demo_technician"]
    assert len(set(passwords.values())) == 4 and all(len(p) >= 16 for p in passwords.values())
    assert all(p not in capsys.readouterr().out for p in passwords.values())
    token = client.post("/auth/login", json={"username": "demo_supervisor", "password": passwords["demo_supervisor"]}).json()["access_token"]
    head = {"Authorization": "Bearer " + token}
    access = client.get("/tasks/access", headers=head).json()
    assert access["locations"] == ["LOC-A"] and access["supervises"] == ["LOC-A"]
    assert client.get("/tasks", headers=head, params={"overdue": "true"}).json()["total"] >= 1
    assert client.get("/tasks", headers=head, params={"escalated": "true"}).json()["total"] >= 1
    pending = client.get("/handoffs", headers=head, params={"pending": "true"}).json()
    assert pending["total"] == 1
    listed = {i["task_id"] for i in pending["items"][0]["items"]}
    now = {x["id"]: x["state"] for x in client.get("/tasks", headers=head, params={"location": "LOC-A", "state": "all", "page_size": 50}).json()["items"]}
    # the next shift has something to compare: listed work finished since, listed work still open, and work raised since
    assert any(now[i] == "done" for i in listed) and any(now[i] != "done" for i in listed) and any(i not in listed for i in now)


@pytest.mark.parametrize("left_over", ["a grant", "a task", "an account"])
def test_it_refuses_where_work_or_a_team_already_exists_and_changes_nothing(client, tokens, clean, tmp_path, left_over):
    from pharmacortex import demo
    from pharmacortex.api import db, security
    with db.session() as s:
        vera = s.scalar(select(m.User).where(m.User.username == "vera"))
        if left_over == "a grant":
            s.add(m.TaskGrant(user_id=vera.id, location_id="LOC-A", supervisor=False))
        elif left_over == "a task":
            s.add(m.Task(location_id="LOC-A", kind="other", title="Real work", created_by=vera.id, request_id="real-work-0001", request_hash="x" * 64))
        else:
            s.add(m.User(username="demo_admin", password_hash=security.hash_password("someone-elses-password-1"), role="viewer"))
        s.commit()
    before = count(m.User), count(m.Task), count(m.TaskGrant), count(m.Handoff)
    with pytest.raises(demo.Refused):
        demo.load(tmp_path)
    assert (count(m.User), count(m.Task), count(m.TaskGrant), count(m.Handoff)) == before and not list(tmp_path.iterdir())


def test_it_refuses_where_secrets_are_mounted_as_in_a_deployment(client, clean, tmp_path, monkeypatch):
    from pharmacortex import demo
    monkeypatch.setenv("PHARMACORTEX_SECRETS_DIR", str(tmp_path / "mounted"))
    with pytest.raises(demo.Refused, match="deployment"):
        demo.load(tmp_path)
    assert count(m.Task) == 0 and not list(tmp_path.iterdir())
