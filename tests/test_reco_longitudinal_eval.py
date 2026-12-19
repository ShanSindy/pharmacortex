"""Dataset-level tests of the closed-loop replay: shared starting state, no future data in what a policy reads, reproducibility."""
import dataclasses
import functools

import pandas as pd
import pytest

from pharmacortex import reco_longitudinal_eval as L
from pharmacortex.reco_eval import POLICIES
from pharmacortex.synth import generate

T0 = pd.Timestamp("2025-01-01") + pd.Timedelta(days=420)
HORIZON = 28


@pytest.fixture(scope="module")
def ds():
    return generate(seed=9211, n_meds=3)


@pytest.fixture(scope="module")
def case(ds):
    c = L.build_case(ds, "LOC-A", "MED-001", T0, HORIZON)
    assert c is not None
    return c


def test_every_policy_starts_from_the_same_state_and_is_scored_on_the_same_demand(ds, case):
    rows = L.evaluate(ds, [T0], horizon=HORIZON, pairs=[("LOC-A", "MED-001")])
    assert len(rows) == 1 and rows[0]["case_start_on_hand"] == case.on_hand0
    demands = {name: p["demand"] for name, p in rows[0]["policies"].items()}
    assert set(demands) == set(POLICIES) and len(set(demands.values())) == 1 and demands["no_order"] == sum(case.demand)


def test_no_order_baseline_only_receives_the_orders_already_in_transit(ds, case):
    out = L.run_case(ds, case, POLICIES["no_order"])
    assert out["units_ordered"] == 0 and out["units_received"] == sum(o.qty_received for o in case.open_orders if o.arrive_day <= HORIZON)


def test_the_replay_is_reproducible(ds):
    a = L.evaluate(ds, [T0], horizon=HORIZON, pairs=[("LOC-B", "MED-002")])
    b = L.evaluate(ds, [T0], horizon=HORIZON, pairs=[("LOC-B", "MED-002")])
    assert a == b


def test_policy_sees_only_data_up_to_the_decision_day(ds, case):
    seen = []

    def spy(snap, loc, med, lead_days):
        seen.append(snap)
        assert snap._demand.date.max() == snap.as_of
        assert snap._inv_hist.date.max() == snap.as_of and (snap._po.order_date <= snap.as_of).all()
        assert ((snap._po.receipt_date.isna()) | (snap._po.receipt_date <= snap.as_of)).all()     # no receipt from the future is visible
        return 5 if len(seen) == 2 else 0
    L.run_case(ds, case, spy)
    assert [s.as_of for s in seen] == [T0 + pd.Timedelta(days=d) for d in range(0, HORIZON, 7)]
    # the policy's own day-7 order is known to later snapshots (as a SIM order); its receipt is visible only once it has happened (asserted above)
    own = seen[2]._po[seen[2]._po.po_id.str.startswith("SIM-")]
    assert list(own.qty_ordered) == [5] and own.order_date.iloc[0] == T0 + pd.Timedelta(days=7)
    assert not any(seen[1]._po.po_id.str.startswith("SIM-"))          # not visible before it was placed


def test_changing_future_demand_does_not_change_earlier_decisions(ds, case):
    """Decisions up to day 14 must be the same in a world whose demand after day 14 is replaced; the decisions afterwards may differ."""
    def record(dataset):
        out = []
        c = L.build_case(dataset, "LOC-A", "MED-001", T0, HORIZON)
        L.run_case(dataset, c, lambda snap, loc, med, lead: out.append((snap.as_of, POLICIES["recommended"](snap, loc, med, lead))) or out[-1][1])
        return out
    base = record(ds)
    d = ds.demand.copy()
    late = (d.location_id == "LOC-A") & (d.med_id == "MED-001") & (d.date > T0 + pd.Timedelta(days=14))
    d.loc[late, "demanded"] = d.loc[late, "demanded"] * 7 + 11
    changed = record(dataclasses.replace(ds, demand=d))
    assert [x for x in base if x[0] <= T0 + pd.Timedelta(days=14)] == [x for x in changed if x[0] <= T0 + pd.Timedelta(days=14)]
    assert base != changed        # the change is real: later decisions react to demand once it has been observed


def test_realized_supply_does_not_depend_on_the_policy_and_follows_disruption_windows(case):
    realize = L.realizer(case)
    assert [realize(d) for d in range(10)] == [L.realizer(case)(d) for d in range(10)]
    disrupted = dataclasses.replace(case, disrupted_days=frozenset({3}), lead_mean=4.0, lead_sd=0.0)
    r = L.realizer(disrupted)
    assert r(3) == (12, 0.6) and r(4) == (4, 1.0)                    # 3x lead and 60 % fill inside a window, nominal outside
    other = dataclasses.replace(case, med="MED-002")
    assert [realize(d) for d in range(30)] != [L.realizer(other)(d) for d in range(30)]


def test_cases_without_a_full_horizon_are_skipped(ds):
    assert L.build_case(ds, "LOC-A", "MED-001", pd.Timestamp("2025-01-01") + pd.Timedelta(days=720), HORIZON) is None


def test_a_policy_runs_through_functools_partial_and_returns_ints(ds, case):
    out = L.run_case(ds, case, functools.partial(lambda q, snap, loc, med, lead: q, 0))
    assert out["n_orders"] == 0 and out["fill_rate"] <= 1.0


# ---- expiry on the dataset ------------------------------------------------------------------------------------------------------------
LOT_DAY = pd.Timestamp("2025-01-01") + pd.Timedelta(days=419)      # day index % 7 == 6: the dataset records lots


@pytest.fixture(scope="module")
def lot_case(ds):
    c = L.build_case(ds, "LOC-A", "MED-001", LOT_DAY, HORIZON)
    assert c is not None
    return c


def test_every_pair_has_consistent_lot_level_starting_stock_on_a_snapshot_day(ds):
    for loc in ds.locations.location_id:
        for med in ds.catalog.med_id:
            c = L.build_case(ds, loc, med, LOT_DAY, HORIZON)
            assert c is not None and c.lots_known and sum(q for q, _ in c.start_lots) == c.on_hand0 and all(e > 0 for _, e in c.start_lots)


def test_off_snapshot_days_are_skipped_rather_than_guessed(ds):
    c = L.build_case(ds, "LOC-A", "MED-001", LOT_DAY + pd.Timedelta(days=1), HORIZON)
    assert c is not None and not c.lots_known and c.start_lots == ()
    with pytest.raises(ValueError):
        L.run_case(ds, c, POLICIES["no_order"], expiry=True)
    assert L.evaluate(ds, [LOT_DAY + pd.Timedelta(days=1)], horizon=HORIZON, pairs=[("LOC-A", "MED-001")], expiry=True) == []


def test_expiry_accounting_balances_for_every_policy(ds, lot_case):
    for name, policy in POLICIES.items():
        o = L.run_case(ds, lot_case, policy, expiry=True)
        sold = o["demand"] - o["unmet"]
        assert lot_case.on_hand0 + o["units_received"] == pytest.approx(sold + o["expired_units"] + o["ending_on_hand"]), name
        assert o["expired_value"] == pytest.approx(o["expired_units"] * lot_case.unit_cost) and o["expired_units"] >= 0


def test_expiry_can_only_remove_stock_and_the_no_expiry_run_is_unchanged(ds, lot_case):
    plain = L.run_case(ds, lot_case, POLICIES["no_order"])
    expiring = L.run_case(ds, lot_case, POLICIES["no_order"], expiry=True)
    assert plain["expired_units"] == 0 and expiring["unmet"] >= plain["unmet"] and expiring["units_received"] == plain["units_received"]


def test_shelf_life_draws_are_policy_independent_and_within_the_generators_range(lot_case):
    life = L.lot_lifer(lot_case)
    draws = [life(d) for d in range(40)]
    assert draws == [L.lot_lifer(lot_case)(d) for d in range(40)]
    assert all(max(1, int(lot_case.shelf_life_days * 0.35)) <= x <= int(lot_case.shelf_life_days * 0.9) for x in draws) and len(set(draws)) > 1


def test_an_expiry_replay_is_reproducible(ds):
    a = L.evaluate(ds, [LOT_DAY], horizon=HORIZON, pairs=[("LOC-C", "MED-003")], expiry=True)
    assert a and a == L.evaluate(ds, [LOT_DAY], horizon=HORIZON, pairs=[("LOC-C", "MED-003")], expiry=True)


def test_a_pair_that_starts_with_no_stock_is_a_valid_expiry_case_not_a_missing_snapshot(ds):
    inv, lots = ds.inventory.copy(), ds.lots
    inv.loc[(inv.location_id == "LOC-A") & (inv.med_id == "MED-001") & (inv.date == LOT_DAY), "on_hand"] = 0
    lots = lots[~((lots.location_id == "LOC-A") & (lots.med_id == "MED-001") & (lots.date == LOT_DAY))]
    world = dataclasses.replace(ds, inventory=inv, lots=lots)
    c = L.build_case(world, "LOC-A", "MED-001", LOT_DAY, HORIZON)
    assert c is not None and c.on_hand0 == 0 and c.lots_known and c.start_lots == ()
    assert L.run_case(world, c, POLICIES["naive_cover"], expiry=True)["units_received"] > 0
    assert len(L.evaluate(world, [LOT_DAY], horizon=HORIZON, pairs=[("LOC-A", "MED-001")], expiry=True)) == 1
