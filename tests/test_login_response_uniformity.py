"""Login failures are externally indistinguishable: an unknown account, a wrong password, an inactive account and a locked account (with the
right or the wrong password) all answer with the same status, body and headers, and all do one password verification. The audit log keeps the
distinct reason. Spoofed forwarding headers change nothing. Real PostgreSQL, synthetic users.

Not claimed: timing indistinguishability. The unknown-user path still differs in database work (no row to update), so a measurement attack with
enough samples may still tell paths apart; what is removed is the status code/body oracle and the skipped password hash."""
import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from pharmacortex.api import db, security
from pharmacortex.api import models as m

GOOD, BAD = "uniform-test-password-123", "wrong-password-1234"


def _make(**kw) -> str:
    name = f"un_{uuid.uuid4().hex[:8]}"
    with db.session() as s:
        s.add(m.User(username=name, password_hash=security.hash_password(GOOD), role="viewer", **kw))
        s.commit()
    return name


def _login(client, name, pw, headers=None):
    return client.post("/auth/login", json={"username": name, "password": pw}, headers=headers or {})


def _shape(r):
    return r.status_code, r.json(), sorted((k.lower(), v) for k, v in r.headers.items() if k.lower() not in {"date", "server"})


def _user_row(name):
    with db.session() as s:
        return s.scalar(select(m.User).where(m.User.username == name))


def _reasons(name):
    with db.session() as s:
        return sorted(f"{a.outcome}/{(a.detail or {}).get('reason', '')}" for a in s.scalars(select(m.AuditLog).where(m.AuditLog.username == name, m.AuditLog.action == "login")))


def locked_user():
    return _make(locked_until=dt.datetime.now(dt.UTC) + dt.timedelta(minutes=15))


def test_every_failure_has_the_same_status_body_and_headers(client):
    shapes = {
        "unknown": _shape(_login(client, "ghost_" + uuid.uuid4().hex[:6], BAD)),
        "wrong_password": _shape(_login(client, _make(), BAD)),
        "inactive_right_password": _shape(_login(client, _make(is_active=False), GOOD)),
        "locked_right_password": _shape(_login(client, locked_user(), GOOD)),
        "locked_wrong_password": _shape(_login(client, locked_user(), BAD)),
    }
    assert shapes["unknown"][0] == 401 and shapes["unknown"][1] == {"error": {"code": 401, "message": "invalid credentials"}}
    assert len({repr(v) for v in shapes.values()}) == 1, shapes


def test_a_locked_account_with_the_right_password_gets_no_token_and_no_state_change(client):
    name = locked_user()
    before = _user_row(name)
    r = _login(client, name, GOOD)
    after = _user_row(name)
    assert r.status_code == 401 and "access_token" not in r.text
    assert (after.failed_logins, after.locked_until) == (before.failed_logins, before.locked_until)       # a locked account's attempts neither extend nor reset the lock


def test_the_audit_log_keeps_distinct_reasons_for_each_failure(client):
    ghost = "ghost_" + uuid.uuid4().hex[:6]
    _login(client, ghost, BAD)
    wrong, locked, inactive = _make(), locked_user(), _make(is_active=False)
    _login(client, wrong, BAD); _login(client, locked, GOOD); _login(client, inactive, GOOD)
    assert _reasons(ghost) == ["failed/unknown_user"] and _reasons(wrong) == ["failed/bad_password"]
    assert _reasons(locked) == ["denied/locked"] and _reasons(inactive) == ["failed/bad_password"]


@pytest.mark.parametrize("make_user, expected_calls", [(None, 1), (_make, 1), (locked_user, 1), (lambda: _make(is_active=False), 1)])
def test_every_failure_path_performs_one_password_verification(client, monkeypatch, make_user, expected_calls):
    """Unknown user: the dummy hash. Existing user (wrong, locked or inactive): their own hash. No path skips the work."""
    calls = []
    real = security.verify_password
    monkeypatch.setattr(security, "verify_password", lambda pw, h: calls.append(h) or real(pw, h))
    name = "ghost_" + uuid.uuid4().hex[:6] if make_user is None else make_user()
    assert _login(client, name, BAD).status_code == 401
    assert len(calls) == expected_calls
    assert calls[0] == security.DUMMY_HASH if make_user is None else calls[0] != security.DUMMY_HASH


def test_brute_force_protection_is_intact_and_lockout_still_counts_per_account(client):
    name = _make()
    for _ in range(5):
        assert _login(client, name, BAD).status_code == 401
    row = _user_row(name)
    assert row.locked_until is not None and row.locked_until > dt.datetime.now(dt.UTC) and row.failed_logins == 0
    assert _login(client, name, GOOD).status_code == 401                              # locked even for the right password
    other = _make()
    assert _login(client, other, GOOD).status_code == 200                              # other accounts are unaffected


def test_forwarding_headers_do_not_change_responses_or_lockout_counting(client):
    spoof = {"X-Forwarded-For": "203.0.113.9", "X-Real-IP": "198.51.100.7", "Forwarded": "for=192.0.2.1"}
    name = _make()
    for i in range(5):
        assert _login(client, name, BAD, headers={"X-Forwarded-For": f"10.0.0.{i}"}).status_code == 401        # a different claimed source each time
    assert _user_row(name).locked_until is not None                                                           # still one counter for the account
    assert _shape(_login(client, name, GOOD, headers=spoof)) == _shape(_login(client, name, GOOD))
    ok = _make()
    r = _login(client, ok, GOOD, headers=spoof)
    assert r.status_code == 200 and client.get("/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}).json()["username"] == ok


def test_successful_login_still_issues_a_working_token_and_a_success_audit_row(client):
    name = _make(failed_logins=3)
    r = _login(client, name, GOOD)
    assert r.status_code == 200 and r.json()["token_type"] == "bearer" and _user_row(name).failed_logins == 0
    assert _reasons(name) == ["ok/"]


def test_a_locked_account_with_the_right_password_also_performs_exactly_one_verification(client, monkeypatch):
    calls = []
    real = security.verify_password
    monkeypatch.setattr(security, "verify_password", lambda pw, h: calls.append(h) or real(pw, h))
    assert _login(client, locked_user(), GOOD).status_code == 401 and len(calls) == 1
