"""Statistical forecasters that produce a forecast at EVERY origin in one causal pass (state at day t uses data <= t).
Each returns a DataFrame aligned with the wide demand matrix W (rows=date, cols=series): the predicted MEAN daily demand
over the next `h` days, made at that date. Parameters are global (not per series) and chosen on validation data only."""
from __future__ import annotations

import numpy as np
import pandas as pd

WEEK = 7


def _weekday_factors(W: pd.DataFrame, window: int = 91) -> pd.DataFrame:
    """Causal multiplicative weekday factors from the trailing `window` days (mean of that weekday / overall mean)."""
    dow = W.index.day_of_week.to_numpy()
    arr = W.to_numpy(float)
    # factor table per weekday as of each day: need all 7 factors at each t -> rebuild as array [T, 7, S]
    fac = np.ones((len(W), WEEK, W.shape[1]))
    for d in range(WEEK):
        m = (dow == d)[:, None]
        num = pd.DataFrame(np.where(m, arr, np.nan)).rolling(window, min_periods=WEEK).mean().ffill().to_numpy()
        den = pd.DataFrame(arr).rolling(window, min_periods=WEEK).mean().to_numpy()
        fac[:, d, :] = np.nan_to_num(np.where(den > 0, num / np.where(den > 0, den, 1), 1.0), nan=1.0)
    return pd.DataFrame(fac.reshape(len(W), -1), index=W.index)  # flattened, accessed by _future_weekday_mean


def _future_mult(W: pd.DataFrame, h: int, window: int = 91) -> np.ndarray:
    """[T, S] mean weekday factor over the next h days, using factors known at each origin."""
    T, S = W.shape
    fac = _weekday_factors(W, window).to_numpy().reshape(T, WEEK, S)
    dow = W.index.day_of_week.to_numpy()
    mult = np.zeros((T, S))
    for k in range(1, h + 1):
        idx = (dow + k) % WEEK
        mult += fac[np.arange(T), idx, :]
    return mult / h


def ets_weekly(W: pd.DataFrame, h: int, alpha: float = 0.1) -> pd.DataFrame:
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
        upd = np.where(np.isnan(level), x, alpha * x + (1 - alpha) * level)
        level = np.where(np.isnan(x), level, upd)          # an unknown day (NaN) leaves the level as it was: it is neither zero nor a reason to restart
        lv[t] = level
    return pd.DataFrame(lv * _future_mult(W, h), index=W.index, columns=W.columns)


def croston(W: pd.DataFrame, h: int, alpha: float = 0.1, variant: str = "sba") -> pd.DataFrame:
    """Croston / Syntetos-Boylan (sba) / TSB intermittent-demand estimators, causal."""
    T, S = W.shape
    arr = W.to_numpy(float)
    z = np.full(S, np.nan)   # mean non-zero size
    p = np.full(S, np.nan)   # mean inter-demand interval (croston/sba) or demand probability (tsb)
    q = np.ones(S)           # periods since last demand
    out = np.full((T, S), np.nan)
    for t in range(T):
        d = arr[t]
        known = ~np.isnan(d)                  # unknown days (NaN) are skipped: they say nothing about the demand interval or size
        nz = known & (d > 0)
        if variant == "tsb":
            prob = (d > 0).astype(float)
            p = np.where(known, np.where(np.isnan(p), np.maximum(prob, 0.05), p + alpha * (prob - p)), p)
            z = np.where(nz, np.where(np.isnan(z), d, z + alpha * (d - z)), z)
            out[t] = p * np.nan_to_num(z, nan=0.0)
        else:
            new_z = np.where(np.isnan(z), d, z + alpha * (d - z))
            new_p = np.where(np.isnan(p), q, p + alpha * (q - p))
            z = np.where(nz, new_z, z); p = np.where(nz, new_p, p)
            q = np.where(nz, 1.0, np.where(known, q + 1, q))
            est = np.nan_to_num(z / np.where(p > 0, p, 1), nan=0.0)
            out[t] = est * (1 - alpha / 2) if variant == "sba" else est
    return pd.DataFrame(out, index=W.index, columns=W.columns)


def seasonal_naive(W: pd.DataFrame, h: int, period: int = 364) -> pd.DataFrame:
    """Mean of the same h days one `period` earlier (aligned to the forecast window), fallback to trailing mean."""
    fut_prev = W[::-1].rolling(h, min_periods=h).mean()[::-1].shift(-1).shift(period)
    return fut_prev.fillna(W.rolling(28, min_periods=14).mean())


def moving_average(W: pd.DataFrame, h: int, window: int = 28) -> pd.DataFrame:
    return W.rolling(window, min_periods=max(7, window // 2)).mean()


def robust_ma(W: pd.DataFrame, h: int, window: int = 28) -> pd.DataFrame:
    """Moving average after clipping each value at the trailing median + 5*MAD-scale (reduces spike contamination)."""
    med = W.rolling(window, min_periods=14).median()
    clipped = W.where(W.isna() | (W <= med * 2.5 + 8), med * 2.5 + 8)      # unknown days stay unknown (a NaN fails the comparison and was being replaced by the cap)
    return clipped.rolling(window, min_periods=14).mean()
