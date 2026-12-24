"""A figure that cannot be computed is reported with its reason. It is never shown as zero, and an item is never dropped from a list in silence."""
import numpy as np
import pandas as pd
import pytest

from pharmacortex.api import services
from pharmacortex.assistant import deterministic_summary
from pharmacortex.risk import Snapshot
from pharmacortex.risk_prob import stockout_probability
from pharmacortex.synth import generate

DS = generate(seed=5, n_meds=3, days=200, slow_movers=0)
KEY = ("LOC-A", "MED-001")
AS_OF = DS.inventory.date.max()


def mine(df):
    return (df.location_id == KEY[0]) & (df.med_id == KEY[1])


def use(monkeypatch, **tables):
    """Serve a copy of the data with some tables replaced."""
    ds = type(DS)(**{**vars(DS), **tables})
    snap = Snapshot(ds, AS_OF)
    W = ds.demand.pivot_table(index="date", columns=["location_id", "med_id"], values="demanded").reindex(pd.date_range(DS.demand.date.min(), AS_OF))

    class State:
        stockout_prob = staticmethod(lambda loc, med: stockout_probability(snap, loc, med))

    State.snap, State.ds, State.W, State.as_of = snap, ds, W, AS_OF
    monkeypatch.setattr(services, "STATE", State)
    return snap


def gap(kind: str) -> dict:
    return {(r["location_id"], r["med_id"]): r for r in services.unassessed(kind)}.get(KEY, {})


def listed_stockout() -> bool:
    return KEY in {(r["location_id"], r["med_id"]) for r in services.stockout_risks(limit=200)}


DEMAND = DS.demand
DAYS_AGO = (AS_OF - DEMAND.date).dt.days
CASES = {
    "missing_data": DEMAND[~mine(DEMAND)],
    "stale_data": DEMAND[~(mine(DEMAND) & (DAYS_AGO < 10))],
    "insufficient_history": DEMAND[~(mine(DEMAND) & (DAYS_AGO >= 10))],
    "incomplete_data": DEMAND[~(mine(DEMAND) & (DAYS_AGO < 28) & (DAYS_AGO % 2 == 1))],
    "not_applicable": DEMAND.assign(demanded=DEMAND.demanded.where(~(mine(DEMAND) & (DAYS_AGO < 28)), 0)),
}


@pytest.mark.parametrize("state", list(CASES))
def test_a_stockout_risk_that_cannot_be_estimated_is_named_not_listed_as_zero(monkeypatch, state):
    use(monkeypatch, demand=CASES[state])
    assert not listed_stockout()
    assert gap("stockout")["state"] == state and gap("stockout")["reason"]


def test_the_fallback_list_does_not_count_an_item_without_recent_demand_as_safe(monkeypatch):
    snap = use(monkeypatch, demand=CASES["not_applicable"])
    assert "1 item(s) unknown" in deterministic_summary(snap, "Show stockout risks at LOC-A")["answer"]


def test_complete_data_is_assessed(monkeypatch):
    use(monkeypatch)
    assert listed_stockout()
    assert services.unassessed("stockout") == services.unassessed("expiry") == services.unassessed("anomaly") == []


def test_stock_without_lot_records_is_not_left_out_of_expiry_risk_in_silence(monkeypatch):
    snap = use(monkeypatch, lots=DS.lots[~mine(DS.lots)])
    assert snap.on_hand(*KEY) > 0
    assert gap("expiry")["state"] == "missing_data"
    assert "1 item(s) unknown" in deterministic_summary(snap, "Show expiry risk at LOC-A")["answer"]


def test_stock_only_partly_covered_by_lot_records_is_incomplete(monkeypatch):
    lots = DS.lots.assign(qty=DS.lots.qty.where(~mine(DS.lots), 1))
    snap = use(monkeypatch, lots=lots)
    assert sum(x["qty"] for x in snap.lots(*KEY)) < snap.on_hand(*KEY)
    assert gap("expiry")["state"] == "incomplete_data"
    assert "1 item(s) unknown" in deterministic_summary(snap, "Show expiry risk at LOC-A")["answer"]


def test_no_stock_and_no_lots_is_a_verified_zero(monkeypatch):
    inv = DS.inventory.assign(on_hand=DS.inventory.on_hand.where(~mine(DS.inventory), 0))
    use(monkeypatch, lots=DS.lots[~mine(DS.lots)], inventory=inv)
    assert gap("expiry") == {}


def test_too_little_history_for_anomalies_is_named(monkeypatch):
    use(monkeypatch, demand=CASES["insufficient_history"])
    assert gap("anomaly")["state"] == "insufficient_history"


def forecast(monkeypatch, demand=DEMAND, value=None):
    use(monkeypatch, demand=demand)
    cfg = {"routes": {}, "fallback": {"method": "m", "z_lo": -1.3, "z_hi": 1.3}, "horizon_days": 7, "fingerprint": "f"}
    monkeypatch.setattr(services, "active_router", lambda session: (cfg, None))
    monkeypatch.setattr(services, "forecast_with", lambda method, W, h: W.tail(1) * 0 + (W.mean().iloc[0] if value is None else value))
    return services.forecast(None, *KEY)


@pytest.mark.parametrize("state", ["missing_data", "stale_data", "insufficient_history", "incomplete_data"])
def test_a_forecast_that_cannot_be_computed_has_no_number(monkeypatch, state):
    r = forecast(monkeypatch, CASES[state])
    assert (r["computed"], r["forecast"], r["interval_80"], r["state"]) == (False, None, None, state)
    assert r["reason"]


def test_a_method_without_a_finite_result_is_not_assessed_not_zero(monkeypatch):
    r = forecast(monkeypatch, value=np.nan)
    assert (r["computed"], r["forecast"], r["state"]) == (False, None, "not_assessed")


def test_a_zero_forecast_from_recorded_zeros_is_still_shown(monkeypatch):
    r = forecast(monkeypatch, DEMAND.assign(demanded=DEMAND.demanded.where(~mine(DEMAND), 0)))
    assert (r["computed"], r["forecast"], r["state"]) == (True, 0.0, "assessed")


def test_the_overview_says_how_much_was_assessed(monkeypatch):
    use(monkeypatch, demand=CASES["stale_data"], lots=DS.lots[~mine(DS.lots)])
    monkeypatch.setattr(services, "review_queue", lambda session: {})
    r = services.overview(None)
    total = len(DS.locations) * 3
    assert r["series"] == total and r["stockout_assessed"] == total - 1 and r["expiry_assessed"] == total - 1
