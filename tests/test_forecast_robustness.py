"""Forecasters treat unknown (NaN) days as unknown, never as zero or as a large value (docs/forecast-robustness.md). Synthetic series only."""
import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd

from pharmacortex import forecast_methods as fm

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("forecast_robustness", ROOT / "experiments" / "forecast_robustness.py")
fr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fr)


def series(n=200, seed=3, mean=2.0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({"a": rng.poisson(mean, n).astype(float), "b": rng.poisson(mean + 1, n).astype(float)}, index=pd.date_range("2025-01-01", periods=n))


def with_gaps(W, every=10):
    X = W.copy(); X.iloc[::every] = np.nan
    return X


def test_nan_aware_variants_equal_production_on_complete_data():
    W = series()
    pd.testing.assert_frame_equal(fr.ets_nanaware(W, 7), fm.ets_weekly(W, 7, fr.ALPHA))
    pd.testing.assert_frame_equal(fr.tsb_nanaware(W, 7), fm.croston(W, 7, fr.ALPHA, "tsb"))


def test_nan_aware_variants_skip_unknown_days_and_stay_available():
    X = with_gaps(series())
    assert fr.ets_nanaware(X, 7).iloc[60:].notna().all().all() and fr.tsb_nanaware(X, 7).iloc[60:].notna().all().all()


def test_moving_average_ignores_unknown_days():
    W = series(); X = with_gaps(W)
    assert abs(fm.moving_average(X, 7, 28).iloc[-1] - fm.moving_average(W, 7, 28).iloc[-1]).max() < 1.0


def test_robust_ma_keeps_unknown_days_unknown():
    W = series(); X = with_gaps(W)
    assert (abs(fm.robust_ma(X, 7, 28).iloc[60:] - fm.robust_ma(W, 7, 28).iloc[60:]) < 1.0).all().all()      # was +0.5 or more above on every row


def test_ets_forecast_stays_available_on_unknown_days_and_equals_the_experiment_variant():
    X = with_gaps(series())
    F = fm.ets_weekly(X, 7, fr.ALPHA)
    assert F.iloc[60:].notna().all().all()
    pd.testing.assert_frame_equal(F, fr.ets_nanaware(X, 7))


def test_croston_family_skips_unknown_days_instead_of_counting_them_as_zero():
    W = series(); X = with_gaps(W); Z = X.fillna(0.0)
    assert not np.allclose(fm.croston(X, 7, fr.ALPHA, "sba").iloc[-1], fm.croston(Z, 7, fr.ALPHA, "sba").iloc[-1])
    pd.testing.assert_frame_equal(fm.croston(X, 7, fr.ALPHA, "tsb"), fr.tsb_nanaware(X, 7))


def test_a_zero_is_still_a_zero():
    W = series(); Z = W.copy(); Z.iloc[::10] = 0.0
    assert fm.croston(Z, 7, fr.ALPHA, "sba").iloc[-1].lt(fm.croston(W, 7, fr.ALPHA, "sba").iloc[-1]).all()


def test_the_target_never_uses_the_corrupted_series():
    W = series(); y = fr.target(W, 7)
    assert abs(y.iloc[10]["a"] - W["a"].iloc[11:18].mean()) < 1e-12
