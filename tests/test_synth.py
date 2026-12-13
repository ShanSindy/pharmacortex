"""Generator contracts: determinism, backward compatibility of the core catalog, intermittent class, truth means."""
import numpy as np

from pharmacortex.synth import generate

DAYS = 400


def test_slow_movers_do_not_change_core_series():
    a = generate(seed=7, n_meds=6, days=DAYS)
    b = generate(seed=7, n_meds=6, days=DAYS, slow_movers=3)
    core = b.demand[b.demand.med_id.isin(a.catalog.med_id)].reset_index(drop=True)
    assert core.equals(a.demand.reset_index(drop=True))


def test_slow_movers_are_intermittent_and_flagged():
    d = generate(seed=7, n_meds=6, days=DAYS, slow_movers=3)
    sm = d.catalog[d.catalog["class"] == "specialty"].med_id
    assert len(sm) == 3
    zero_share = (d.demand[d.demand.med_id.isin(sm)].demanded == 0).mean()
    assert zero_share > 0.35
    core_zero = (d.demand[~d.demand.med_id.isin(sm)].demanded == 0).mean()
    assert core_zero < 0.1


def test_true_mean_is_recorded_and_positive():
    d = generate(seed=7, n_meds=4, days=DAYS, slow_movers=1)
    means = d.truth["demand_mean"]
    assert len(means) == 3 * 5
    for arr in means.values():
        assert arr.shape == (DAYS,) and np.all(arr > 0)


def test_same_seed_is_reproducible_and_seeds_differ():
    a = generate(seed=3, n_meds=3, days=200, slow_movers=1)
    b = generate(seed=3, n_meds=3, days=200, slow_movers=1)
    c = generate(seed=4, n_meds=3, days=200, slow_movers=1)
    assert a.demand.equals(b.demand) and not a.demand.demanded.equals(c.demand.demanded)
