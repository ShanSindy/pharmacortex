"""Concurrent model registration against real PostgreSQL. Two registrations of the same name must both succeed with distinct versions
(serialized by an advisory lock), including the first registration of a name that has no versions yet.

A "registrant in flight" is simulated by a blocker session that holds the registration lock and has an uncommitted new version; the
requests are released only once PostgreSQL reports them waiting on a lock."""
import threading
import time
import uuid

import pytest
from sqlalchemy import func, select, text

from pharmacortex.api import db, repo
from pharmacortex.api import models as m

pytestmark = pytest.mark.usefixtures("client")   # points `db` at the disposable pharmacortex_test database
CFG = {"schema": "pharmacortex.router/v1", "horizon_days": 7, "routes": {}, "fallback": {"method": "ma28", "z_lo": -1.2, "z_hi": 1.2},
       "fingerprint": "registration-race", "metrics": {}}


def _version(name: str, version: int) -> m.ModelVersion:
    return m.ModelVersion(name=name, version=version, status="candidate", fingerprint="f", config={}, metrics={}, provenance={}, created_by="test")


def _waiting() -> int:
    with db.session() as s:
        return s.execute(text("select count(*) from pg_stat_activity where wait_event_type = 'Lock' and datname = current_database()")).scalar() or 0


def _run_against_inflight_registrant(name: str, calls: list) -> list:
    """Blocker: takes the registration lock and inserts the next version without committing. Start the calls, wait until all are
    blocked, then let the blocker commit."""
    blocker = db.session()
    out: list = [None] * len(calls)
    threads = [threading.Thread(target=lambda i=i, c=c: out.__setitem__(i, c())) for i, c in enumerate(calls)]
    try:
        blocker.add(_version(name, repo.next_model_version(blocker, name))); blocker.flush()
        for t in threads:
            t.start()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and _waiting() < len(calls) and any(t.is_alive() for t in threads):
            time.sleep(0.02)
        blocker.commit()
    finally:
        blocker.rollback(); blocker.close()
    for t in threads:
        t.join(30)
    assert not any(t.is_alive() for t in threads), "a registration did not finish after the lock was released"
    return out


def _versions(name: str) -> list[int]:
    with db.session() as s:
        return sorted(s.scalars(select(m.ModelVersion.version).where(m.ModelVersion.name == name)))


def test_two_api_registrations_race_an_inflight_registration_and_all_get_distinct_versions(client, tokens):
    call = lambda: client.post("/models", headers=tokens["adam"], json={"config": CFG})   # noqa: E731
    with db.session() as s:
        before = s.scalar(select(func.max(m.ModelVersion.version)).where(m.ModelVersion.name == "forecast_router")) or 0
    ra, rb = _run_against_inflight_registrant("forecast_router", [call, call])
    assert ra.status_code == rb.status_code == 200, (ra.text, rb.text)
    assert sorted([ra.json()["version"], rb.json()["version"]]) == [before + 2, before + 3]
    assert _versions("forecast_router")[-3:] == [before + 1, before + 2, before + 3]


def test_concurrent_first_registrations_of_an_unseen_name_get_versions_1_and_2():
    name = f"fresh_{uuid.uuid4().hex[:8]}"
    assert _versions(name) == []

    def register():
        with db.session() as s:
            s.add(_version(name, repo.next_model_version(s, name))); s.commit()
            return True
    # no rows exist to lock, so only the advisory lock can serialize these
    blocker = db.session()
    out: list = [None, None]
    threads = [threading.Thread(target=lambda i=i: out.__setitem__(i, register())) for i in range(2)]
    try:
        repo.lock_model_registration(blocker, name)
        for t in threads:
            t.start()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and _waiting() < 2:
            time.sleep(0.02)
        assert _waiting() >= 2, "registrations were not serialized behind the lock"
        blocker.commit()
    finally:
        blocker.rollback(); blocker.close()
    for t in threads:
        t.join(30)
    assert out == [True, True] and _versions(name) == [1, 2]


def test_a_locked_name_does_not_block_registration_of_another_name():
    blocker = db.session()
    done: dict = {}
    try:
        repo.lock_model_registration(blocker, f"held_{uuid.uuid4().hex[:8]}")
        other = f"other_{uuid.uuid4().hex[:8]}"

        def register():
            with db.session() as s:
                s.add(_version(other, repo.next_model_version(s, other))); s.commit(); done["v"] = _versions(other)
        t = threading.Thread(target=register); t.start(); t.join(15)
        assert not t.is_alive(), "registration of an unrelated name waited on another name's lock"
    finally:
        blocker.rollback(); blocker.close()
    assert done["v"] == [1]


def test_an_invalid_config_returns_422_and_does_not_leave_the_lock_held(client, tokens):
    bad = client.post("/models", headers=tokens["adam"], json={"config": {"schema": "pharmacortex.router/v1", "routes": {"x": {"method": "os.system"}}, "fallback": {"method": "ma28"}}})
    assert bad.status_code == 422
    assert client.post("/models", headers=tokens["adam"], json={"config": CFG}).status_code == 200
