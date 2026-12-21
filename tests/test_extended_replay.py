"""The extended (365-day) replay scenario: configuration validity, the standard scenario kept for reproducibility, per-case analysis
metadata, and inventory/expiry conservation over many replenishment cycles."""
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from pharmacortex import reco_longitudinal_eval as L
from pharmacortex.reco_eval import POLICIES
from pharmacortex.reco_longitudinal import Observation
from pharmacortex.synth import DAYS, generate

spec = importlib.util.spec_from_file_location("reco_longitudinal_script", Path(__file__).resolve().parents[1] / "experiments" / "reco_longitudinal.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)
START = pd.Timestamp("2025-01-01")


def test_the_standard_scenario_is_unchanged_so_earlier_results_stay_reproducible():
    assert script.SCENARIOS["standard"] == {"start_days": (419, 538), "horizon": 84}


@pytest.mark.parametrize("name", ["standard", "extended"])
def test_scenarios_start_on_lot_snapshot_days_and_fit_inside_the_dataset(name):
    sc = script.SCENARIOS[name]
    assert all(d % 7 == 6 for d in sc["start_days"]) and all(d + sc["horizon"] < DAYS for d in sc["start_days"])
    assert all(d >= 90 for d in sc["start_days"])                      # months of history exist before the replay (warm-up for the forecast and lead-time estimates)


def test_the_extended_scenario_spans_many_replenishment_cycles():
    assert script.SCENARIOS["extended"]["horizon"] >= 52 * L.REVIEW_DAYS


@pytest.fixture(scope="module")
def ds():
    return generate(seed=9221, n_meds=4)


def test_rows_carry_analysis_metadata_that_policies_never_receive(ds):
    t0 = START + pd.Timedelta(days=307)
    rows = L.evaluate(ds, [t0], horizon=56, pairs=[("LOC-A", "MED-001"), ("LOC-B", "MED-002")], expiry=True)
    assert len(rows) == 2
    for r in rows:
        assert r["med_class"] and r["lead_mean"] > 0 and 0 <= r["start_cover_days"] <= 999.0 and r["supplier"].startswith("SUP-")
    assert not {"med_class", "lead_mean", "start_cover_days", "supplier"} & set(Observation.__dataclass_fields__)


def test_conservation_and_expiry_accounting_hold_over_a_year_for_every_policy(ds):
    t0 = START + pd.Timedelta(days=307)
    case = L.build_case(ds, "LOC-A", "MED-001", t0, 365)
    assert case is not None and case.lots_known
    for name, policy in POLICIES.items():
        o = L.run_case(ds, case, policy, expiry=True)
        sold = o["demand"] - o["unmet"]
        assert case.on_hand0 + o["units_received"] == pytest.approx(sold + o["expired_units"] + o["ending_on_hand"]), name
        assert o["expired_units"] >= 0 and o["ending_on_hand"] >= 0 and 0.0 <= o["fill_rate"] <= 1.0
    ordering = L.run_case(ds, case, POLICIES["naive_cover"], expiry=True)
    assert ordering["n_orders"] >= 10                                       # a year of weekly decisions really replenishes repeatedly


def test_an_ordering_policy_can_expire_stock_over_a_year_when_nothing_is_ordering_it_cannot(ds):
    t0 = START + pd.Timedelta(days=307)
    case = L.build_case(ds, "LOC-A", "MED-001", t0, 365)
    assert case is not None
    none = L.run_case(ds, case, POLICIES["no_order"], expiry=True)
    # with no ordering, every unit that expires was on the shelf (or already in transit) at the start
    assert none["expired_units"] <= case.on_hand0 + sum(o.qty_received for o in case.open_orders)


def test_a_late_decision_sees_demand_up_to_the_decision_day_not_a_frozen_early_cut():
    """Regression: the history a policy sees was cut at 84 days whatever the horizon, so decisions after day ~85 of a longer replay forecast from stale demand."""
    ds = generate(seed=3, n_meds=2, days=DAYS)
    t0 = START + pd.Timedelta(days=307)
    case = L.build_case(ds, "LOC-A", "MED-001", t0, 365)
    bridge = L._Bridge(ds, case)
    day = 200
    obs = Observation(day=day, on_hand=10, on_hand_history=tuple([10] * day), orders=())
    snap = bridge.snapshot(obs)
    assert snap._demand.date.max() == t0 + pd.Timedelta(days=day)       # up to the decision day, nothing later
    early = bridge.snapshot(Observation(day=30, on_hand=10, on_hand_history=tuple([10] * 30), orders=()))
    assert early._demand.date.max() == t0 + pd.Timedelta(days=30)
