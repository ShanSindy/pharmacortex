"""Password verification runs outside the account row lock and outside any database connection, and its result is revalidated under the lock.
Real PostgreSQL, synthetic users. Interleavings are forced with events inside the verifier (no sleeps decide an outcome): a test holds one login
inside the verification step, changes the account through another session, then lets the verification finish."""
import datetime as dt
import threading
import uuid

import pytest
from argon2 import PasswordHasher
from sqlalchemy import func, select

from pharmacortex.api import audit, db, security
from pharmacortex.api import models as m

GOOD, BAD, OTHER = "login-test-password-123", "wrong-password-1234", "another-test-password-9"


def _user(password: str = GOOD, **kw) -> str:
    name = f"vl_{uuid.uuid4().hex[:8]}"
    with db.session() as s:
        s.add(m.User(username=name, password_hash=security.hash_password(password), role="viewer", **kw))
        s.commit()
    return name


def _row(name: str) -> m.User | None:
    with db.session() as s:
        return s.scalar(select(m.User).where(m.User.username == name))


def _update(name: str, **kw) -> None:
    with db.session() as s:
        u = s.scalar(select(m.User).where(m.User.username == name))
        for k, v in kw.items():
            setattr(u, k, v)
        s.commit()


def _audit(name: str, outcome: str) -> int:
    with db.session() as s:
        return s.scalar(select(func.count()).select_from(m.AuditLog).where(m.AuditLog.username == name, m.AuditLog.action == "login", m.AuditLog.outcome == outcome)) or 0


class Hold:
    """Holds the first `n` calls of the verifier until released; later calls run normally."""
    def __init__(self, monkeypatch, n: int = 1):
        self.entered, self.release, self.calls, self.n, self._lock = threading.Semaphore(0), threading.Event(), 0, n, threading.Lock()
        real = security.verify_password

        def slow(pw, hashed):
            with self._lock:
                self.calls += 1
                mine = self.calls <= self.n
            if mine:
                self.entered.release()
                assert self.release.wait(60)
            return real(pw, hashed)
        monkeypatch.setattr(security, "verify_password", slow)

    def wait_entered(self, k: int = 1) -> None:
        for _ in range(k):
            assert self.entered.acquire(timeout=30)


def _login_async(client, name: str, password: str, out: list, i: int = 0) -> threading.Thread:
    t = threading.Thread(target=lambda: out.__setitem__(i, client.post("/auth/login", json={"username": name, "password": password})))
    t.start()
    return t


def test_verification_holds_neither_a_connection_nor_the_row_lock(client, monkeypatch):
    name, hold, out = _user(), Hold(monkeypatch), [None]
    t = _login_async(client, name, GOOD, out)
    hold.wait_entered()
    assert db.engine().pool.checkedout() == 0                       # no pooled connection is held while verifying
    with db.session() as s:                                          # and the account row is free: NOWAIT would raise if it were locked
        s.execute(select(m.User).where(m.User.username == name).with_for_update(nowait=True)).all()
        s.rollback()
    hold.release.set(); t.join(60)
    assert out[0].status_code == 200 and out[0].json()["access_token"]


def test_a_password_change_during_verification_discards_a_stale_success(client, monkeypatch):
    name, hold, out = _user(), Hold(monkeypatch), [None]
    t = _login_async(client, name, GOOD, out)
    hold.wait_entered()
    _update(name, password_hash=security.hash_password(OTHER))      # the password is changed while the old one is being verified
    hold.release.set(); t.join(60)
    r = out[0]
    assert r.status_code == 401 and "access_token" not in r.text    # the old password verified against the OLD hash; that result must not log anyone in
    assert _audit(name, "ok") == 0 and _row(name).failed_logins == 1


def test_a_stale_failure_is_reverified_against_the_new_hash(client, monkeypatch):
    name, hold, out = _user(), Hold(monkeypatch), [None]
    t = _login_async(client, name, OTHER, out)                      # fails against the old hash...
    hold.wait_entered()
    _update(name, password_hash=security.hash_password(OTHER))      # ...but is the new password
    hold.release.set(); t.join(60)
    assert out[0].status_code == 200 and out[0].json()["access_token"]      # re-verified once against the new hash
    assert _row(name).failed_logins == 0


def test_deactivation_during_verification_blocks_the_login(client, monkeypatch):
    name, hold, out = _user(), Hold(monkeypatch), [None]
    t = _login_async(client, name, GOOD, out)
    hold.wait_entered()
    _update(name, is_active=False)
    hold.release.set(); t.join(60)
    assert out[0].status_code == 401 and "access_token" not in out[0].text and _audit(name, "ok") == 0


def test_deletion_during_verification_answers_like_an_unknown_user(client, monkeypatch):
    name, hold, out = _user(), Hold(monkeypatch), [None]
    t = _login_async(client, name, GOOD, out)
    hold.wait_entered()
    with db.session() as s:
        s.delete(s.scalar(select(m.User).where(m.User.username == name)))
        s.commit()
    hold.release.set(); t.join(60)
    unknown = client.post("/auth/login", json={"username": "gone_" + uuid.uuid4().hex[:6], "password": GOOD})
    assert out[0].status_code == 401 and out[0].json() == unknown.json()


def test_lockout_during_verification_is_honoured(client, monkeypatch):
    name, hold, out = _user(), Hold(monkeypatch), [None]
    t = _login_async(client, name, GOOD, out)
    hold.wait_entered()
    for _ in range(5):                                                # five wrong guesses lock the account while the right password is in flight
        assert client.post("/auth/login", json={"username": name, "password": BAD}).status_code == 401
    assert _row(name).locked_until is not None
    hold.release.set(); t.join(60)
    assert out[0].status_code == 401 and "access_token" not in out[0].text and _audit(name, "ok") == 0


def test_success_racing_failures_leaves_a_consistent_counter(client, monkeypatch):
    name, hold, out = _user(failed_logins=2), Hold(monkeypatch), [None]
    t = _login_async(client, name, GOOD, out)
    hold.wait_entered()
    assert client.post("/auth/login", json={"username": name, "password": BAD}).status_code == 401      # counted: 3
    hold.release.set(); t.join(60)
    assert out[0].status_code == 200                                  # the success lands after it and resets the counter
    assert _row(name).failed_logins == 0 and _audit(name, "ok") == 1 and _audit(name, "failed") == 1


def test_weak_hash_is_upgraded_on_success_and_never_downgraded(client):
    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    name = _user()
    _update(name, password_hash=weak.hash(GOOD))
    assert client.post("/auth/login", json={"username": name, "password": GOOD}).status_code == 200
    h = _row(name).password_hash
    assert not security._ph.check_needs_rehash(h) and security.verify_password(GOOD, h)
    assert client.post("/auth/login", json={"username": name, "password": GOOD}).status_code == 200
    assert _row(name).password_hash == h                              # a current-strength hash is left alone


def test_a_stale_rehash_never_overwrites_a_concurrently_changed_password(client, monkeypatch):
    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    name = _user()
    _update(name, password_hash=weak.hash(GOOD))
    hold, out = Hold(monkeypatch), [None]
    t = _login_async(client, name, GOOD, out)
    hold.wait_entered()
    new = security.hash_password(OTHER)
    _update(name, password_hash=new)
    hold.release.set(); t.join(60)
    assert out[0].status_code == 401 and _row(name).password_hash == new      # the upgraded hash of the OLD password was discarded


def test_the_token_is_signed_only_after_the_login_commits(client, monkeypatch):
    name, seen = _user(), []
    real = security.create_token

    def spy(*a, **k):
        seen.append(_audit(name, "ok"))                               # read through another connection: only committed rows are visible
        return real(*a, **k)
    monkeypatch.setattr(security, "create_token", spy)
    assert client.post("/auth/login", json={"username": name, "password": GOOD}).status_code == 200
    assert seen == [1]


def test_a_failing_commit_issues_no_token_and_changes_nothing(client, monkeypatch):
    name = _user(failed_logins=2)
    real_add = audit.add

    def bad(session, username, action, *a, **k):
        if action == "login" and k.get("outcome", "ok") == "ok":
            raise RuntimeError("audit down")
        return real_add(session, username, action, *a, **k)
    monkeypatch.setattr(audit, "add", bad)
    r = client.post("/auth/login", json={"username": name, "password": GOOD})
    assert r.status_code == 500 and "access_token" not in r.text and _row(name).failed_logins == 2


def test_verification_concurrency_is_bounded_and_overload_answers_503(client, monkeypatch):
    monkeypatch.setattr(security, "_VERIFY_SLOTS", threading.BoundedSemaphore(2))
    monkeypatch.setattr(security, "VERIFY_WAIT_S", 0.3)
    name, hold, out = _user(), Hold(monkeypatch, n=2), [None] * 3
    ts = [_login_async(client, name, GOOD, out, 0), _login_async(client, name, GOOD, out, 1)]
    hold.wait_entered(2)                                              # both slots are in use
    r = client.post("/auth/login", json={"username": name, "password": GOOD})
    assert r.status_code == 503 and r.headers["retry-after"] == "5"
    unknown = client.post("/auth/login", json={"username": "nobody_" + uuid.uuid4().hex[:6], "password": GOOD})
    assert unknown.status_code == 503 and unknown.json() == r.json()   # overload says nothing about the account
    hold.release.set()
    for t in ts:
        t.join(60)
    assert [o.status_code for o in out[:2]] == [200, 200]


def test_many_waiting_logins_do_not_exhaust_database_connections(client, monkeypatch):
    monkeypatch.setattr(security, "_VERIFY_SLOTS", threading.BoundedSemaphore(32))
    names = [_user() for _ in range(14)]                                # more requests than the pool (5 + 5 overflow) can serve if each held a connection
    hold, out = Hold(monkeypatch, n=14), [None] * 14
    ts = [_login_async(client, n, GOOD, out, i) for i, n in enumerate(names)]
    hold.wait_entered(14)
    assert db.engine().pool.checkedout() == 0
    hold.release.set()
    for t in ts:
        t.join(120)
    assert sorted(o.status_code for o in out) == [200] * 14


def test_stronger_hashes_are_never_downgraded(client):
    strong = PasswordHasher(time_cost=security._ph.time_cost + 1, memory_cost=security._ph.memory_cost, parallelism=security._ph.parallelism)
    name = _user()
    _update(name, password_hash=strong.hash(GOOD))
    before = _row(name).password_hash
    assert client.post("/auth/login", json={"username": name, "password": GOOD}).status_code == 200
    assert _row(name).password_hash == before
    assert not security.needs_upgrade(before) and security.needs_upgrade(PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(GOOD))


@pytest.mark.parametrize("state", ["locked", "inactive"])
def test_a_correct_password_costs_one_hash_even_when_the_account_is_refused(client, monkeypatch, state):
    """A rehash on a correct password would double the work only for correct guesses and leak them through timing: it must never happen on a refused login."""
    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    name = _user()
    kw = {"locked_until": dt.datetime.now(dt.UTC) + dt.timedelta(minutes=10)} if state == "locked" else {"is_active": False}
    _update(name, password_hash=weak.hash(GOOD), **kw)
    calls = []
    real_upgraded = security.upgraded_hash
    monkeypatch.setattr(security, "upgraded_hash", lambda pw: (calls.append(1), real_upgraded(pw))[1])
    r = client.post("/auth/login", json={"username": name, "password": GOOD})
    assert r.status_code == 401 and not calls and _row(name).password_hash.startswith("$argon2id$v=19$m=8,")


def test_a_guess_that_goes_stale_twice_is_refused_and_counted_for_the_source(client, monkeypatch):
    name = _user()
    real = security.verify_password
    n = {"i": 0}

    def changing(pw, hashed):
        n["i"] += 1
        _update(name, password_hash=security.hash_password(f"changed-password-{n['i']}-xx"))      # the credentials change during every verification
        return real(pw, hashed)
    monkeypatch.setattr(security, "verify_password", changing)
    r = client.post("/auth/login", json={"username": name, "password": GOOD})
    assert r.status_code == 401 and "access_token" not in r.text and n["i"] == 2
    with db.session() as s:
        assert s.scalar(select(func.count()).select_from(m.AuditLog).where(m.AuditLog.username == name, m.AuditLog.detail["reason"].as_string() == "credentials_changed")) == 1


def test_one_source_cannot_hold_every_slot_and_the_counter_is_released(monkeypatch):
    monkeypatch.setattr(security, "SOURCE_INFLIGHT_MAX", 1)
    gate, entered, out = threading.Event(), threading.Event(), []
    hashed = security.hash_password(GOOD)

    def slow(pw, h):
        entered.set(); assert gate.wait(60)
        return True
    monkeypatch.setattr(security, "verify_password", slow)
    t = threading.Thread(target=lambda: out.append(security.verify_bounded(GOOD, hashed, "203.0.113.7")))
    t.start(); assert entered.wait(30)
    with pytest.raises(security.VerifierBusy):
        security.verify_bounded(GOOD, hashed, "203.0.113.7")                       # same source, at its cap: refused at once
    assert security._inflight == {"203.0.113.7": 1}
    gate.set(); t.join(60)
    assert out == [(True, False)] and not security._inflight


def test_the_shared_unparsed_source_is_not_capped_so_one_client_cannot_block_everyone(client, monkeypatch):
    monkeypatch.setattr(security, "SOURCE_INFLIGHT_MAX", 1)
    name, hold, out = _user(), Hold(monkeypatch), [None]
    t = _login_async(client, name, GOOD, out)
    hold.wait_entered()
    r = client.post("/auth/login", json={"username": name, "password": GOOD})       # test-client peers are not IP addresses: they share the UNPARSED bucket
    assert r.status_code == 200
    hold.release.set(); t.join(60)
    assert out[0].status_code == 200 and not security._inflight


def test_slots_and_counters_are_released_after_a_timeout_and_after_a_verifier_exception(monkeypatch):
    monkeypatch.setattr(security, "VERIFY_WAIT_S", 0.2)
    hashed = security.hash_password(GOOD)
    slots = security._VERIFY_SLOTS
    capacity = slots._initial_value
    held = [slots.acquire() for _ in range(capacity)]                              # every global slot taken
    with pytest.raises(security.VerifierBusy):
        security.verify_bounded(GOOD, hashed, "203.0.113.9")
    assert not security._inflight
    for _ in held:
        slots.release()
    monkeypatch.setattr(security, "verify_password", lambda pw, h: (_ for _ in ()).throw(RuntimeError("verifier broke")))
    with pytest.raises(RuntimeError):
        security.verify_bounded(GOOD, hashed, "203.0.113.9")
    assert not security._inflight
    free = [slots.acquire(blocking=False) for _ in range(capacity)]                # no slot leaked
    assert all(free)
    for _ in free:
        slots.release()


def test_rehash_is_compare_and_set_and_never_overwrites_a_newer_credential(client, monkeypatch):
    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    name = _user()
    _update(name, password_hash=weak.hash(GOOD))
    newer = security.hash_password(OTHER)
    real = security.upgraded_hash

    def late_change(pw):
        _update(name, password_hash=newer)                                         # the credential changes after the login committed, before the rehash is written
        return real(pw)
    monkeypatch.setattr(security, "upgraded_hash", late_change)
    r = client.post("/auth/login", json={"username": name, "password": GOOD})
    assert r.status_code == 200 and _row(name).password_hash == newer              # the rehash of the old password matched nothing


@pytest.mark.parametrize("failure", [security.VerifierBusy(), RuntimeError("db gone")])
def test_a_failing_rehash_does_not_fail_the_login(client, monkeypatch, failure):
    weak = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    name = _user()
    _update(name, password_hash=weak.hash(GOOD))
    before = _row(name).password_hash
    monkeypatch.setattr(security, "upgraded_hash", lambda pw: (_ for _ in ()).throw(failure))
    r = client.post("/auth/login", json={"username": name, "password": GOOD})
    assert r.status_code == 200 and r.json()["access_token"] and _row(name).password_hash == before
