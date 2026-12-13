"""Every method must be causal: a forecast made at date t cannot change when data after t changes. Also edge cases."""
import numpy as np
import pandas as pd
import pytest

from pharmacortex import forecast_methods as fm

METHODS = {
    "ets": lambda W: fm.ets_weekly(W, 7, 0.1),
    "croston": lambda W: fm.croston(W, 7, 0.1, "croston"),
    "sba": lambda W: fm.croston(W, 7, 0.1, "sba"),
    "tsb": lambda W: fm.croston(W, 7, 0.1, "tsb"),
    "ma": lambda W: fm.moving_average(W, 7, 28),
    "robust_ma": lambda W: fm.robust_ma(W, 7, 28),
    "snaive": lambda W: fm.seasonal_naive(W, 7, 364),
}


def _wide(T=500, seed=0, intermittent=False):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-01-01", periods=T)
    lam = np.array([12.0, 3.0, 0.3])[None, :] * (1 + 0.3 * np.sin(np.arange(T) / 58))[:, None]
    X = rng.poisson(lam)
    if intermittent:
        X[:, 2] = np.where(rng.random(T) < 0.1, rng.integers(1, 6, T), 0)
    return pd.DataFrame(X.astype(float), index=idx, columns=["a", "b", "c"])


@pytest.mark.parametrize("name", list(METHODS))
def test_forecast_at_t_ignores_future(name):
    W = _wide(); cut = 400
    full = METHODS[name](W)
    W2 = W.copy(); W2.iloc[cut + 1:] = 999.0  # corrupt the future
    part = METHODS[name](W2)
    pd.testing.assert_frame_equal(full.iloc[: cut + 1], part.iloc[: cut + 1], check_exact=False, rtol=1e-9, atol=1e-9)


@pytest.mark.parametrize("name", list(METHODS))
def test_all_zero_history_gives_zero_not_nan_or_negative(name):
    W = pd.DataFrame(np.zeros((450, 2)), index=pd.date_range("2025-01-01", periods=450), columns=["a", "b"])
    f = METHODS[name](W).iloc[-1]
    assert np.all(np.isfinite(f)) and np.all(f >= 0) and np.all(f <= 1e-9)


@pytest.mark.parametrize("name", ["croston", "sba", "tsb"])
def test_intermittent_estimators_track_mean(name):
    W = _wide(T=900, intermittent=True)
    est = METHODS[name](W)["c"].iloc[100:].mean()
    assert est == pytest.approx(W["c"].mean(), rel=0.35)
