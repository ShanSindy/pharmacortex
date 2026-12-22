"""Readiness evidence stored with a recommendation: created together with it, never recomputed for old rows, never treated as 'ready' when absent, report-only."""
import copy
import dataclasses
import datetime as dt

import pandas as pd
import pytest
from sqlalchemy import delete, select

from pharmacortex import reco_readiness as RR
from pharmacortex.recommend import recommend
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate

AS_OF = pd.Timestamp("2025-01-01") + pd.Timedelta(days=300)
LOC, MED = "LOC-A", "MED-001"
NOW = dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.UTC)


@pytest.fixture(scope="module")
def ds():
    return generate(seed=11, n_meds=4, days=400, slow_movers=1)


def snap(ds, **frames):
    return Snapshot(dataclasses.replace(ds, **frames) if frames else ds, AS_OF)


def pair(df):
    return (df.location_id == LOC) & (df.med_id == MED)


def st(view, name):
    return next(c["status"] for c in view["checks"] if c["check"] == name)


# ---- the snapshot ------------------------------------------------------------------------------------------------------------------------------------------
def test_complete_data_is_ready_or_ready_with_warnings_and_carries_version_time_and_thresholds(ds):
    s = RR.snapshot(snap(ds), LOC, MED, now=NOW)
    assert s["status"] == "assessed" and s["state"] in ("ready", "ready_with_warnings")
    assert s["schema_version"] == RR.SNAPSHOT_VERSION and s["readiness_version"] == RR.READINESS_VERSION
    assert s["assessed_at"] == "2026-01-02T03:04:05+00:00" and s["as_of"] == str(AS_OF.date())
    assert s["thresholds"]["min_history_days"] == RR.ReadinessConfig().min_history_days
    assert s["report_only"] is True and s["requires_human_review"] is True and s["assumptions"]
    assert s["checks"] == RR.assess(snap(ds), LOC, MED)["checks"]          # the existing calculation, not a second one


def test_missing_inventory_is_not_ready_and_listed_as_a_limitation_not_as_zero(ds):
    s = RR.snapshot(snap(ds, inventory=ds.inventory[~pair(ds.inventory)]), LOC, MED, now=NOW)
    assert s["state"] == "not_ready" and any(c["check"] == "inventory_observation" and c["status"] == "blocking" for c in s["limitations"])


def test_insufficient_history_and_stale_inputs_are_recorded(ds):
    short = ds.demand[~(pair(ds.demand) & (ds.demand.date <= AS_OF - pd.Timedelta(days=10)))]
    stale = ds.inventory[~(pair(ds.inventory) & (ds.inventory.date > AS_OF - pd.Timedelta(days=5)))]
    s = RR.snapshot(snap(ds, demand=short, inventory=stale), LOC, MED, now=NOW)
    names = {c["check"]: c["status"] for c in s["limitations"]}
    assert names["demand_history"] == "warning" and names["inventory_observation"] == "blocking" and s["state"] == "not_ready"


def test_genuine_zero_demand_stays_a_recorded_zero_not_a_missing_input(ds):
    zero = ds.demand.copy()
    w = pair(zero) & (zero.date > AS_OF - pd.Timedelta(days=28))
    zero.loc[w, ["demanded", "dispensed"]] = 0
    h = next(c for c in RR.snapshot(snap(ds, demand=zero), LOC, MED, now=NOW)["checks"] if c["check"] == "demand_history")
    assert h["status"] == "ok" and "recorded as zero demand" in h["detail"] and "not missing" in h["detail"]


def test_a_failing_assessment_is_stored_as_not_assessed_and_does_not_raise(ds, monkeypatch, caplog):
    monkeypatch.setattr(RR, "assess", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    s = RR.snapshot(snap(ds), LOC, MED, now=NOW)
    assert s["status"] == "not_assessed" and "RuntimeError" in s["reason"] and "boom" not in s["reason"] and "state" not in s
    assert RR.read_snapshot({"readiness": s})["status"] == "not_assessed" and "readiness assessment failed" in caplog.text


def test_the_snapshot_never_changes_the_advised_quantity(ds):
    before = recommend(snap(ds), LOC, MED)
    RR.snapshot(snap(ds), LOC, MED)
    assert recommend(snap(ds), LOC, MED) == before


# ---- reading it back ---------------------------------------------------------------------------------------------------------------------------------------
def test_a_stored_snapshot_round_trips_through_the_view(ds):
    s = RR.snapshot(snap(ds), LOC, MED, now=NOW)
    v = RR.read_snapshot({"readiness": s})
    assert v["status"] == "assessed" and v["state"] == s["state"] and v["checks"] == s["checks"] and v["assessed_at"] == s["assessed_at"]


@pytest.mark.parametrize("rationale", [{}, {"explanation": {}}, None, "x", []])
def test_a_historical_recommendation_has_no_evidence_and_is_not_ready(rationale):
    v = RR.read_snapshot(rationale)
    assert v["status"] == "no_evidence" and "state" not in v and "not assumed to be ready" in v["detail"]


def test_unsupported_and_malformed_snapshots_are_reported_not_trusted(ds):
    good = RR.snapshot(snap(ds), LOC, MED, now=NOW)
    assert RR.read_snapshot({"readiness": {**good, "schema_version": 2}})["status"] == "unsupported_version"
    assert RR.read_snapshot({"readiness": {**good, "schema_version": True}})["status"] == "unsupported_version"
    assert RR.read_snapshot({"readiness": {k: v for k, v in good.items() if k != "schema_version"}})["status"] == "unsupported_version"
    bad_state = {**good, "state": "excellent"}
    bad_check = {**good, "checks": [{"check": "x", "status": "fine", "detail": "d", "effect": "e"}]}
    no_checks = {**good, "checks": []}
    for bad in (bad_state, bad_check, no_checks, "text", 5, None):
        assert RR.read_snapshot({"readiness": bad})["status"] == "malformed", bad
    extra = copy.deepcopy(good); extra["checks"][0]["secret"] = "x"
    assert "secret" not in RR.read_snapshot({"readiness": extra})["checks"][0]          # only the known fields are passed on


# ---- persistence and API -----------------------------------------------------------------------------------------------------------------------------------

def test_generated_recommendations_store_the_snapshot_in_the_same_row_and_the_api_serialises_it(client, tokens):
    assert client.post("/recommendations/generate", headers=tokens["ana"]).status_code == 200
    items = client.get("/recommendations", headers=tokens["vera"]).json()["items"]
    mine = [i for i in items if "explanation" in i["rationale"]]
    assert mine, "no generated recommendation to inspect"
    for i in mine:
        assert i["rationale"]["readiness"]["status"] == "assessed" and i["readiness"]["status"] == "assessed"
        assert i["readiness"]["state"] in ("ready", "ready_with_warnings", "not_ready") and i["readiness"]["checks"]
        assert i["readiness"]["requires_human_review"] is True
        assert i["created_at"] and i["created_at"].startswith("20")                 # when the recommendation was created, for the review list
        assert i["advised_qty"] == i["rationale"]["advised_qty"]               # readiness does not alter the quantity


def test_historical_malformed_and_future_rows_are_readable_through_the_api(client, tokens):
    from pharmacortex.api import db
    from pharmacortex.api import models as m
    with db.session() as s:
        loc, med = s.scalar(select(m.Location.location_id).limit(1)), s.scalar(select(m.Medication.med_id).limit(1))
        rows = [m.Recommendation(as_of=dt.date(1999, 1, d), location_id=loc, med_id=med, advised_qty=5, rationale=r) for d, r in
                enumerate([{"advised_qty": 5}, {"readiness": "junk"}, {"readiness": {"schema_version": 99}}, {"readiness": None}], start=1)]
        s.add_all(rows); s.commit(); ids = [r.id for r in rows]
    got = {i["id"]: i for i in client.get("/recommendations", headers=tokens["vera"]).json()["items"]}
    assert [got[i]["readiness"]["status"] for i in ids] == ["no_evidence", "malformed", "unsupported_version", "malformed"]
    assert all("state" not in got[i]["readiness"] for i in ids)


def test_the_readiness_field_needs_the_same_authorization_as_the_list(client):
    assert client.get("/recommendations").status_code == 401


def test_a_failed_commit_leaves_neither_the_recommendation_nor_its_readiness(client, tokens, monkeypatch):
    from pharmacortex.api import audit, db, services
    from pharmacortex.api import models as m
    ensure = client.post("/recommendations/generate", headers=tokens["ana"])
    assert ensure.status_code == 200
    as_of = services.STATE.snap.as_of.date()
    with db.session() as s:
        s.execute(delete(m.Recommendation).where(m.Recommendation.as_of == as_of)); s.commit()
    monkeypatch.setattr(audit, "add", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("audit down")))
    assert client.post("/recommendations/generate", headers=tokens["ana"]).status_code == 500
    with db.session() as s:
        assert s.scalar(select(m.Recommendation.id).where(m.Recommendation.as_of == as_of).limit(1)) is None
    monkeypatch.undo()
    assert client.post("/recommendations/generate", headers=tokens["ana"]).json()["created"] > 0
    with db.session() as s:
        rows = list(s.scalars(select(m.Recommendation).where(m.Recommendation.as_of == as_of)))
    assert rows and all(r.rationale["readiness"]["status"] == "assessed" for r in rows)


def test_a_readiness_failure_does_not_stop_generation_and_is_visible(client, tokens, monkeypatch):
    from pharmacortex.api import db, services
    from pharmacortex.api import models as m
    as_of = services.STATE.snap.as_of.date()
    with db.session() as s:
        s.execute(delete(m.Recommendation).where(m.Recommendation.as_of == as_of)); s.commit()
    monkeypatch.setattr(RR, "assess", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert client.post("/recommendations/generate", headers=tokens["ana"]).json()["created"] > 0
    monkeypatch.undo()
    with db.session() as s:
        rows = list(s.scalars(select(m.Recommendation).where(m.Recommendation.as_of == as_of)))
    assert rows and all(r.rationale["readiness"]["status"] == "not_assessed" for r in rows) and all(r.advised_qty > 0 for r in rows)


@pytest.mark.parametrize("bad", [
    {"state": ["x"], "checks": [{"check": "a", "status": "ok", "detail": "d", "effect": "e"}]},
    {"state": "ready", "checks": [{"check": "a", "status": ["ok"], "detail": "d", "effect": "e"}]},
    {"state": "ready", "checks": [{"check": "a", "status": {"k": 1}, "detail": "d", "effect": "e"}]},
    {"state": {"k": 1}, "checks": [{}]}, {"state": "ready", "checks": "text"}, {"state": "ready", "checks": [None]},
])
def test_unhashable_or_wrongly_typed_fields_are_malformed_not_an_error(bad):
    assert RR.read_snapshot({"readiness": {"schema_version": 1, "status": "assessed", **bad}})["status"] == "malformed"


@pytest.mark.parametrize("assumptions", [5, "text", {"a": 1}, None, [1, None, "kept"]])
def test_odd_assumptions_never_raise(assumptions):
    good = {"schema_version": 1, "status": "assessed", "state": "ready", "checks": [{"check": "a", "status": "ok", "detail": "d", "effect": "e"}], "assumptions": assumptions}
    v = RR.read_snapshot({"readiness": good})
    assert v["status"] == "assessed" and all(isinstance(a, str) for a in v["assumptions"])


@pytest.mark.parametrize("schema_version", [[1], {"a": 1}, None, "1", 1.0])
def test_odd_schema_versions_never_raise(schema_version):
    assert RR.read_snapshot({"readiness": {"schema_version": schema_version, "status": "assessed"}})["status"] in ("unsupported_version", "malformed")
