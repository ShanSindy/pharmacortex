"""Outcome replay of the replenishment recommendation: exact simulator arithmetic, determinism, no leakage of future demand.
Synthetic data only; deterministic and fast (no database, no model)."""
import dataclasses

import pandas as pd
import pytest

from pharmacortex import reco_eval
from pharmacortex.synth import generate

AS_OFS = [pd.Timestamp("2025-01-01") + pd.Timedelta(days=d) for d in (200, 240)]


@pytest.fixture(scope="module")
def ds():
    return generate(seed=5, n_meds=4, days=300, slow_movers=1)


def test_simulate_matches_a_hand_computed_case():
    # stock 10; demand 4/day; 5 units arrive at the start of day 3: sold 4,4,4,3 -> 1 unmet, 0 left
    r = reco_eval.simulate(10, {3: 5}, [4, 4, 4, 4])
    assert r == {"demand": 16, "unmet": 1, "ending_stock": 0}


def test_simulate_ignores_arrivals_outside_the_horizon_and_keeps_surplus():
    assert reco_eval.simulate(0, {9: 100}, [1, 1, 1]) == {"demand": 3, "unmet": 3, "ending_stock": 0}
    assert reco_eval.simulate(50, {1: 10}, [5, 5]) == {"demand": 10, "unmet": 0, "ending_stock": 50}


def test_replay_is_deterministic_and_well_formed(ds):
    a, b = reco_eval.evaluate(ds, AS_OFS), reco_eval.evaluate(ds, AS_OFS)
    assert a == b and a["n_cases"] > 0
    for name in reco_eval.POLICIES:
        p = a["policies"][name]
        assert 0.0 <= p["fill_rate"] <= 1.0 and 0.0 <= p["stockout_case_rate"] <= 1.0 and p["mean_units_ordered"] >= 0
    assert a["policies"]["no_order"]["mean_units_ordered"] == 0


def test_ordering_more_can_never_lower_the_fill_rate(ds):
    p = reco_eval.evaluate(ds, AS_OFS)["policies"]
    assert p["recommended"]["fill_rate"] >= p["no_order"]["fill_rate"]
    assert p["naive_cover"]["fill_rate"] >= p["no_order"]["fill_rate"]


def test_what_happens_after_the_decision_never_changes_the_decision(ds):
    """Doubling the demand that follows as_of changes the outcomes but not a single advised quantity."""
    base = reco_eval.evaluate(ds, AS_OFS)
    future = ds.demand.copy()
    late = future.date > AS_OFS[0]
    future.loc[late, ["demanded", "dispensed"]] = future.loc[late, ["demanded", "dispensed"]] * 2
    changed = reco_eval.evaluate(dataclasses.replace(ds, demand=future), AS_OFS[:1])
    first = reco_eval.evaluate(ds, AS_OFS[:1])
    for name in ("recommended", "naive_cover"):
        assert changed["policies"][name]["mean_units_ordered"] == first["policies"][name]["mean_units_ordered"]
    assert changed["policies"]["no_order"]["fill_rate"] != first["policies"]["no_order"]["fill_rate"]
    assert base["n_cases"] >= first["n_cases"]
