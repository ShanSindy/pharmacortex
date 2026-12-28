import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
import demand_uncertainty_study as study  # noqa: E402

from pharmacortex.synth import generate  # noqa: E402


def test_the_daily_distribution_is_the_generators():
    """Against the generator itself: specialty demand on days after the first possible anomaly, scaled by its true mean."""
    seen, expected, zeros, expected_zeros = 0.0, 0.0, 0.0, 0.0
    for seed in (11, 12, 13, 14):                                   # seeds used by no evaluation
        ds = generate(seed=seed, n_meds=1, slow_movers=12)
        W = ds.demand.pivot_table(index="date", columns=["location_id", "med_id"], values="demanded")
        for key in [k for k in W.columns if k[1] != "MED-001"]:
            actual = W[key].to_numpy()[45:]
            pmfs = [study.daily_pmf(round(float(m), 3)) for m in ds.truth["demand_mean"][key][45:]]
            seen += actual.sum()
            zeros += (actual == 0).sum()
            expected += sum(float(np.arange(len(p)) @ p) for p in pmfs)
            expected_zeros += sum(p[0] for p in pmfs)
    assert math.isclose(seen, expected, rel_tol=0.03)
    assert math.isclose(zeros, expected_zeros, rel_tol=0.02)


def test_core_items_are_poisson_not_gamma_mixed():
    seen, zeros, expected_zeros, expected = 0.0, 0.0, 0.0, 0.0
    for seed in (11, 12, 13, 14):
        ds = generate(seed=seed, n_meds=6)
        W = ds.demand.pivot_table(index="date", columns=["location_id", "med_id"], values="demanded")
        for key in [k for k in W.columns if k[0] == "LOC-C"]:
            actual = W[key].to_numpy()[45:]
            pmfs = [study.daily_pmf(round(float(m), 3), False) for m in ds.truth["demand_mean"][key][45:]]
            seen += actual.sum()
            expected += sum(float(np.arange(len(p)) @ p) for p in pmfs)
            zeros += (actual == 0).sum()
            expected_zeros += sum(p[0] for p in pmfs)
    assert math.isclose(seen, expected, rel_tol=0.03)
    assert abs(zeros - expected_zeros) < 0.2 * expected_zeros + 20


def test_quantiles_and_scores_of_a_known_distribution():
    pmf = np.array([0.5, 0.25, 0.25])
    d = study.describe(pmf)
    assert d["mean"] == 0.75 and d["median"] == 0 and d["occurrence"] == 0.5 and d["abs_dev_median"] == 0.75
    assert study.quantile_of(pmf, 0.75) == 1 and study.quantile_of(pmf, 0.76) == 2
    total = study.total_pmf(np.array([0.4, 0.4]))
    assert math.isclose(total.sum(), 1) and math.isclose(study.describe(total)["mean"], 2 * study.describe(study.daily_pmf(0.4))["mean"], rel_tol=1e-6)


def test_the_decomposition_adds_up():
    ex = pd.DataFrame({"mean": [2.0, 4.0], "median": [1.0, 3.0], "variance": [3.0, 5.0], "abs_dev_median": [1.0, 2.0], "abs_dev_mean": [1.2, 2.2]})
    frame = pd.DataFrame({"y": [0.0, 6.0], "p:m": [3.0, 3.0], "seed": [1, 1], "location_id": ["A", "A"], "med_id": ["x", "y"]})
    m = study.decompose(frame, ex, ["m"])["methods"]["m"]
    assert math.isclose(m["squared_bias"] + m["error_variance"], m["rmse_from_true_mean_units"] ** 2, rel_tol=1e-3)
    assert m["share_of_expected_squared_error_removable"] == 0.2            # (1 + 1) / 2 = 1 removable, 4 noise
    assert m["squared_bias"] == 0 and m["share_from_each_series_average_error"] == 1.0       # +1 and -1 cancel when pooled, not by series


def test_equal_fill_rate_is_interpolated_and_never_extrapolated():
    rows = [{"mean": "a", "spread": "x", "fill_rate": f, "mean_units_on_hand_per_item": u, "expired_units": 0, "mean_stock_value": 0, "expired_cost": 0} for f, u in ((0.8, 4.0), (0.9, 8.0))]
    assert study.at_fill_rate(rows, 0.85)["a+x"]["mean_units_on_hand_per_item"] == 6.0
    assert study.at_fill_rate(rows, 0.95)["a+x"] is None


def test_the_fitted_spread_sees_only_the_past():
    index = pd.date_range("2025-01-01", periods=120)
    W = pd.DataFrame({"a": np.random.default_rng(0).poisson(1.0, 120).astype(float)}, index=index)
    later = W.copy()
    later.iloc[100:] = 50.0
    pd.testing.assert_frame_equal(study.fitted_ratio(W, 7).iloc[:100], study.fitted_ratio(later, 7).iloc[:100])
    assert study.spread_quantile(np.array([3.0]), np.array([1.0]), 0.5)[0] == 3 and study.spread_quantile(np.array([3.0]), np.array([4.0]), 0.95)[0] > 6
