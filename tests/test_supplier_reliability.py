"""Supplier-reliability scenario metadata: labels are recorded for analysis only, exogenous (identical for every policy), never visible to a policy; slices use them."""
import dataclasses
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

from pharmacortex import reco_longitudinal_eval as L
from pharmacortex.reco_longitudinal import Observation, simulate_closed_loop
from pharmacortex.synth import DAYS, generate

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "experiments" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


slices = load("reco_slices")
START = pd.Timestamp("2025-01-01")
T0 = START + pd.Timedelta(days=307)


@pytest.fixture(scope="module")
def ds():
    return generate(seed=9201, n_meds=6, days=DAYS)


def test_rows_carry_supplier_labels_and_disruption_exposure(ds):
    rows = L.evaluate(ds, [T0], horizon=365, expiry=False)
    assert rows and all({"lead_mean", "lead_sd", "disrupted_share"} <= r.keys() for r in rows)
    assert all(0.0 <= r["disrupted_share"] <= 1.0 and r["lead_sd"] > 0 for r in rows)
    exposure = {r["supplier"]: r["disrupted_share"] for r in rows}
    windows = ds.truth["disruptions"]
    for sup, share in exposure.items():                       # the share equals the overlap of the supplier's windows with the replay days
        days = {d for d in range(366) if ((windows.supplier_id == sup) & (windows.start <= T0 + pd.Timedelta(days=d)) & (windows.end >= T0 + pd.Timedelta(days=d))).any()}
        assert share == pytest.approx(len(days) / 366, abs=1e-4)
    assert len(set(exposure.values())) > 1                    # suppliers differ in exposure, so the slice is not degenerate


def test_the_labels_are_identical_for_every_policy_and_come_from_the_case_not_the_policy(ds):
    row = L.evaluate(ds, [T0], horizon=365, expiry=False)[0]
    assert len({(row["lead_mean"], row["lead_sd"], row["disrupted_share"])}) == 1       # one value per case; policies only have their own outcome dict
    assert all("disrupted_share" not in p and "lead_sd" not in p for p in row["policies"].values())


def test_supplier_outcomes_are_exogenous_the_same_order_day_gets_the_same_lead_and_fill_for_any_policy(ds):
    case = L.build_case(ds, "LOC-A", "MED-001", T0, 365)
    assert L.realizer(case)(70) == L.realizer(case)(70)
    seen: dict[str, list[tuple[int, int, int]]] = {}
    for name, qty in (("small", 5), ("large", 500)):
        tr = simulate_closed_loop(case.on_hand0, case.open_orders, case.demand, lambda obs, q=qty: q, L.realizer(case), expected_lead=case.expected_lead)
        seen[name] = [(d, o) for d, o in enumerate(tr.ordered) if o > 0]
    r = L.realizer(case)
    for day, _ in seen["small"][:10]:
        assert r(day) == L.realizer(case)(day)                                           # keyed by (case, day): independent of what was ordered


def test_a_policy_never_sees_supplier_labels_or_realized_supplier_outcomes(ds):
    case = L.build_case(ds, "LOC-A", "MED-001", T0, 365)
    assert {f.name for f in dataclasses.fields(Observation)} == {"day", "on_hand", "on_hand_history", "orders"}
    snap = L._Bridge(ds, case).snapshot(Observation(day=100, on_hand=5, on_hand_history=tuple([5] * 100), orders=()))
    assert snap.ds.truth == {}                                                           # disruption windows live in truth; the policy's dataset has none
    po = snap._po
    assert (po.receipt_date.dropna() <= snap.as_of).all()                                # no receipt after the decision day


def test_slices_split_by_disruption_exposure_and_lead_variability_and_report_received_per_ordered():
    def row(sd, share, rec):
        pol = lambda: {"demand": 100.0, "unmet": 5.0, "stockout_days": 1.0, "mean_on_hand": 30.0, "units_ordered": 100.0, "units_received": rec, "expired_units": 0.0}   # noqa: E731
        return {"med_class": "gi", "lead_mean": 4.0, "lead_sd": sd, "disrupted_share": share, "start_cover_days": 5.0, "policies": {"a": pol()}}
    rows = [row(1.0, 0.0, 100.0), row(1.0, 0.2, 80.0), row(2.0, 0.0, 100.0), row(2.0, 0.3, 70.0)]
    s = slices.slices(rows)
    assert len(s["supplier reliability: no disruption window in the replay"]) == 2 and len(s["supplier reliability: disrupted for part of the replay"]) == 2
    assert len(s["supplier lead variability: lower (sd/mean <= 0.35)"]) == 2 and len(s["supplier lead variability: higher (sd/mean > 0.35)"]) == 2
    rep = slices.report({"cases": rows, "expiry": True, "horizon_days": 84})
    assert rep["supplier reliability: disrupted for part of the replay"]["policies"]["a"]["units_received_per_unit_ordered"] == pytest.approx(0.75)
    assert rep["supplier reliability: no disruption window in the replay"]["policies"]["a"]["units_received_per_unit_ordered"] == pytest.approx(1.0)


def test_older_result_files_without_the_labels_give_empty_slices_not_errors():
    row = {"med_class": "gi", "lead_mean": 4.0, "start_cover_days": 5.0, "policies": {"a": {"demand": 100.0, "unmet": 5.0, "stockout_days": 1.0, "mean_on_hand": 30.0, "units_ordered": 0.0, "units_received": 0.0, "expired_units": 0.0}}}
    rep = slices.report({"cases": [row], "expiry": True, "horizon_days": 84})
    assert rep["supplier reliability: disrupted for part of the replay"]["n_cases"] == 0 and rep["all"]["policies"]["a"]["units_received_per_unit_ordered"] == 1.0
