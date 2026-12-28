"""A successful state change and its audit row commit together or not at all. Real PostgreSQL, synthetic data.

The audit failure is a genuine database error: the injected audit row carries an `action` longer than the column, so the INSERT is
rejected by PostgreSQL. Independent audit records (denials, failed logins) are unaffected and are checked separately."""
import datetime as dt
import uuid

import pytest
from sqlalchemy import delete, func, select

from pharmacortex.api import audit, db
from pharmacortex.api import models as m

MUTATIONS = {"recommendations.generate", "recommendation.review", "model.register", "model.promote", "model.rollback"}
CFG = {"schema": "pharmacortex.router/v1", "horizon_days": 7, "routes": {}, "fallback": {"method": "ma28", "z_lo": -1.2, "z_hi": 1.2},
       "fingerprint": "audit-atomicity", "metrics": {}}


def _reject_insert(session):
    session.add(m.AuditLog(username="test", action="x" * 200))


@pytest.fixture
def failing_audit(monkeypatch):
    """Make the audit INSERT of the five state-changing actions fail in PostgreSQL, whether the code stages it in the business
    transaction (`audit.add`) or writes it afterwards in its own (`audit.record`)."""
    record, add = audit.record, getattr(audit, "add", None)

    def bad_record(username, action, *a, **k):
        if action in MUTATIONS:
            with db.session() as s:
                _reject_insert(s); s.commit()
        return record(username, action, *a, **k)

    monkeypatch.setattr(audit, "record", bad_record)
    if add is not None:
        def bad_add(session, username, action, *a, **k):
            if action in MUTATIONS:
                return _reject_insert(session)
            return add(session, username, action, *a, **k)
        monkeypatch.setattr(audit, "add", bad_add)


def _audit_count(action: str, entity_id: str | None = None, outcome: str | None = None) -> int:
    with db.session() as s:
        stmt = select(func.count()).select_from(m.AuditLog).where(m.AuditLog.action == action)
        if entity_id is not None:
            stmt = stmt.where(m.AuditLog.entity_id == entity_id)
        if outcome is not None:
            stmt = stmt.where(m.AuditLog.outcome == outcome)
        return s.scalar(stmt) or 0


def _recommendation() -> int:
    with db.session() as s:
        # One day earlier than any other pre-1990 row, so the one-recommendation-per-series-per-day constraint cannot be hit by chance.
        first = s.scalar(select(func.min(m.Recommendation.as_of)).where(m.Recommendation.as_of < dt.date(1990, 1, 1))) or dt.date(1990, 1, 1)
        rec = m.Recommendation(as_of=first - dt.timedelta(days=1), location_id=s.scalar(select(m.Location.location_id).limit(1)),
                               med_id=s.scalar(select(m.Medication.med_id).limit(1)), advised_qty=5, rationale={})
        s.add(rec); s.commit()
        return rec.id


def _family(statuses: list[str]) -> tuple[str, list[int]]:
    name = f"audit_{uuid.uuid4().hex[:8]}"
    with db.session() as s:
        rows = [m.ModelVersion(name=name, version=i + 1, status=st, fingerprint=f"f{i}", config={}, metrics={}, provenance={}, created_by="test") for i, st in enumerate(statuses)]
        s.add_all(rows); s.commit()
        return name, [r.id for r in rows]


def _statuses(name: str) -> dict[int, str]:
    with db.session() as s:
        return {r.id: r.status for r in s.scalars(select(m.ModelVersion).where(m.ModelVersion.name == name))}


def _review(client, tokens, rid, who="ana"):
    return client.post(f"/recommendations/{rid}/review", headers=tokens[who], json={"decision": "accepted", "note": "atomic audit drill"})


def test_review_and_its_audit_row_commit_together(client, tokens):
    rid = _recommendation()
    r = _review(client, tokens, rid)
    assert r.status_code == 200
    with db.session() as s:
        assert s.get(m.Recommendation, rid).status == "accepted"
    assert _audit_count("recommendation.review", str(rid), "ok") == 1


def test_review_is_not_committed_when_its_audit_row_cannot_be_written(client, tokens, failing_audit, monkeypatch):
    rid = _recommendation()
    assert _review(client, tokens, rid).status_code == 500
    with db.session() as s:
        assert s.get(m.Recommendation, rid).status == "pending"
    assert _audit_count("recommendation.review", str(rid)) == 0
    monkeypatch.undo()
    assert _review(client, tokens, rid).status_code == 200      # the row lock and session were released; the same request now succeeds
    assert _audit_count("recommendation.review", str(rid), "ok") == 1


def test_a_second_review_adds_no_second_success_audit_row(client, tokens):
    rid = _recommendation()
    assert _review(client, tokens, rid).status_code == 200
    assert _review(client, tokens, rid).status_code == 409
    assert _audit_count("recommendation.review", str(rid)) == 1


def test_forbidden_review_is_still_audited_independently(client, tokens):
    rid = _recommendation()
    before = _audit_count("forbidden", outcome="denied")
    assert _review(client, tokens, rid, who="vera").status_code == 403
    assert _audit_count("forbidden", outcome="denied") == before + 1
    with db.session() as s:
        assert s.get(m.Recommendation, rid).status == "pending"


def _recommendations_for_snapshot() -> int:
    from pharmacortex.api import services
    d = services.STATE.snap.as_of.date()
    with db.session() as s:
        return s.scalar(select(func.count()).select_from(m.Recommendation).where(m.Recommendation.as_of == d)) or 0


def _clear_snapshot_recommendations() -> None:
    from pharmacortex.api import services
    with db.session() as s:
        s.execute(delete(m.Recommendation).where(m.Recommendation.as_of == services.STATE.snap.as_of.date())); s.commit()


def test_generate_is_not_committed_when_its_audit_row_cannot_be_written(client, tokens, failing_audit, monkeypatch):
    client.get("/overview", headers=tokens["vera"])
    _clear_snapshot_recommendations()
    assert client.post("/recommendations/generate", headers=tokens["ana"]).status_code == 500
    assert _recommendations_for_snapshot() == 0
    monkeypatch.undo()
    before = _audit_count("recommendations.generate")
    r = client.post("/recommendations/generate", headers=tokens["ana"])
    assert r.status_code == 200 and r.json()["created"] > 0 and _recommendations_for_snapshot() == r.json()["created"]
    assert _audit_count("recommendations.generate") == before + 1


def test_registration_is_not_committed_when_its_audit_row_cannot_be_written(client, tokens, failing_audit, monkeypatch):
    def count():
        with db.session() as s:
            return s.scalar(select(func.count()).select_from(m.ModelVersion).where(m.ModelVersion.name == "forecast_router")) or 0
    before = count()
    assert client.post("/models", headers=tokens["adam"], json={"config": CFG}).status_code == 500
    assert count() == before
    monkeypatch.undo()
    r = client.post("/models", headers=tokens["adam"], json={"config": CFG})
    assert r.status_code == 200 and count() == before + 1
    assert _audit_count("model.register", str(r.json()["id"]), "ok") == 1


def test_promotion_is_not_committed_when_its_audit_row_cannot_be_written(client, tokens, failing_audit, monkeypatch):
    name, (cand, act) = _family(["candidate", "active"])
    body = {"note": "atomic audit promotion", "override_gate": True}
    assert client.post(f"/models/{cand}/promote", headers=tokens["adam"], json=body).status_code == 500
    assert _statuses(name) == {cand: "candidate", act: "active"}
    monkeypatch.undo()
    assert client.post(f"/models/{cand}/promote", headers=tokens["adam"], json=body).status_code == 200
    assert _statuses(name) == {cand: "active", act: "retired"}
    assert _audit_count("model.promote", str(cand), "ok") == 1


def test_a_denied_promotion_keeps_its_independent_audit_row_and_changes_nothing(client, tokens):
    name, (cand, act) = _family(["candidate", "active"])
    r = client.post(f"/models/{cand}/promote", headers=tokens["adam"], json={"note": "gate must refuse this one"})
    assert r.status_code == 422
    assert _statuses(name) == {cand: "candidate", act: "active"}
    assert _audit_count("model.promote", str(cand), "denied") == 1


def test_rollback_is_not_committed_when_its_audit_row_cannot_be_written(client, tokens, failing_audit, monkeypatch):
    name, (old, cur) = _family(["retired", "active"])
    assert client.post(f"/models/{old}/rollback", headers=tokens["adam"]).status_code == 500
    assert _statuses(name) == {old: "retired", cur: "active"}
    monkeypatch.undo()
    assert client.post(f"/models/{old}/rollback", headers=tokens["adam"]).status_code == 200
    assert _statuses(name) == {old: "active", cur: "retired"}
    assert _audit_count("model.rollback", str(old), "ok") == 1
