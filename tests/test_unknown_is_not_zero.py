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


# ---- found in independent review ----------------------------------------------------------------------------------------------------------------------
def expiring(extra_expired: bool = True):
    """Lots that will plainly expire unused, plus one unit that already has."""
    latest = DS.lots[DS.lots.date == DS.lots.date.max()]
    rows = [{"date": AS_OF, "location_id": KEY[0], "med_id": KEY[1], "qty": 5000, "expiry": AS_OF + pd.Timedelta(days=5)}]
    if extra_expired:
        rows.append({**rows[0], "qty": 1, "expiry": AS_OF - pd.Timedelta(days=1)})
    return pd.concat([latest[~mine(latest)], pd.DataFrame(rows).reindex(columns=latest.columns)], ignore_index=True)


@pytest.mark.parametrize("demand", [DEMAND, CASES["incomplete_data"]], ids=["expired-lot", "patchy-demand"])
def test_an_expiry_risk_that_cannot_be_quantified_is_still_flagged(monkeypatch, demand):
    snap = use(monkeypatch, lots=expiring(), demand=demand)
    assert gap("expiry")["check_first"] is True
    assert f"{KEY[1]} at {KEY[0]}" in deterministic_summary(snap, "Show expiry risk at LOC-A")["answer"]
    monkeypatch.setattr(services, "review_queue", lambda session: {})
    assert services.overview(None)["expiry_check_first"] == 1


def test_a_partial_expiry_figure_keeps_its_caveat_in_the_fallback_answer(monkeypatch):
    lots = expiring(extra_expired=False)
    inv = DS.inventory.assign(on_hand=DS.inventory.on_hand.where(~mine(DS.inventory), 9000))
    snap = use(monkeypatch, lots=lots, inventory=inv)
    assert next(r for r in services.expiry_risks("LOC-A") if r["med"] == KEY[1])["partial"] is True
    assert "no lot record" in deterministic_summary(snap, "Show expiry risk at LOC-A")["answer"]


def test_anomalies_are_not_none_when_recent_days_are_missing(monkeypatch):
    days_ago = (AS_OF - DEMAND.date).dt.days
    use(monkeypatch, demand=DEMAND[~(mine(DEMAND) & (days_ago > 0) & (days_ago < 14))])
    assert gap("anomaly")["state"] == "incomplete_data"
    monkeypatch.setattr(services, "review_queue", lambda session: {})
    r = services.overview(None)
    assert r["anomaly_assessed"] == r["series"] - 1


def test_a_cut_off_ranking_says_how_many_were_ranked(monkeypatch):
    use(monkeypatch)
    assert services.ranked_count("stockout") == len(DS.locations) * 3
    assert services.ranked_count("stockout", "LOC-A") == 3


def test_one_loaded_snapshot_never_receives_another_ones_gaps(monkeypatch):
    old = use(monkeypatch, demand=CASES["missing_data"])
    real, swapped = services.claims.stockout_gap, []

    def refresh_midway(snap, loc, med):
        if not swapped:
            swapped.append(use(monkeypatch))          # a reload arrives while the old snapshot is still being assessed
            services.unassessed("expiry")             # and another request is served from the new one
        assert snap is old or swapped[0] is snap
        return real(snap, loc, med)

    monkeypatch.setattr(services.claims, "stockout_gap", refresh_midway)
    services.unassessed("stockout")
    assert services.unassessed("stockout") == []


def test_an_unknown_location_is_refused_not_answered_as_clean(client, tokens):
    for path in ("/risks/stockout", "/risks/expiry", "/anomalies"):
        assert client.get(path, params={"location": "LOC-Z"}, headers=tokens["vera"]).status_code == 404


def with_spike(days_back: int, drop):
    days_ago = (AS_OF - DEMAND.date).dt.days
    d = DEMAND.assign(demanded=DEMAND.demanded.where(~(mine(DEMAND) & (days_ago == days_back)), 900))
    return d[~(mine(d) & drop(days_ago))]


def test_an_old_anomaly_is_not_reported_as_recent(monkeypatch):
    use(monkeypatch, demand=with_spike(20, lambda ago: (ago > 0) & (ago < 14)))
    assert all(r["med_id"] != KEY[1] or r["location_id"] != KEY[0] for r in services.anomalies())
    assert gap("anomaly")["state"] == "incomplete_data"


def test_a_recent_anomaly_is_listed_even_when_later_days_are_missing(monkeypatch):
    use(monkeypatch, demand=with_spike(6, lambda ago: ago < 4))
    assert any((r["location_id"], r["med_id"]) == KEY for r in services.anomalies())
    assert gap("anomaly") == {}


def test_a_forecast_with_no_demand_records_at_all_is_missing_data(monkeypatch):
    use(monkeypatch, demand=DEMAND.iloc[0:0])
    del services.STATE.W
    monkeypatch.setattr(services, "active_router", lambda session: ({"routes": {}, "fallback": {"method": "m", "z_lo": -1, "z_hi": 1}, "horizon_days": 7, "fingerprint": "f"}, None))
    r = services.forecast(None, *KEY)
    assert (r["computed"], r["forecast"], r["state"]) == (False, None, "missing_data")


@pytest.mark.parametrize("age", [9, 65])
def test_an_old_lot_snapshot_is_stale_not_free_of_risk(monkeypatch, age):
    latest = DS.lots[DS.lots.date == DS.lots.date.max()]
    use(monkeypatch, lots=latest.assign(date=AS_OF - pd.Timedelta(days=age), expiry=AS_OF + pd.Timedelta(days=300)))
    assert gap("expiry")["state"] == "stale_data" and f"{age} days old" in gap("expiry")["reason"]


def test_an_anomaly_found_in_patchy_demand_is_marked_partial(monkeypatch):
    patchy = DEMAND[~(mine(DEMAND) & (DAYS_AGO < 14) & (DAYS_AGO != 3))].copy()
    patchy.loc[mine(patchy) & (patchy.date == AS_OF - pd.Timedelta(days=3)), ["demanded", "dispensed"]] = 500
    use(monkeypatch, demand=patchy)
    assert next(r for r in services.anomalies() if (r["location_id"], r["med_id"]) == KEY)["partial"]


def test_lots_that_did_not_cover_the_stock_when_counted_stay_incomplete(monkeypatch):
    day = AS_OF - pd.Timedelta(days=3)
    lots = DS.lots[DS.lots.date == DS.lots.date.max()].assign(date=day, expiry=AS_OF + pd.Timedelta(days=300))
    inventory = DS.inventory.copy()
    inventory.loc[mine(inventory) & (inventory.date == day), "on_hand"] = int(lots[mine(lots)].qty.sum()) + 50
    inventory.loc[mine(inventory) & (inventory.date == AS_OF), "on_hand"] = 1
    use(monkeypatch, lots=lots, inventory=inventory)
    assert gap("expiry")["state"] == "incomplete_data"


def test_lots_without_an_inventory_record_cannot_show_that_nothing_is_expiring(monkeypatch):
    lots = DS.lots[DS.lots.date == DS.lots.date.max()].assign(expiry=AS_OF + pd.Timedelta(days=300))
    use(monkeypatch, lots=lots, inventory=DS.inventory[~(mine(DS.inventory) & (DS.inventory.date == AS_OF))])
    assert gap("expiry")["state"] == "missing_data"
