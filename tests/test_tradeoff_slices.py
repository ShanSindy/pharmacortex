"""Non-dominated sets, slice reporting and the service_z sweep option."""
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from pharmacortex import reco_eval, reco_stats
from pharmacortex.recommend import SERVICE_Z, recommend
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate

spec = importlib.util.spec_from_file_location("reco_slices_script", Path(__file__).resolve().parents[1] / "experiments" / "reco_slices.py")
slices_script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(slices_script)
DIR = {"fill": True, "stock": False}


def test_a_dominated_configuration_is_excluded_and_trade_offs_are_kept():
    pts = {"a": {"fill": 0.9, "stock": 50}, "b": {"fill": 0.95, "stock": 80}, "c": {"fill": 0.9, "stock": 70}, "d": {"fill": 0.99, "stock": 120}}
    assert set(reco_stats.non_dominated(pts, DIR)) == {"a", "b", "d"}                 # c is beaten by a (same fill, less stock); a, b, d trade service for stock


def test_identical_configurations_do_not_eliminate_each_other():
    pts = {"x": {"fill": 0.9, "stock": 50}, "y": {"fill": 0.9, "stock": 50}}
    assert set(reco_stats.non_dominated(pts, DIR)) == {"x", "y"}
    assert reco_stats.non_dominated({"only": {"fill": 0.1, "stock": 9}}, DIR) == ["only"]


def case(med_class, lead, cover, unmet_a, stock_a, unmet_b, stock_b):
    pol = lambda unmet, stock: {"demand": 100.0, "unmet": unmet, "stockout_days": 1.0, "mean_on_hand": stock, "expired_units": 0.0}   # noqa: E731
    return {"seed": 1, "loc": "L", "med": "M", "med_class": med_class, "lead_mean": lead, "start_cover_days": cover, "policies": {"a": pol(unmet_a, stock_a), "b": pol(unmet_b, stock_b)}}


def test_slices_split_by_demand_type_lead_time_and_starting_cover_and_report_each():
    rows = [case("specialty", 2.0, 3.0, 10, 40, 5, 70), case("specialty", 6.0, 20.0, 12, 40, 6, 70), case("antibiotic", 2.0, 5.0, 4, 40, 3, 70), case("antibiotic", 4.5, 30.0, 4, 40, 3, 70)]
    s = slices_script.slices(rows)
    assert [len(s[k]) for k in ("all", "demand: stable classes", "demand: bursty (specialty)", "supplier lead: short (<=3 d)", "supplier lead: long (>3 d)")] == [4, 2, 2, 2, 2]
    assert sum(len(v) for k, v in s.items() if k.startswith("start cover")) == 4
    rep = slices_script.report({"cases": rows, "expiry": True, "horizon_days": 84})
    assert rep["demand: bursty (specialty)"]["policies"]["a"]["fill_rate"] == pytest.approx(1 - 22 / 200)
    assert set(rep["all"]["non_dominated"]) == {"a", "b"}                           # a holds less stock, b fills more


def test_the_default_service_z_leaves_advice_unchanged_and_larger_z_never_orders_less():
    snap = Snapshot(generate(seed=5, n_meds=4, days=300, slow_movers=1), pd.Timestamp("2025-01-01") + pd.Timedelta(days=250))
    snap._inv = snap._inv.assign(on_hand=0)
    assert recommend(snap, "LOC-A", "MED-001") == recommend(snap, "LOC-A", "MED-001", service_z=SERVICE_Z)
    qty = [recommend(snap, "LOC-A", "MED-001", service_z=z)["advised_qty"] for z in (0.0, 0.84, 1.28, 1.64, 2.05)]
    assert qty == sorted(qty) and recommend(snap, "LOC-A", "MED-001", service_z=0.84)["inputs"]["service_z"] == 0.84
    for bad in (-0.1, 4.5):
        with pytest.raises(ValueError):
            recommend(snap, "LOC-A", "MED-001", service_z=bad)


def test_sweep_candidates_are_registered_for_both_triggers_and_never_in_the_default_comparison():
    for trigger in ("lead_only", "review_aware"):
        assert all(f"{trigger}_z{z}" in reco_eval.CANDIDATES for z in reco_eval.Z_SWEEP)
    assert set(reco_eval.POLICIES) == {"no_order", "naive_cover", "recommended"}
