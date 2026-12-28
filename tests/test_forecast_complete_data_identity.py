"""On complete data the NaN-aware forecasters give exactly the results of the implementations they replaced (copied below from main before the fix),
so nothing changes for the registered models or the active policy unless a series has unknown days."""
import numpy as np
import pandas as pd
import pytest

from pharmacortex import forecast_methods as fm
from pharmacortex.forecast_methods import WEEK, _future_mult, _weekday_factors


def old_ets_weekly(W: pd.DataFrame, h: int, alpha: float = 0.1) -> pd.DataFrame:
    """Simple exponential smoothing of weekday-deseasonalised demand x weekday factors (Holt-Winters-lite, no trend)."""
    T, S = W.shape
    arr = W.to_numpy(float)
    fac = _weekday_factors(W).to_numpy().reshape(T, WEEK, S)
    dow = W.index.day_of_week.to_numpy()
    level = np.full(S, np.nan)
    lv = np.full((T, S), np.nan)
    for t in range(T):
        f_today = fac[t, dow[t], :]
        x = arr[t] / np.where(f_today > 0.05, f_today, 1.0)
        level = np.where(np.isnan(level), x, alpha * x + (1 - alpha) * level)
        lv[t] = level
    return pd.DataFrame(lv * _future_mult(W, h), index=W.index, columns=W.columns)


def old_croston(W: pd.DataFrame, h: int, alpha: float = 0.1, variant: str = "sba") -> pd.DataFrame:
    """Croston / Syntetos-Boylan (sba) / TSB intermittent-demand estimators, causal."""
    T, S = W.shape
    arr = W.to_numpy(float)
    z = np.full(S, np.nan)   # mean non-zero size
    p = np.full(S, np.nan)   # mean inter-demand interval (croston/sba) or demand probability (tsb)
    q = np.ones(S)           # periods since last demand
    out = np.full((T, S), np.nan)
    for t in range(T):
        d = arr[t]
        nz = d > 0
        if variant == "tsb":
            prob = (d > 0).astype(float)
            p = np.where(np.isnan(p), np.maximum(prob, 0.05), p + alpha * (prob - p))
            z = np.where(nz, np.where(np.isnan(z), d, z + alpha * (d - z)), z)
            out[t] = p * np.nan_to_num(z, nan=0.0)
        else:
            new_z = np.where(np.isnan(z), d, z + alpha * (d - z))
            new_p = np.where(np.isnan(p), q, p + alpha * (q - p))
            z = np.where(nz, new_z, z); p = np.where(nz, new_p, p)
            q = np.where(nz, 1.0, q + 1)
            est = np.nan_to_num(z / np.where(p > 0, p, 1), nan=0.0)
            out[t] = est * (1 - alpha / 2) if variant == "sba" else est
    return pd.DataFrame(out, index=W.index, columns=W.columns)


def old_robust_ma(W: pd.DataFrame, h: int, window: int = 28) -> pd.DataFrame:
    """Moving average after clipping each value at the trailing median + 5*MAD-scale (reduces spike contamination)."""
    med = W.rolling(window, min_periods=14).median()
    clipped = W.where(W <= med * 2.5 + 8, med * 2.5 + 8)
    return clipped.rolling(window, min_periods=14).mean()


def panels():
    rng = np.random.default_rng(7)
    idx = pd.date_range("2025-01-01", periods=300)
    regular = rng.poisson(3.0, (300, 3)).astype(float)
    sparse = (rng.random((300, 2)) < 0.15) * rng.poisson(4, (300, 2))
    spikes = rng.poisson(2.0, (300, 1)).astype(float); spikes[::37] *= 9
    yield "mixed", pd.DataFrame(np.hstack([regular, sparse, spikes]), index=idx)
    yield "all_zero", pd.DataFrame(np.zeros((300, 2)), index=idx)
    yield "constant", pd.DataFrame(np.full((300, 2), 4.0), index=idx)
    yield "leading_zeros", pd.DataFrame(np.vstack([np.zeros((60, 2)), rng.poisson(2, (240, 2))]).astype(float), index=idx)
    yield "single_column", pd.DataFrame({"a": rng.poisson(1.0, 300).astype(float)}, index=idx)


@pytest.mark.parametrize("name,W", list(panels()), ids=[n for n, _ in panels()])
def test_complete_data_results_are_unchanged(name, W):
    pd.testing.assert_frame_equal(fm.ets_weekly(W, 7, 0.1), old_ets_weekly(W, 7, 0.1))
    for variant in ("croston", "sba", "tsb"):
        pd.testing.assert_frame_equal(fm.croston(W, 7, 0.1, variant), old_croston(W, 7, 0.1, variant))
    pd.testing.assert_frame_equal(fm.robust_ma(W, 7, 28), old_robust_ma(W, 7, 28))
