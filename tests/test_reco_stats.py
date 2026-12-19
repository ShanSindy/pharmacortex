"""Tests of the paired cluster bootstrap on hand-built results (no simulation)."""
import numpy as np
import pytest

from pharmacortex import reco_stats as S


def row(seed, loc, med, a, b):
    """a, b: dicts of metrics for policies 'a' and 'b'."""
    base = {"demand": 100.0, "unmet": 0.0, "stockout_days": 0.0, "mean_on_hand": 10.0, "n_orders": 1.0}
    return {"seed": seed, "loc": loc, "med": med, "policies": {"a": {**base, **a}, "b": {**base, **b}}}


def rows_with(effect, n_clusters=60, per_cluster=2, noise=0.0, seed=1):
    rng = np.random.default_rng(seed)
    out = []
    for c in range(n_clusters):
        e = rng.normal(0, noise)                       # this cluster's own deviation of policy a from b
        for _ in range(per_cluster):
            out.append(row(1 + c % 3, f"L{c}", f"M{c}", {"unmet": 20.0 - effect + e}, {"unmet": 20.0}))
    return out


def test_fill_rate_estimate_is_the_pooled_difference_by_hand():
    rows = [row(1, "L1", "M1", {"unmet": 10.0}, {"unmet": 30.0}), row(1, "L2", "M2", {"unmet": 0.0}, {"unmet": 20.0})]
    r = S.compare(rows, "a", "b", "fill_rate")
    assert r["estimate_a_minus_b"] == pytest.approx((50 - 10) / 200) and r["n_clusters"] == 2 and r["n_cases"] == 2


def test_too_few_clusters_is_insufficient_evidence_not_a_verdict():
    r = S.compare(rows_with(10, n_clusters=S.MIN_CLUSTERS - 1), "a", "b")
    assert r["verdict"] == "insufficient_evidence" and r["ci"] is None


def test_identical_policies_are_inconclusive_with_a_zero_estimate():
    r = S.compare(rows_with(0.0, noise=0.0), "a", "b")
    assert r["estimate_a_minus_b"] == 0.0 and r["ci"] == [0.0, 0.0] and r["verdict"] == "inconclusive"


def test_a_difference_that_is_pure_noise_has_an_interval_containing_zero():
    r = S.compare(rows_with(0.0, noise=6.0), "a", "b")
    assert r["ci"][0] < 0 < r["ci"][1] and r["verdict"] == "inconclusive"


def test_a_clear_effect_gets_a_directional_verdict_with_the_right_sign_convention():
    better_a = S.compare(rows_with(8.0, noise=3.0), "a", "b", "fill_rate")             # a has fewer unmet -> higher fill -> a better
    assert better_a["verdict"] == "a_better" and better_a["ci"][0] > 0
    assert S.compare(rows_with(8.0, noise=3.0), "b", "a", "fill_rate")["verdict"] == "b_better"
    rows = [row(1 + c % 3, f"L{c}", f"M{c}", {"stockout_days": 1.0}, {"stockout_days": 4.0}) for c in range(40)]
    r = S.compare(rows, "a", "b", "stockout_days")                                      # lower is better by default
    assert r["verdict"] == "a_better" and r["estimate_a_minus_b"] == pytest.approx(-3.0)
    assert S.compare(rows, "a", "b", "stockout_days", higher_is_better=True)["verdict"] == "b_better"


def test_cases_with_stockout_is_a_share_difference():
    rows = [row(1, f"L{c}", "M", {"stockout_days": 1.0 if c < 10 else 0.0}, {"stockout_days": 1.0 if c < 30 else 0.0}) for c in range(40)]
    r = S.compare(rows, "a", "b", "cases_with_stockout")
    assert r["estimate_a_minus_b"] == pytest.approx(10 / 40 - 30 / 40) and r["verdict"] == "a_better"


def test_clustering_widens_the_interval_when_cases_in_a_cluster_are_copies_of_each_other():
    """40 clusters x 5 identical cases. Treated as independent cases the interval is much narrower than the honest cluster interval."""
    rng = np.random.default_rng(3)
    effects = rng.normal(5.0, 6.0, size=40)
    clustered = [row(1 + c % 3, f"L{c}", f"M{c}", {"unmet": 20.0 - e}, {"unmet": 20.0}) for c, e in enumerate(effects) for _ in range(5)]
    naive = [row(1 + c % 3, f"L{c}-{j}", f"M{c}-{j}", {"unmet": 20.0 - e}, {"unmet": 20.0}) for c, e in enumerate(effects) for j in range(5)]
    w = lambda r: r["ci"][1] - r["ci"][0]   # noqa: E731
    honest, iid = S.compare(clustered, "a", "b"), S.compare(naive, "a", "b")
    assert honest["n_clusters"] == 40 and iid["n_clusters"] == 200
    assert honest["estimate_a_minus_b"] == pytest.approx(iid["estimate_a_minus_b"]) and w(honest) > 1.5 * w(iid)


def test_the_bootstrap_is_deterministic_and_the_seed_matters_only_a_little():
    rows = rows_with(4.0, noise=3.0)
    assert S.compare(rows, "a", "b") == S.compare(rows, "a", "b")
    other = S.compare(rows, "a", "b", seed=7)
    assert other["ci"] != S.compare(rows, "a", "b")["ci"] and other["verdict"] == S.compare(rows, "a", "b")["verdict"]


def test_cluster_choices_group_as_documented():
    rows = [{**row(1, "L1", "M1", {}, {}), "supplier": "S1"}, {**row(1, "L2", "M1", {}, {}), "supplier": "S1"}, {**row(1, "L1", "M2", {}, {}), "supplier": "S1"},
            {**row(2, "L1", "M1", {}, {}), "supplier": "S1"}]
    assert {k: len({S.CLUSTERS[k](r) for r in rows}) for k in S.CLUSTERS} == {"pair": 4, "medication": 3, "supplier": 2, "seed": 2}


def test_tradeoff_metrics_get_a_neutral_verdict_not_a_better_or_worse_one():
    rows = [row(1 + c % 3, f"L{c}", f"M{c}", {"n_orders": 5.0, "mean_on_hand": 90.0}, {"n_orders": 10.0, "mean_on_hand": 60.0}) for c in range(40)]
    assert S.compare(rows, "a", "b", "n_orders")["verdict"] == "a_lower"
    assert S.compare(rows, "a", "b", "mean_on_hand")["verdict"] == "a_higher"
    assert S.compare(rows, "b", "a", "n_orders")["verdict"] == "a_higher"
