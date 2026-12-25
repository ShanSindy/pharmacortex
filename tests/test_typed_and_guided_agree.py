"""A typed question and the guided lookup about the same thing must not disagree: the same figure, or neither gives one."""
import pandas as pd
import pytest

from pharmacortex import direct, insights, intent
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate
from pharmacortex.tools import ToolBox


def _snapshots():
    ds = generate(seed=5, n_meds=6, days=300, slow_movers=2)
    day = pd.Timestamp("2025-01-01") + pd.Timedelta(days=250)
    snap = Snapshot(ds, day)
    demand = ds.demand[~((ds.demand.location_id == "LOC-A") & (ds.demand.med_id == "MED-002") & (ds.demand.date > day - pd.Timedelta(days=12)))]
    lots = ds.lots[~((ds.lots.location_id == "LOC-A") & (ds.lots.med_id == "MED-003"))]
    inv = ds.inventory[~((ds.inventory.location_id == "LOC-A") & (ds.inventory.med_id == "MED-004"))]
    gappy = Snapshot(type(ds)(**{**vars(ds), "demand": demand, "lots": lots, "inventory": inv}), day)
    return {"complete": snap, "gappy": gappy}


SNAPSHOTS = _snapshots()


def typed(snap, question, **kw):
    out = direct.answer(intent.parse(question), ToolBox(snap), question, **kw)
    return {(c["entity"]["med_id"], c["metric"]): c["value"] for c in out["claims"]}


def guided(snap, category, loc):
    result = insights.query(snap, category, location_id=loc)
    return result, {row["med_id"]: row for table in result["tables"] for row in table["rows"]}


def forecast_of(loc, med):
    return {"forecast": 4.25, "interval_80": [3.0, 6.0], "method": "served", "source_id": f"forecast:{loc}:{med}", "as_of": "2025-09-08", "computed": True}


@pytest.mark.parametrize("name", sorted(SNAPSHOTS))
def test_days_of_cover_and_stock_agree(name):
    snap = SNAPSHOTS[name]
    for loc in ("LOC-A", "LOC-C"):
        _, rows = guided(snap, "inventory", loc)
        for med in snap._catalog.index:
            stock = typed(snap, f"How much {med} is on hand at {loc}?").get((med, "on_hand"))
            assert stock is None or stock == rows[med]["on_hand"], (name, loc, med)
            cover = typed(snap, f"days of cover for {med} at {loc}").get((med, "days_of_cover"))
            shown = rows.get(med, {}).get("days_of_cover")
            assert (cover is None) == (shown is None), (name, loc, med, cover, shown)
            assert cover is None or cover == pytest.approx(shown, abs=0.05), (name, loc, med)


@pytest.mark.parametrize("name", sorted(SNAPSHOTS))
def test_stockout_probability_and_expiry_agree(name):
    snap = SNAPSHOTS[name]
    for loc in ("LOC-A", "LOC-C"):
        _, chance = guided(snap, "stockout", loc)
        expiry = insights.query(snap, "expiry", location_id=loc)
        unknown = {u["id"] for u in expiry["completeness"]["unknown"]}
        units = {r["med_id"]: r["expiring_units"] for r in expiry["tables"][0]["rows"]}
        for med in snap._catalog.index:
            got = typed(snap, f"stockout probability for {med} at {loc}").get((med, "stockout_probability"))
            assert (got is None) == (med not in chance), (name, loc, med, got)
            expiring = typed(snap, f"expiry risk for {med} at {loc}").get((med, "expiring_units_30d"))
            assert (expiring is None) == (med in unknown), (name, loc, med, expiring)
            assert expiring is None or med not in units or expiring == units[med], (name, loc, med)


@pytest.mark.parametrize("name", sorted(SNAPSHOTS))
def test_a_typed_forecast_is_the_served_forecast_the_guided_lookup_shows(name):
    snap = SNAPSHOTS[name]
    shown = insights.query(snap, "forecast", location_id="LOC-A", forecast=forecast_of)
    unknown = {u["id"] for u in shown["completeness"]["unknown"]}
    for med in snap._catalog.index:
        question = f"demand forecast for {med} at LOC-A"
        out = direct.answer(intent.parse(question), ToolBox(snap), question, forecast=forecast_of)
        if med in unknown:
            assert out["status"] == "cannot_answer" and out["claims"] == [], (name, med)
        else:
            assert out["status"] == "answered" and "4.25 units per day" in out["answer"] and "3.0 to 6.0" in out["answer"], (name, med, out["answer"])
            assert out["sources"] == [f"forecast:LOC-A:{med}"]


def test_the_endpoint_gives_the_served_forecast(client, tokens):
    h = tokens["vera"]
    served = client.get("/forecast/LOC-A/MED-001", headers=h).json()
    out = client.post("/assistant/ask", json={"question": "demand forecast for MED-001 at LOC-A"}, headers=h).json()
    assert out["status"] == "answered" and f"forecast {served['forecast']} units per day" in out["answer"] and out["sources"] == [served["source_id"]]
