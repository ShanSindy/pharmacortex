"""Structured recommendation explanations: built from the actual calculation, consistent with the advised quantity, never silently experimental."""
import pandas as pd
import pytest

from pharmacortex import reco_explain as X
from pharmacortex import recommend as R
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate

START = pd.Timestamp("2025-01-01")


@pytest.fixture(scope="module")
def ds():
    return generate(seed=11, n_meds=6, days=400, slow_movers=1)


def snap_at(ds, off):
    return Snapshot(ds, START + pd.Timedelta(days=off))


def pairs(ds, off=300, trigger="lead_only"):
    s = snap_at(ds, off)
    return [(s, loc, med) for loc in ds.locations.location_id[:2] for med in s._catalog.index]


def by_name(items):
    return {i["name"]: i for i in items}


def test_every_explanation_matches_its_recommendation_and_policy(ds):
    seen = {"order": 0, "no_order": 0}
    for trigger in ("lead_only", "review_aware"):
        for s, loc, med in pairs(ds, trigger=trigger):
            out = X.explain(s, loc, med, trigger=trigger)
            rec, ex = out["recommendation"], out["explanation"]
            assert rec == R.recommend(s, loc, med, trigger=trigger)                # same numbers as the plain recommendation
            assert ex["recommendation"]["advised_quantity"] == rec["advised_qty"]
            assert ex["policy"]["trigger"] == trigger and ex["policy"]["experimental"] is (trigger == "review_aware")
            assert ex["recommendation"]["requires_human_review"] is True and ex["recommendation"]["advisory_only"] is True
            seen["order" if rec["advised_qty"] else "no_order"] += 1
            d, f = by_name(ex["derived_calculations"]), by_name(ex["observed_facts"])
            assert f["inventory_on_hand"]["value"] == rec["inputs"]["on_hand"] and f["open_orders_quantity"]["value"] == rec["inputs"]["open_orders_qty"]
            assert d["inventory_position"]["value"] == f["inventory_on_hand"]["value"] + f["open_orders_quantity"]["value"]
            assert d["target_inventory"]["value"] == pytest.approx(rec["order_up_to"], abs=0.06)
            assert d["target_inventory"]["value"] == pytest.approx(d["expected_demand_over_horizon"]["value"] + d["safety_stock"]["value"], abs=0.02)
            assert d["cover_horizon"]["value"] == pytest.approx(f["supplier_lead_time_p90"]["value"] + f["review_interval"]["value"])
    assert seen["order"] > 0 and seen["no_order"] > 0                                 # both outcomes are exercised


def test_quantity_steps_reproduce_the_advised_quantity_including_rounding_and_cap(ds):
    capped = rounded = 0
    for s, loc, med in pairs(ds):
        for trigger in ("lead_only", "review_aware"):
            ex = X.explain(s, loc, med, trigger=trigger)["explanation"]["recommendation"]
            qty = ex["advised_quantity"]
            if qty == 0:
                assert ex["action"] == "no_order" and ex["trigger"] == "none" and "No order" in ex["why"]
                continue
            steps = {st["step"]: st for st in ex["quantity_steps"]}
            shortfall, cap = steps["shortfall"]["value"], steps["shelf_life_cap"]["value"]
            assert min(shortfall, cap) - 0.01 <= qty < min(shortfall, cap) + 1.0      # ceiling of the smaller of shortfall and cap (shown to 2 decimals)
            assert steps["shelf_life_cap"]["applied"] is (shortfall > cap)
            assert steps["rounded_up_to_whole_units"]["value"] == qty
            capped += steps["shelf_life_cap"]["applied"]; rounded += 1
    assert rounded > 0


def test_the_trigger_reason_follows_the_calculation(ds):
    for s, loc, med in pairs(ds):
        for trigger in ("lead_only", "review_aware"):
            c = R.compute(s, loc, med, trigger=trigger)
            ex = X.explain_calc(c)["recommendation"]
            if c["qty"] == 0:
                assert ex["trigger"] == "none"
            elif c["triggered_by_risk"]:
                assert ex["trigger"] == "stockout_probability"
            else:
                assert ex["trigger"] == "reorder_point" and c["position"] < c["reorder_point"]


def test_the_review_aware_reorder_point_includes_the_review_interval(ds):
    s, loc, med = pairs(ds)[0]
    lead = by_name(X.explain(s, loc, med, "lead_only")["explanation"]["derived_calculations"])["reorder_point"]
    aware = by_name(X.explain(s, loc, med, "review_aware")["explanation"]["derived_calculations"])["reorder_point"]
    assert aware["value"] > lead["value"] and "review interval" in aware["source"] and "review interval" not in lead["source"]


def test_open_orders_count_toward_position_and_can_remove_the_need_to_order(ds):
    s = snap_at(ds, 300)
    loc, med = next((l, m) for _, l, m in pairs(ds) if R.recommend(s, l, m)["advised_qty"] > 0)
    base = R.compute(s, loc, med)
    s2 = snap_at(ds, 300)
    s2.pipeline = lambda l, m: [{"po_id": "P", "qty_ordered": int(base["target"]) + 50, "expected_date": "2025-12-01"}]      # type: ignore[method-assign]
    out = X.explain(s2, loc, med)
    f = by_name(out["explanation"]["observed_facts"])
    assert f["open_orders_quantity"]["value"] == int(base["target"]) + 50
    assert out["explanation"]["recommendation"]["action"] == "no_order" or out["recommendation"]["advised_qty"] < base["qty"]


def test_different_lead_times_change_the_horizon_and_the_explanation(ds):
    s, loc, med = pairs(ds)[0]
    fast, slow = X.explain_calc({**R.compute(s, loc, med), "lead_p90": 2.0, "horizon_days": 9.0}), X.explain_calc({**R.compute(s, loc, med), "lead_p90": 12.0, "horizon_days": 19.0})
    assert by_name(fast["derived_calculations"])["cover_horizon"]["value"] == 9.0 and by_name(slow["derived_calculations"])["cover_horizon"]["value"] == 19.0
    assert by_name(slow["observed_facts"])["supplier_lead_time_p90"]["value"] == 12.0


def test_unknown_supplier_lead_time_is_reported_as_missing_information(ds):
    s, loc, med = pairs(ds)[0]
    c = {**R.compute(s, loc, med), "lead_p90_from_history": False, "lead_receipts": 1, "lead_p90": 5.0}
    ex = X.explain_calc(c)
    assert any(m["input"] == "supplier lead time" for m in ex["missing_information"])
    assert "assumed" in by_name(ex["observed_facts"])["supplier_lead_time_p90"]["source"]


def test_short_demand_history_is_missing_information_and_no_history_is_not_zero_demand(ds):
    s, loc, med = pairs(ds)[0]
    c = {**R.compute(s, loc, med), "history_days": 9}
    assert any(m["input"] == "demand history" for m in X.explain_calc(c)["missing_information"])
    early = Snapshot(ds, START - pd.Timedelta(days=30))                       # before any demand was recorded
    out = X.explain(early, loc, med)
    assert out["recommendation"] is None
    rec = out["explanation"]["recommendation"]
    assert rec["advised_quantity"] is None and rec["action"] == "no_recommendation" and rec["requires_human_review"] is True
    assert rec["advised_quantity"] != 0                                       # unknown is not zero


def test_safety_stock_follows_the_service_factor_and_variance(ds):
    s, loc, med = pairs(ds)[0]
    c = R.compute(s, loc, med)
    lo, hi = X.explain_calc({**c, "z": 0.0, "safety_stock": 0.0}), X.explain_calc(c)
    assert by_name(lo["derived_calculations"])["safety_stock"]["value"] == 0.0 < by_name(hi["derived_calculations"])["safety_stock"]["value"]
    assert "z=" in by_name(hi["derived_calculations"])["safety_stock"]["source"]


def test_the_explanation_contains_the_required_sections_and_no_clinical_advice(ds):
    s, loc, med = pairs(ds)[0]
    ex = X.explain(s, loc, med)["explanation"]
    assert {"observed_facts", "derived_calculations", "assumptions", "recommendation", "limitations", "missing_information", "uncertainty", "policy", "version"} <= ex.keys()
    text = str(ex).lower()
    assert "advisory only" in text and "never places an order" in text
    assert not any(w in text for w in ("dose", "dosing", "treat", "prescrib"))
    assert ex["policy"]["experimental"] is False and "default" in ex["policy"]["name"]
