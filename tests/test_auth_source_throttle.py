"""Per-source login throttling: source identity, atomic counting, refusal before hashing, bounded storage, audit once per block, migration. Real PostgreSQL, synthetic users."""
import datetime as dt
import subprocess
import sys
import threading
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from pharmacortex.api import db, security, throttle
from pharmacortex.api import models as m
from pharmacortex.api.main import create_app

ROOT = Path(__file__).resolve().parent.parent
GOOD, BAD = "throttle-test-password-123", "wrong-password-1234"
NOW = dt.datetime(2026, 1, 1, 12, 0, tzinfo=dt.UTC)
CFG = throttle.ThrottleConfig(max_failures=3, window_minutes=10, block_minutes=10, max_rows=50)


def _user() -> str:
    name = f"th_{uuid.uuid4().hex[:8]}"
    with db.session() as s:
        s.add(m.User(username=name, password_hash=security.hash_password(GOOD), role="viewer"))
        s.commit()
    return name


def _from(addr: str) -> TestClient:
    return TestClient(create_app(), client=(addr, 50000), raise_server_exceptions=False)


def _rows() -> dict:
    with db.session() as s:
        return {r.source: r for r in s.execute(text("select * from auth_throttle")).all()}


def _audit(reason: str) -> int:
    with db.session() as s:
        return s.execute(text("select count(*) from audit_log where action='login' and detail->>'reason' = :r"), {"r": reason}).scalar_one()


# --- source identity (no database) -------------------------------------------------------------------------------------------------
def test_normalization_maps_equivalent_addresses_to_one_source_and_garbage_to_one_bucket():
    assert throttle.normalize("203.0.113.9") == "203.0.113.9"
    assert throttle.normalize("::ffff:203.0.113.9") == "203.0.113.9"                                  # IPv4-mapped IPv6
    assert throttle.normalize("2001:db8:1:2:aaaa:bbbb:cccc:dddd") == throttle.normalize("2001:db8:1:2::1") == "2001:db8:1:2::/64"   # one subscriber /64
    assert throttle.normalize("2001:db8:1:3::1") != throttle.normalize("2001:db8:1:2::1")
    assert throttle.normalize("testclient") == throttle.normalize(None) == throttle.normalize("") == throttle.UNPARSED


PROXY = (throttle.ipaddress.ip_network("10.0.0.0/8"),)


def test_forwarding_headers_are_ignored_without_a_trusted_proxy():
    assert throttle.source_of("198.51.100.5", "203.0.113.1, 203.0.113.2", trusted=()) == "198.51.100.5"
    assert throttle.source_of("198.51.100.5", "203.0.113.1", trusted=PROXY) == "198.51.100.5"       # the peer is not a trusted proxy: header ignored


def test_a_trusted_proxy_vouches_only_for_what_it_appended_and_a_forged_left_entry_changes_nothing():
    assert throttle.source_of("10.0.0.7", "203.0.113.1", trusted=PROXY) == "203.0.113.1"
    forged = throttle.source_of("10.0.0.7", "9.9.9.9, 203.0.113.1", trusted=PROXY)                  # client wrote 9.9.9.9; the proxy appended the real address
    assert forged == "203.0.113.1"
    assert throttle.source_of("10.0.0.7", "203.0.113.1, 10.0.0.3", trusted=PROXY) == "203.0.113.1"  # a second trusted hop is skipped
    assert throttle.source_of("10.0.0.7", "not-an-ip", trusted=PROXY) == "10.0.0.7"                  # unparsable: fall back to the last good hop
    assert throttle.source_of("10.0.0.7", None, trusted=PROXY) == "10.0.0.7"


@pytest.mark.parametrize("kw", [{"max_failures": 0}, {"window_minutes": -1}, {"block_minutes": True}, {"max_rows": 1.5}])
def test_invalid_configuration_is_rejected(kw):
    with pytest.raises(ValueError):
        throttle.ThrottleConfig(**kw).validate()


# --- counting ------------------------------------------------------------------------------------------------------------------------
def test_failures_are_counted_blocked_at_the_limit_and_expire(client):
    src = "198.51.100.10"
    assert [throttle.record_failure(src, NOW, CFG) for _ in range(3)] == [False, False, True]
    assert throttle.retry_after(src, NOW) is not None and 590 <= throttle.retry_after(src, NOW) <= 602
    assert throttle.retry_after(src, NOW + dt.timedelta(minutes=11)) is None                          # block over
    throttle.record_failure(src, NOW + dt.timedelta(minutes=11), CFG)                                   # window over: counting restarts
    assert _rows()[src].failures == 1


def test_concurrent_failures_are_all_counted(client):
    src, cfg = "198.51.100.11", throttle.ThrottleConfig(max_failures=1000)
    ts = [threading.Thread(target=throttle.record_failure, args=(src, NOW, cfg)) for _ in range(24)]
    [t.start() for t in ts]; [t.join(30) for t in ts]
    assert _rows()[src].failures == 24


def test_storage_is_bounded_by_evicting_the_oldest_unblocked_row_and_never_blocks_other_sources(client):
    cfg = throttle.ThrottleConfig(max_failures=2, max_rows=3)
    for i in range(10):
        throttle.record_failure(f"192.0.2.{i}", NOW + dt.timedelta(seconds=i), cfg)
    rows = _rows()
    assert len(rows) <= cfg.max_rows and "192.0.2.9" in rows and "192.0.2.0" not in rows              # newest kept, oldest evicted
    assert throttle.retry_after("192.0.2.200", NOW) is None                                            # a full table never blocks a source that has no row of its own
    throttle.record_failure("192.0.2.9", NOW + dt.timedelta(seconds=20), cfg)
    assert throttle.retry_after("192.0.2.9", NOW + dt.timedelta(seconds=21)) is not None


def test_a_blocked_row_is_never_evicted_to_make_room(client):
    cfg = throttle.ThrottleConfig(max_failures=1, max_rows=2)
    assert throttle.record_failure("192.0.2.1", NOW, cfg) and throttle.record_failure("192.0.2.2", NOW, cfg)     # both blocked at once
    throttle.record_failure("192.0.2.3", NOW + dt.timedelta(seconds=1), cfg)                                    # table full of blocked rows: nothing to evict
    assert {"192.0.2.1", "192.0.2.2"} <= set(_rows()) and throttle.retry_after("192.0.2.1", NOW) is not None


def test_only_the_failure_that_starts_a_block_reports_it_and_unparsed_peers_are_never_throttled(client):
    cfg = throttle.ThrottleConfig(max_failures=2)
    assert [throttle.record_failure("192.0.2.30", NOW, cfg) for _ in range(5)] == [False, True, False, False, False]
    assert throttle.record_failure(throttle.UNPARSED, NOW, cfg) is False and throttle.retry_after(throttle.UNPARSED, NOW) is None
    assert throttle.UNPARSED not in _rows()


def test_several_forwarding_header_lines_are_all_considered(client):
    assert throttle.source_of("10.0.0.7", "9.9.9.9" + "," + "203.0.113.1", trusted=PROXY) == "203.0.113.1"


def test_a_failure_to_record_does_not_turn_the_401_into_a_500(client, monkeypatch):
    monkeypatch.setattr(throttle, "record_failure", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("table unavailable")))
    assert _from("203.0.113.70").post("/auth/login", json={"username": "nobody", "password": BAD}).status_code == 401


def test_expired_unblocked_rows_are_cleaned_up_in_bounded_batches(client):
    cfg = throttle.ThrottleConfig(max_failures=5, window_minutes=10, cleanup_batch=2)
    for i in range(5):
        throttle.record_failure(f"192.0.2.{50 + i}", NOW, cfg)
    later = NOW + dt.timedelta(hours=1)
    throttle.record_failure("192.0.2.99", later, cfg)                                                    # each failure deletes at most `cleanup_batch` expired rows
    assert len(_rows()) == 5 - 2 + 1
    throttle.record_failure("192.0.2.98", later, cfg); throttle.record_failure("192.0.2.97", later, cfg)
    assert set(_rows()) == {"192.0.2.99", "192.0.2.98", "192.0.2.97"}


# --- the login endpoint --------------------------------------------------------------------------------------------------------------
def test_a_blocked_source_is_refused_before_any_password_hashing_whatever_the_username(client, monkeypatch):
    c, known = _from("203.0.113.20"), _user()
    cfg = throttle.config()
    for _ in range(cfg.max_failures):
        assert c.post("/auth/login", json={"username": "nobody-here", "password": BAD}).status_code == 401
    calls = []
    real = security.verify_password
    monkeypatch.setattr(security, "verify_password", lambda *a, **k: calls.append(1) or real(*a, **k))
    r_unknown = c.post("/auth/login", json={"username": "nobody-here", "password": BAD})
    r_known_right = c.post("/auth/login", json={"username": known, "password": GOOD})                  # even a correct password is refused from a blocked source
    r_known_wrong = c.post("/auth/login", json={"username": known, "password": BAD})
    assert calls == []                                                                                    # no hashing at all for a blocked source
    assert (r_unknown.status_code, r_known_right.status_code, r_known_wrong.status_code) == (429, 429, 429)
    assert r_unknown.json() == r_known_right.json() == r_known_wrong.json() and int(r_unknown.headers["Retry-After"]) > 0   # independent of the account
    assert _from("203.0.113.21").post("/auth/login", json={"username": known, "password": GOOD}).status_code == 200      # another source is unaffected


def test_forged_forwarding_headers_do_not_give_a_source_a_fresh_budget(client):
    c, cfg = _from("203.0.113.30"), throttle.config()
    codes = [c.post("/auth/login", json={"username": "nobody", "password": BAD}, headers={"X-Forwarded-For": f"198.18.0.{i}", "X-Real-IP": f"198.19.0.{i}"}).status_code
             for i in range(cfg.max_failures + 2)]
    assert codes[: cfg.max_failures] == [401] * cfg.max_failures and codes[-1] == 429


def test_accounts_behind_one_shared_address_share_its_budget_and_every_failure_kind_counts(client):
    c, a, b, cfg = _from("203.0.113.40"), _user(), _user(), throttle.config()
    kinds = [("nobody", BAD), (a, BAD), (b, BAD)] * cfg.max_failures
    for name, pw in kinds[: cfg.max_failures]:
        assert c.post("/auth/login", json={"username": name, "password": pw}).status_code == 401
    assert c.post("/auth/login", json={"username": b, "password": GOOD}).status_code == 429


def test_a_successful_login_is_not_counted_and_does_not_reset_the_counter(client):
    c, name = _from("203.0.113.50"), _user()
    c.post("/auth/login", json={"username": name, "password": BAD})
    assert c.post("/auth/login", json={"username": name, "password": GOOD}).status_code == 200
    assert _rows()["203.0.113.50"].failures == 1


def test_failures_survive_the_failed_request_and_the_audit_row_is_written_once_per_block(client):
    c, name, cfg = _from("203.0.113.60"), _user(), throttle.config()
    before = _audit("source_blocked")
    for _ in range(cfg.max_failures):
        c.post("/auth/login", json={"username": name, "password": BAD})
    assert _rows()["203.0.113.60"].failures == cfg.max_failures                                          # counted although every request rolled back
    for _ in range(25):
        assert c.post("/auth/login", json={"username": name, "password": BAD}).status_code == 429
    assert _audit("source_blocked") == before + 1                                                         # refused requests do not each add an audit row


def test_the_account_lockout_still_works_and_is_unchanged(client):
    name = _user()
    for i in range(5):
        assert _from(f"203.0.113.{100 + i}").post("/auth/login", json={"username": name, "password": BAD}).status_code == 401    # five different sources
    assert _from("203.0.113.120").post("/auth/login", json={"username": name, "password": GOOD}).status_code == 401           # account locked: same uniform 401


# --- migration -----------------------------------------------------------------------------------------------------------------------
def _alembic(*args):
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=ROOT, capture_output=True, text=True)


def test_the_migration_upgrades_and_downgrades_cleanly_and_the_runtime_role_can_use_the_table(client, migration_url):
    try:
        assert _alembic("downgrade", "0004").returncode == 0
        with create_engine(migration_url).connect() as c:
            assert c.execute(text("select to_regclass('auth_throttle')")).scalar() is None
        assert _alembic("upgrade", "head").returncode == 0
        with create_engine(migration_url).connect() as c:
            assert c.execute(text("select to_regclass('auth_throttle')")).scalar() is not None
            idx = {r[0] for r in c.execute(text("select indexname from pg_indexes where tablename='auth_throttle'"))}
        assert "ix_auth_throttle_window_start" in idx and "auth_throttle_pkey" in idx
        throttle.record_failure("192.0.2.77", NOW, CFG)                                                  # runtime role may insert, update, delete
    finally:
        assert _alembic("upgrade", "head").returncode == 0
