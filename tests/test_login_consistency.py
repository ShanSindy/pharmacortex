"""Login keeps its lockout counter exact under concurrency and commits a successful login together with its audit row.
Real PostgreSQL, synthetic users. Interleaving is forced without sleeps: a blocker session holds the user's row, the requests are
started, and the test continues once PostgreSQL reports all of them waiting on a lock."""
import threading
import time
import uuid

import pytest
from sqlalchemy import func, select, text

from pharmacortex.api import audit, db, security
from pharmacortex.api import models as m

GOOD, BAD = "login-test-password-123", "wrong-password-1234"


def _user(failed: int = 0) -> str:
    name = f"lg_{uuid.uuid4().hex[:8]}"
    with db.session() as s:
        s.add(m.User(username=name, password_hash=security.hash_password(GOOD), role="viewer", failed_logins=failed))
        s.commit()
    return name


def _row(name: str) -> m.User:
    with db.session() as s:
        return s.scalar(select(m.User).where(m.User.username == name))


def _audit(name: str, outcome: str) -> int:
    with db.session() as s:
        return s.scalar(select(func.count()).select_from(m.AuditLog).where(m.AuditLog.username == name, m.AuditLog.action == "login", m.AuditLog.outcome == outcome)) or 0


def _waiting() -> int:
    with db.session() as s:
        return s.execute(text("select count(*) from pg_stat_activity where wait_event_type = 'Lock' and datname = current_database()")).scalar() or 0


def _concurrent_logins(client, name: str, passwords: list[str]) -> list[int]:
    """Start all logins while a blocker holds the user's row; release once every request waits (or all have finished)."""
    blocker = db.session()
    out: list = [None] * len(passwords)
    threads = [threading.Thread(target=lambda i=i, p=p: out.__setitem__(i, client.post("/auth/login", json={"username": name, "password": p}).status_code))
               for i, p in enumerate(passwords)]
    try:
        blocker.execute(select(m.User).where(m.User.username == name).with_for_update()).all()
        for t in threads:
            t.start()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and _waiting() < len(passwords) and any(t.is_alive() for t in threads):
            time.sleep(0.02)
    finally:
        blocker.rollback(); blocker.close()
    for t in threads:
        t.join(60)
    assert not any(t.is_alive() for t in threads)
    return out


def test_parallel_wrong_passwords_are_all_counted(client):
    name = _user()
    assert _concurrent_logins(client, name, [BAD, BAD]) == [401, 401]
    assert _row(name).failed_logins == 2


def test_parallel_guessing_cannot_get_past_the_lockout(client):
    name = _user()
    codes = _concurrent_logins(client, name, [BAD] * 5)
    assert set(codes) == {401}
    u = _row(name)
    assert u.locked_until is not None, "five parallel failures must lock the account"
    assert client.post("/auth/login", json={"username": name, "password": GOOD}).status_code == 401      # locked, indistinguishable from a wrong password


@pytest.fixture
def failing_login_audit(monkeypatch):
    """Make the audit INSERT of a *successful* login fail inside PostgreSQL (an action longer than its column)."""
    record, add = audit.record, getattr(audit, "add", None)

    def reject(session):
        session.add(m.AuditLog(username="test", action="x" * 200))

    def bad_record(username, action, *a, **k):
        if action == "login" and k.get("outcome", "ok") == "ok":
            with db.session() as s:
                reject(s); s.commit()
        return record(username, action, *a, **k)
    monkeypatch.setattr(audit, "record", bad_record)
    if add is not None:
        def bad_add(session, username, action, *a, **k):
            if action == "login" and k.get("outcome", "ok") == "ok":
                return reject(session)
            return add(session, username, action, *a, **k)
        monkeypatch.setattr(audit, "add", bad_add)


def test_successful_login_is_not_committed_without_its_audit_row(client, failing_login_audit, monkeypatch):
    name = _user(failed=3)
    r = client.post("/auth/login", json={"username": name, "password": GOOD})
    assert r.status_code == 500 and "access_token" not in r.text
    assert _row(name).failed_logins == 3 and _audit(name, "ok") == 0     # nothing half-applied
    monkeypatch.undo()
    r = client.post("/auth/login", json={"username": name, "password": GOOD})
    assert r.status_code == 200 and r.json()["access_token"]
    assert _row(name).failed_logins == 0 and _audit(name, "ok") == 1


def test_failed_and_locked_logins_keep_their_independent_audit_rows(client):
    name = _user()
    assert client.post("/auth/login", json={"username": name, "password": BAD}).status_code == 401
    assert _row(name).failed_logins == 1 and _audit(name, "failed") == 1
    for _ in range(4):
        client.post("/auth/login", json={"username": name, "password": BAD})
    assert client.post("/auth/login", json={"username": name, "password": GOOD}).status_code == 401   # locked: audited as denied, answered like a wrong password
    assert _audit(name, "denied") == 1
    assert client.post("/auth/login", json={"username": "no_such_user_" + uuid.uuid4().hex[:6], "password": BAD}).status_code == 401
