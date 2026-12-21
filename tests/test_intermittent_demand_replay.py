"""Intermittent / bursty (specialty) items in the extended replay: the generator really is intermittent, accounting holds for every policy, late decisions see current history,
and the scenario is reproducible. Synthetic items only; nothing here describes a real medication."""
import pandas as pd
import pytest

from pharmacortex import reco_longitudinal_eval as L
from pharmacortex.reco_eval import POLICIES
from pharmacortex.reco_longitudinal import Observation
from pharmacortex.synth import DAYS, generate

START = pd.Timestamp("2025-01-01")
T0 = START + pd.Timedelta(days=307)


@pytest.fixture(scope="module")
def ds():
    return generate(seed=9201, n_meds=6, days=DAYS, slow_movers=2)


def specialty(ds):
    return list(ds.catalog[ds.catalog["class"] == "specialty"].med_id)


def test_specialty_items_are_intermittent_with_long_zero_periods_and_spikes(ds):
    for med in specialty(ds):
        s = ds.demand[(ds.demand.location_id == "LOC-A") & (ds.demand.med_id == med)].sort_values("date").demanded
        assert (s == 0).mean() > 0.3                                                    # many zero-demand days
        run = longest = 0
        for z in (s == 0):
            run = run + 1 if z else 0; longest = max(longest, run)
        assert longest >= 5                                                             # at least one long zero-demand stretch
        assert s.max() >= 3 * max(1.0, s.mean())                                        # spikes well above the mean level
    core = ds.demand[~ds.demand.med_id.isin(specialty(ds))].demanded
    assert (core == 0).mean() < 0.05                                                    # the core catalog is not intermittent


def test_the_core_series_do_not_change_when_specialty_items_are_added(ds):
    plain = generate(seed=9201, n_meds=6, days=DAYS)
    a = plain.demand.sort_values(["location_id", "med_id", "date"]).demanded.to_numpy()
    both = ds.demand[~ds.demand.med_id.isin(specialty(ds))].sort_values(["location_id", "med_id", "date"]).demanded.to_numpy()
    assert (a == both).all()                          # demand of the core items is identical; supplier outcomes and lots may differ slightly (own streams)


def test_accounting_holds_for_every_policy_on_specialty_items_over_a_year(ds):
    checked = 0
    for med in specialty(ds):
        case = L.build_case(ds, "LOC-A", med, T0, 365)
        if case is None or not case.lots_known:
            continue
        for name, policy in POLICIES.items():
            o = L.run_case(ds, case, policy, expiry=True)
            sold = o["demand"] - o["unmet"]
            assert case.on_hand0 + o["units_received"] == pytest.approx(sold + o["expired_units"] + o["ending_on_hand"]), (med, name)
            assert 0.0 <= o["fill_rate"] <= 1.0 and o["expired_units"] >= 0 and o["units_ordered"] >= 0
        checked += 1
    assert checked >= 1


def test_late_decisions_on_a_specialty_item_see_demand_up_to_the_decision_day(ds):
    """No recurrence of the day-84 frozen-history defect on intermittent items either."""
    case = L.build_case(ds, "LOC-A", specialty(ds)[0], T0, 365)
    assert case is not None
    bridge = L._Bridge(ds, case)
    for day in (30, 90, 200, 364):
        snap = bridge.snapshot(Observation(day=day, on_hand=3, on_hand_history=tuple([3] * day), orders=()))
        assert snap._demand.date.max() == T0 + pd.Timedelta(days=day)


def test_the_specialty_scenario_is_reproducible(ds):
    case = L.build_case(ds, "LOC-B", specialty(ds)[0], T0, 365)
    assert case is not None
    a, b = (L.run_case(ds, case, POLICIES["recommended"], expiry=True) for _ in range(2))
    assert a == b
