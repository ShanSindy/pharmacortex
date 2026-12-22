"""Overview: the pending review queue grouped by stored readiness evidence, and outstanding orders, both reusing deterministic data already in the app."""
import datetime as dt

from sqlalchemy import select

from pharmacortex.api import db, services
from pharmacortex.api import models as m


def test_queue_counts_match_the_pending_list_and_never_count_missing_evidence_as_ready(client, tokens):
    assert client.post("/recommendations/generate", headers=tokens["ana"]).status_code == 200
    with db.session() as s:
        loc, med = s.scalar(select(m.Location.location_id).limit(1)), s.scalar(select(m.Medication.med_id).limit(1))
        s.add_all([m.Recommendation(as_of=dt.date(1998, 1, d), location_id=loc, med_id=med, advised_qty=3, rationale=r) for d, r in
                   enumerate([{}, {"readiness": "junk"}, {"readiness": {"schema_version": 1, "status": "not_assessed", "reason": "x"}}], start=1)])
        s.commit()
    ov = client.get("/overview", headers=tokens["vera"]).json()
    q = ov["review_queue"]
    listed = client.get("/recommendations?status=pending", headers=tokens["vera"]).json()["items"]
    assert q["pending"] == len(listed) and sum(q["by_readiness"].values()) == q["pending"] and q["truncated"] is False
    want = {}
    for i in listed:
        r = i["readiness"]
        k = r["state"] if r["status"] == "assessed" else {"not_assessed": "not_assessed", "no_evidence": "no_evidence"}.get(r["status"], "unreadable")
        want[k] = want.get(k, 0) + 1
    assert {k: v for k, v in q["by_readiness"].items() if v} == want
    assert q["by_readiness"]["no_evidence"] >= 1 and q["by_readiness"]["unreadable"] >= 1 and q["by_readiness"]["not_assessed"] >= 1


def test_outstanding_orders_match_the_snapshot(client, tokens):
    o = client.get("/overview", headers=tokens["vera"]).json()["outstanding_orders"]
    po = services.STATE.snap._po
    open_ = po[po.receipt_date.isna()]
    assert o["open_orders"] == len(open_) and o["open_units"] == int(open_.qty_ordered.sum()) and o["overdue_orders"] <= o["open_orders"]


def test_overview_still_requires_authentication(client):
    assert client.get("/overview").status_code == 401


def test_the_queue_is_capped_and_says_so(client, tokens, monkeypatch):
    monkeypatch.setattr(services, "QUEUE_SCAN_LIMIT", 1)
    client.post("/recommendations/generate", headers=tokens["ana"])
    q = client.get("/overview", headers=tokens["vera"]).json()["review_queue"]
    assert q["pending"] == 1 and q["truncated"] is True
