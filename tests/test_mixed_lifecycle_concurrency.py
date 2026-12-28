"""Mixed concurrent lifecycle traffic against real PostgreSQL: registrations, promotions, rollbacks and recommendation reviews at once.

Interleaving is forced without sleeps and without asserting a particular success/conflict split (that depends on lock order). A blocker
session holds the row locks of one model family, every request is started in its own thread, and the test proceeds when PostgreSQL
reports that all promote/rollback requests are waiting on a lock. Before the blocker is released the independent requests (registrations
of another model name, reviews of different recommendations) must already have finished: a lock on one family must not stall them.

Asserted invariants hold whatever order the requests are served in: no 5xx, at most one active version per name, distinct versions,
exactly one success audit row per successful mutation, exactly one successful review per recommendation, and no lock left behind.

What this adds over the focused tests: the family lock, the registration lock and the review row lock are exercised together, and a lock on one
family is shown not to stall other work. Removing the family lock from promote makes it fail. The review row lock is discriminated by the
dedicated race test in test_api.py (these review threads are not forced to overlap), so here reviews are an invariant check only."""
import datetime as dt
import threading
import time
import uuid

from sqlalchemy import func, select, text

from pharmacortex.api import db
from pharmacortex.api import models as m

NOTE = {"note": "mixed concurrency regression"}
CFG = {"schema": "pharmacortex.router/v1", "horizon_days": 7, "routes": {}, "fallback": {"method": "ma28", "z_lo": -1.2, "z_hi": 1.2},
       "fingerprint": "mixed-race", "metrics": {}}
N_REVIEWS, DUPLICATE_REVIEWS = 3, 2


def _waiting() -> int:
    with db.session() as s:
        return s.execute(text("select count(*) from pg_stat_activity where wait_event_type = 'Lock' and datname = current_database()")).scalar() or 0


def _family(statuses: list[str]) -> tuple[str, list[int]]:
    name = f"mixed_{uuid.uuid4().hex[:8]}"
    with db.session() as s:
        rows = [m.ModelVersion(name=name, version=i + 1, status=st, fingerprint=f"f{i}", config={}, metrics={}, provenance={}, created_by="test")
                for i, st in enumerate(statuses)]
        s.add_all(rows); s.commit()
        return name, [r.id for r in rows]


def _recommendations(n: int) -> list[int]:
    with db.session() as s:
        loc, med = s.scalar(select(m.Location.location_id).limit(1)), s.scalar(select(m.Medication.med_id).limit(1))
        # Distinct days in a range no other test writes to (they use 1998 and later), so the one-recommendation-per-series-per-day constraint cannot be hit by chance.
        first = s.scalar(select(func.min(m.Recommendation.as_of)).where(m.Recommendation.as_of < dt.date(1990, 1, 1))) or dt.date(1990, 1, 1)
        rows = [m.Recommendation(as_of=first - dt.timedelta(days=i + 1), location_id=loc, med_id=med, advised_qty=3, rationale={})
                for i in range(n)]
        s.add_all(rows); s.commit()
        return [r.id for r in rows]


def _audit(action: str, ids: list[str], outcome: str = "ok") -> dict[str, int]:
    with db.session() as s:
        rows = s.execute(select(m.AuditLog.entity_id, func.count()).where(m.AuditLog.action == action, m.AuditLog.outcome == outcome,
                                                                          m.AuditLog.entity_id.in_(ids)).group_by(m.AuditLog.entity_id)).all()
    return dict(rows)


def test_mixed_lifecycle_traffic_keeps_every_invariant(client, tokens):
    name, (v1, v2, v3, v4) = _family(["active", "retired", "candidate", "retired"])
    recs = _recommendations(N_REVIEWS)
    with db.session() as s:
        reg_before = set(s.scalars(select(m.ModelVersion.version).where(m.ModelVersion.name == "forecast_router")))

    adam, ana = tokens["adam"], tokens["ana"]
    family_calls = [   # all four contend for the same family and all are valid in some serial order
        lambda: client.post(f"/models/{v3}/promote", headers=adam, json={**NOTE, "override_gate": True}),
        lambda: client.post(f"/models/{v4}/promote", headers=adam, json={**NOTE, "override_gate": True}),
        lambda: client.post(f"/models/{v2}/rollback", headers=adam),
        lambda: client.post(f"/models/{v4}/rollback", headers=adam),
    ]
    independent = [lambda: client.post("/models", headers=adam, json={"config": CFG}) for _ in range(3)]
    for rid in recs:
        independent += [lambda rid=rid: client.post(f"/recommendations/{rid}/review", headers=ana, json={"decision": "accepted", "note": "mixed drill"})
                        for _ in range(DUPLICATE_REVIEWS)]

    results: dict[str, object] = {}
    def runner(key, call):
        results[key] = call()
    fam_threads = [threading.Thread(target=runner, args=(f"f{i}", c)) for i, c in enumerate(family_calls)]
    ind_threads = [threading.Thread(target=runner, args=(f"i{i}", c)) for i, c in enumerate(independent)]

    blocker = db.session()
    try:
        blocker.execute(select(m.ModelVersion.id).where(m.ModelVersion.name == name).order_by(m.ModelVersion.id).with_for_update()).all()
        for t in fam_threads + ind_threads:
            t.start()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and any(t.is_alive() for t in ind_threads):
            time.sleep(0.02)
        assert not any(t.is_alive() for t in ind_threads), "independent requests were stalled by a lock on another model family"
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and _waiting() < len(family_calls) and any(t.is_alive() for t in fam_threads):
            time.sleep(0.02)
        assert any(t.is_alive() for t in fam_threads), "the family requests were not actually blocked behind the lock"
    finally:
        blocker.rollback(); blocker.close()
    for t in fam_threads + ind_threads:
        t.join(30)
    assert not any(t.is_alive() for t in fam_threads + ind_threads), "a request did not finish after the lock was released"

    codes = {k: r.status_code for k, r in results.items()}
    assert len(codes) == len(family_calls) + len(independent)
    assert all(c in (200, 409) for c in codes.values()), codes            # clean success or clean conflict; never a 5xx

    with db.session() as s:   # model invariants
        fam = {r.id: r.status for r in s.scalars(select(m.ModelVersion).where(m.ModelVersion.name == name))}
        regs = [r for r in s.scalars(select(m.ModelVersion).where(m.ModelVersion.name == "forecast_router")) if r.version not in reg_before]
    assert sorted(fam) == sorted([v1, v2, v3, v4]) and list(fam.values()).count("active") <= 1, fam
    assert all(codes[f"i{i}"] == 200 for i in range(3)), codes             # registrations never conflict
    assert len({r.version for r in regs}) == len(regs) == 3

    ok_fam = [(k, r) for k, r in results.items() if k.startswith("f") and r.status_code == 200]
    promoted = [str(i) for i, k in ((v3, "f0"), (v4, "f1")) if codes[k] == 200]
    rolled = [str(i) for i, k in ((v2, "f2"), (v4, "f3")) if codes[k] == 200]
    assert ok_fam, "at least one lifecycle request is valid in any serial order"
    assert sum(_audit("model.promote", promoted).values()) == len(promoted) and sum(_audit("model.rollback", rolled).values()) == len(rolled)
    assert set(_audit("model.register", [str(r.id) for r in regs]).values()) == {1} and len(_audit("model.register", [str(r.id) for r in regs])) == 3

    review_codes = [codes[f"i{3 + j}"] for j in range(N_REVIEWS * DUPLICATE_REVIEWS)]
    for k in range(N_REVIEWS):
        pair = review_codes[k * DUPLICATE_REVIEWS:(k + 1) * DUPLICATE_REVIEWS]
        assert sorted(pair) == [200, 409], pair                             # exactly one reviewer wins, the other sees "already reviewed"
    assert _audit("recommendation.review", [str(r) for r in recs]) == {str(r): 1 for r in recs}

    assert _waiting() == 0                                                  # nothing left blocked
    r = client.post(f"/models/{v3}/promote", headers=adam, json={**NOTE, "override_gate": True})   # the family lock was released: a fresh request completes
    assert r.status_code == 200
