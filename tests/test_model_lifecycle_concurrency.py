"""Concurrent promote / rollback against real PostgreSQL. Invariant: at most one `active` version per model name.

Interleaving is forced without sleeps: a blocker session holds the row locks of one model family, the requests are started in
threads, and the test proceeds once PostgreSQL reports every request waiting on a lock (or all of them already finished, which is
what happens when the endpoints take no lock and the race is therefore open). Each family uses its own name, so other tests'
`forecast_router` versions are untouched."""
import threading
import time
import uuid

import pytest
from sqlalchemy import select, text

from pharmacortex.api import db
from pharmacortex.api import models as m

NOTE = {"note": "concurrency test promotion note"}


def _family(statuses: list[str]) -> tuple[str, list[int]]:
    name = f"race_{uuid.uuid4().hex[:8]}"
    with db.session() as s:
        rows = [m.ModelVersion(name=name, version=i + 1, status=st, fingerprint=f"f{i}", config={}, metrics={}, provenance={}, created_by="test")
                for i, st in enumerate(statuses)]
        s.add_all(rows); s.commit()
        return name, [r.id for r in rows]


def _statuses(name: str) -> dict[int, str]:
    with db.session() as s:
        return {r.id: r.status for r in s.scalars(select(m.ModelVersion).where(m.ModelVersion.name == name))}


def _waiting() -> int:
    with db.session() as s:
        return s.execute(text("select count(*) from pg_stat_activity where wait_event_type = 'Lock' and datname = current_database()")).scalar() or 0


def _race(name: str, calls: list) -> list:
    """Run each callable in its own thread while a blocker holds the family's row locks; release once all are waiting or done."""
    blocker = db.session()
    out: list = [None] * len(calls)
    threads = [threading.Thread(target=lambda i=i, c=c: out.__setitem__(i, c())) for i, c in enumerate(calls)]
    try:
        blocker.execute(select(m.ModelVersion.id).where(m.ModelVersion.name == name).order_by(m.ModelVersion.id).with_for_update()).all()
        for t in threads:
            t.start()
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and _waiting() < len(calls) and any(t.is_alive() for t in threads):
            time.sleep(0.02)
    finally:
        blocker.rollback(); blocker.close()
    for t in threads:
        t.join(30)
    assert not any(t.is_alive() for t in threads), "request did not finish after the lock was released"
    return out


def _promote(client, tokens, mid: int):
    return lambda: client.post(f"/models/{mid}/promote", headers=tokens["adam"], json={**NOTE, "override_gate": True})


def _rollback(client, tokens, mid: int):
    return lambda: client.post(f"/models/{mid}/rollback", headers=tokens["adam"])


def _audit_ids(client, tokens, action: str) -> list[str]:
    items = client.get("/audit?limit=200", headers=tokens["adam"]).json()["items"]
    return [a["entity_id"] for a in items if a["action"] == action and a["outcome"] == "ok"]


def test_two_simultaneous_promotions_leave_exactly_one_active(client, tokens):
    name, (a, b) = _family(["candidate", "candidate"])
    ra, rb = _race(name, [_promote(client, tokens, a), _promote(client, tokens, b)])
    assert ra.status_code == rb.status_code == 200
    st = _statuses(name)
    assert sorted(st.values()) == ["active", "retired"], st
    assert {str(a), str(b)} <= set(_audit_ids(client, tokens, "model.promote"))


def test_promotion_racing_a_rollback_leaves_exactly_one_active(client, tokens):
    name, (old, cur, cand) = _family(["retired", "active", "candidate"])
    r1, r2 = _race(name, [_rollback(client, tokens, old), _promote(client, tokens, cand)])
    assert r1.status_code == r2.status_code == 200
    st = _statuses(name)
    assert list(st.values()).count("active") == 1, st


def test_two_simultaneous_rollbacks_leave_exactly_one_active(client, tokens):
    name, (r1, r2, cur) = _family(["retired", "retired", "active"])
    a, b = _race(name, [_rollback(client, tokens, r1), _rollback(client, tokens, r2)])
    assert a.status_code == b.status_code == 200
    st = _statuses(name)
    assert list(st.values()).count("active") == 1, st
    assert {str(r1), str(r2)} <= set(_audit_ids(client, tokens, "model.rollback"))


def test_other_model_names_are_not_serialized_behind_a_locked_family(client, tokens):
    locked, _ = _family(["active"])
    other, (cand,) = _family(["candidate"])
    blocker = db.session()
    try:
        blocker.execute(select(m.ModelVersion.id).where(m.ModelVersion.name == locked).with_for_update()).all()
        res: dict = {}
        t = threading.Thread(target=lambda: res.update(r=_promote(client, tokens, cand)()))
        t.start(); t.join(15)
        assert not t.is_alive(), "promotion of an unrelated model name waited on another family's lock"
    finally:
        blocker.rollback(); blocker.close()
    assert res["r"].status_code == 200 and _statuses(other)[cand] == "active"


def test_a_rejected_request_changes_nothing_and_releases_the_lock(client, tokens):
    name, (a, b) = _family(["active", "candidate"])
    assert _rollback(client, tokens, a)().status_code == 409       # not retired
    denied = client.post(f"/models/{b}/promote", headers=tokens["adam"], json=NOTE)   # empty metrics: the gate fails
    assert denied.status_code == 422
    assert _statuses(name) == {a: "active", b: "candidate"}
    assert _promote(client, tokens, b)().status_code == 200        # the family lock was released: a later operation proceeds
    assert _statuses(name) == {a: "retired", b: "active"}


@pytest.mark.parametrize("path", ["promote", "rollback"])
def test_unknown_model_ids_still_return_clean_errors(client, tokens, path):
    body = {"json": {**NOTE}} if path == "promote" else {}
    r = client.post(f"/models/999999/{path}", headers=tokens["adam"], **body)
    assert r.status_code == (404 if path == "promote" else 409)
