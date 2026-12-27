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


@pytest.fixture()
def no_other_accounts(monkeypatch):
    """The test database keeps the suite's own accounts; for these cases only demonstration accounts count as existing."""
    from pharmacortex import demo
    real = demo._accounts
    monkeypatch.setattr(demo, "_accounts", lambda s: [u for u in real(s) if u.startswith("demo_")])


def count(model):
    from pharmacortex.api import db
    with db.session() as s:
        return s.scalar(select(func.count()).select_from(model))


def test_it_creates_the_four_roles_with_work_that_shows_each_state(client, clean, no_other_accounts, tmp_path, capsys):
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
def test_it_refuses_where_work_or_a_team_already_exists_and_changes_nothing(client, tokens, clean, no_other_accounts, tmp_path, left_over):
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


def test_it_refuses_a_database_that_has_any_account_even_without_recorded_work(client, tokens, clean, tmp_path):
    from pharmacortex import demo
    before = count(m.User)
    with pytest.raises(demo.Refused, match="account"):
        demo.load(tmp_path)
    assert count(m.User) == before and not list(tmp_path.iterdir())


def test_it_refuses_a_database_on_another_machine(client, clean, no_other_accounts, tmp_path, monkeypatch):
    from pharmacortex import demo
    monkeypatch.setattr(demo, "_is_local", lambda url: False)
    with pytest.raises(demo.Refused, match="this machine"):
        demo.load(tmp_path)
    assert not list(tmp_path.iterdir())


def test_an_earlier_password_file_is_never_overwritten(client, clean, no_other_accounts, tmp_path):
    from pharmacortex import demo
    earlier = tmp_path / demo.PASSWORD_FILE
    earlier.write_text("another database's passwords", encoding="utf-8")
    before = count(m.User)
    with pytest.raises(demo.Refused, match="already exists"):
        demo.load(tmp_path)
    assert earlier.read_text(encoding="utf-8") == "another database's passwords" and count(m.User) == before


@pytest.mark.parametrize("failure", [RuntimeError, KeyboardInterrupt])
def test_an_interrupted_run_leaves_nothing_and_can_be_run_again(client, clean, no_other_accounts, tmp_path, monkeypatch, failure):
    from pharmacortex import demo
    from pharmacortex.api import handoffs

    def broken(*a, **k):
        raise failure("stopped half way")

    before = count(m.User)
    with monkeypatch.context() as half:
        half.setattr(handoffs, "create", broken)                  # some tasks are already committed by then
        with pytest.raises(failure):
            demo.load(tmp_path)
    assert (count(m.User), count(m.Task), count(m.TaskGrant), count(m.Handoff)) == (before, 0, 0, 0) and not list(tmp_path.iterdir())
    demo.load(tmp_path)
    assert count(m.Task) > 0


def test_loading_is_audited_as_an_operator_action(client, clean, no_other_accounts, tmp_path):
    from pharmacortex import demo
    from pharmacortex.api import db
    demo.load(tmp_path)
    with db.session() as s:
        entry = s.scalars(select(m.AuditLog).where(m.AuditLog.action == "demo.load").order_by(m.AuditLog.id.desc())).first()
    assert entry is not None and entry.username is None


def test_the_passwords_are_kept_when_the_cleanup_itself_fails(client, clean, no_other_accounts, tmp_path, monkeypatch):
    from pharmacortex import demo
    from pharmacortex.api import handoffs

    def broken(*a, **k):
        raise RuntimeError("database gone")

    monkeypatch.setattr(handoffs, "create", broken)
    monkeypatch.setattr(demo, "_remove", broken)
    with pytest.raises(RuntimeError):
        demo.load(tmp_path)
    assert (tmp_path / demo.PASSWORD_FILE).is_file()      # the accounts may still exist


@pytest.mark.parametrize("url, local", [
    ("postgresql://u:p@127.0.0.1:5/d", True), ("postgresql://u:p@localhost/d", True), ("postgresql://u:p@[::1]/d", True),
    ("postgresql://u:p@db.example/d", False), ("postgresql://u:p@/d?host=db.example", False), ("postgresql://u:p@127.0.0.1/d?hostaddr=10.0.0.5", False),
    ("postgresql://u:p@127.0.0.1/d?host=db.example", False), ("postgresql://u:p@/d", False)])
def test_only_an_address_that_names_this_machine_counts_as_local(url, local):
    from sqlalchemy.engine import make_url

    from pharmacortex import demo
    assert demo._is_local(make_url(url)) is local
