"""Data-readiness checks on synthetic fixtures: unknown is never zero, recorded zeros stay zeros, thresholds are configurable and validated."""
import dataclasses

import pandas as pd
import pytest

from pharmacortex import reco_readiness as RR
from pharmacortex.recommend import recommend
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate

AS_OF = pd.Timestamp("2025-01-01") + pd.Timedelta(days=300)
LOC, MED = "LOC-A", "MED-001"


@pytest.fixture(scope="module")
def ds():
    return generate(seed=11, n_meds=4, days=400, slow_movers=1)


def snap(ds, **frames):
    return Snapshot(dataclasses.replace(ds, **frames) if frames else ds, AS_OF)


def status(report, name):
    return next(c["status"] for c in report["checks"] if c["check"] == name)


def detail(report, name):
    return next(c["detail"] for c in report["checks"] if c["check"] == name)


def pair(df):
    return (df.location_id == LOC) & (df.med_id == MED)


def test_a_complete_recent_series_has_no_blocking_check_and_always_needs_human_review(ds):
    r = RR.assess(snap(ds), LOC, MED)
    assert r["state"] in ("ready", "ready_with_warnings") and r["requires_human_review"] is True
    assert status(r, "inventory_observation") == "ok" and status(r, "demand_history") == "ok"


def test_a_missing_inventory_observation_is_blocking_not_zero(ds):
    r = RR.assess(snap(ds, inventory=ds.inventory[~pair(ds.inventory)]), LOC, MED)
    assert status(r, "inventory_observation") == "blocking" and r["state"] == "not_ready" and "not zero" in next(c["effect"] for c in r["checks"] if c["check"] == "inventory_observation")


def test_a_stale_inventory_observation_is_blocking_and_the_limit_is_configurable(ds):
    inv = ds.inventory[~(pair(ds.inventory) & (ds.inventory.date > AS_OF - pd.Timedelta(days=5)))]
    s = snap(ds, inventory=inv)
    assert status(RR.assess(s, LOC, MED), "inventory_observation") == "blocking"
    assert status(RR.assess(s, LOC, MED, RR.ReadinessConfig(max_inventory_age_days=7)), "inventory_observation") == "ok"


def test_no_demand_history_is_blocking_and_short_history_is_a_warning(ds):
    none = RR.assess(snap(ds, demand=ds.demand[~pair(ds.demand)]), LOC, MED)
    assert status(none, "demand_history") == "blocking" and "not zero" in next(c["effect"] for c in none["checks"] if c["check"] == "demand_history")
    short = ds.demand[~(pair(ds.demand) & (ds.demand.date <= AS_OF - pd.Timedelta(days=10)))]
    assert status(RR.assess(snap(ds, demand=short), LOC, MED), "demand_history") == "warning"


def test_missing_days_are_not_treated_as_zero_demand_and_recorded_zeros_are_not_missing(ds):
    window = ds.demand[pair(ds.demand) & (ds.demand.date <= AS_OF) & (ds.demand.date > AS_OF - pd.Timedelta(days=28))]
    drop = window.index[:8]
    gaps = RR.assess(snap(ds, demand=ds.demand.drop(drop)), LOC, MED)
    assert status(gaps, "demand_history") == "warning" and "not treated as zero" in detail(gaps, "demand_history")
    zeros = ds.demand.copy(); zeros.loc[window.index[:6], "demanded"] = 0
    z = RR.assess(snap(ds, demand=zeros), LOC, MED)
    assert status(z, "demand_history") == "ok" and "6 recorded as zero" in detail(z, "demand_history")


def test_stockout_censoring_is_flagged_when_many_window_days_had_no_stock(ds):
    inv = ds.inventory.copy()
    idx = inv[pair(inv) & (inv.date <= AS_OF) & (inv.date > AS_OF - pd.Timedelta(days=12))].index
    inv.loc[idx, "on_hand"] = 0
    r = RR.assess(snap(ds, inventory=inv), LOC, MED)
    assert status(r, "stockout_censoring") == "warning" and "understates" in next(c["effect"] for c in r["checks"] if c["check"] == "stockout_censoring")


def test_too_few_supplier_receipts_is_a_warning(ds):
    po = ds.purchase_orders.copy()
    sup = ds.catalog.set_index("med_id").loc[MED, "supplier_id"]
    po.loc[po.supplier_id == sup, "receipt_date"] = pd.NaT
    assert status(RR.assess(snap(ds, purchase_orders=po), LOC, MED), "supplier_lead_time") == "warning"


def test_overdue_and_invalid_open_orders(ds):
    row = {"po_id": "X1", "location_id": LOC, "med_id": MED, "supplier_id": ds.catalog.set_index("med_id").loc[MED, "supplier_id"],
           "order_date": AS_OF - pd.Timedelta(days=60), "expected_date": AS_OF - pd.Timedelta(days=40), "receipt_date": pd.NaT, "qty_ordered": 50, "qty_received": 0}
    overdue = pd.concat([ds.purchase_orders, pd.DataFrame([row])], ignore_index=True)
    assert status(RR.assess(snap(ds, purchase_orders=overdue), LOC, MED), "outstanding_orders") == "warning"
    bad = pd.concat([ds.purchase_orders, pd.DataFrame([{**row, "po_id": "X2", "qty_ordered": -5, "expected_date": AS_OF}])], ignore_index=True)
    r = RR.assess(snap(ds, purchase_orders=bad), LOC, MED)
    assert status(r, "outstanding_orders") == "blocking" and r["state"] == "not_ready"


def test_missing_expiry_information_is_a_warning_not_assumed_safe(ds):
    r = RR.assess(snap(ds, lots=ds.lots[~pair(ds.lots)]), LOC, MED)
    assert status(r, "expiry_information") == "warning" and "cannot be assessed" in next(c["effect"] for c in r["checks"] if c["check"] == "expiry_information")


def test_an_item_with_no_demand_in_the_window_has_unknown_variability(ds):
    dem = ds.demand.copy(); dem.loc[pair(dem) & (dem.date <= AS_OF) & (dem.date > AS_OF - pd.Timedelta(days=28)), "demanded"] = 0
    assert status(RR.assess(snap(ds, demand=dem), LOC, MED), "forecast_uncertainty") == "unknown"


@pytest.mark.parametrize("kw", [{"min_history_days": -1}, {"max_missing_fraction": 1.5}, {"max_censored_fraction": float("nan")}, {"max_inventory_age_days": float("inf")},
                                {"min_history_days": 40}, {"overdue_order_days": True}])
def test_invalid_configuration_is_rejected(ds, kw):
    with pytest.raises(ValueError):
        RR.assess(snap(ds), LOC, MED, RR.ReadinessConfig(**kw))


def test_the_report_does_not_change_the_recommendation(ds):
    s = snap(ds)
    before = recommend(s, LOC, MED)
    RR.assess(s, LOC, MED)
    assert recommend(s, LOC, MED) == before
