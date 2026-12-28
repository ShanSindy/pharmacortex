"""Demand forecasting: statistical baselines vs a gradient-boosting model, evaluated with chronological splits.

Target: mean daily demand over the NEXT `H` days after an origin date (what inventory-cover decisions need).
Leakage rule: every feature for origin t uses data with date <= t only; training rows' targets must end before the
validation/test boundary. `build_frame` enforces this and tests/test_forecast.py checks it."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

H = 7


def wide_demand(demand: pd.DataFrame) -> pd.DataFrame:
    """Rows = date, columns = (location_id, med_id); units demanded per day."""
    W = demand.pivot_table(index="date", columns=["location_id", "med_id"], values="demanded", aggfunc="sum").sort_index()
    if len(W) > 1:
        # A date with no record for any series is unknown demand, not a missing row: put it on the calendar as NaN so rolling windows, weekday factors and the
        # 364-day seasonal lag count days, not rows. (A date missing for only some series was already NaN.) Complete data is unchanged.
        W = W.reindex(pd.date_range(W.index.min(), W.index.max(), freq="D"))
        W.index.name = "date"
    return W


def _features(W: pd.DataFrame, origins: pd.DatetimeIndex) -> pd.DataFrame:
    """Features for every series at each origin, using only rows <= origin."""
    r7, r14, r28 = (W.rolling(k, min_periods=k).mean() for k in (7, 14, 28))
    r56 = W.rolling(56, min_periods=28).mean()
    sd28 = W.rolling(28, min_periods=28).std()
    last = W
    out = []
    for name, f in [("r7", r7), ("r14", r14), ("r28", r28), ("r56", r56), ("sd28", sd28), ("last", last),
                    ("lag7", W.shift(6)), ("lag14", W.shift(13)), ("lag364_mean", W.shift(363).rolling(H, min_periods=H).mean())]:
        s = f.loc[origins].stack(["location_id", "med_id"], future_stack=True); s.name = name; out.append(s)
    X = pd.concat(out, axis=1).reset_index()
    X = X.rename(columns={"level_0": "date"}) if "date" not in X.columns else X
    d = pd.to_datetime(X["date"])
    X["dow"] = d.dt.day_of_week; X["doy_sin"] = np.sin(2 * np.pi * d.dt.day_of_year / 365.25); X["doy_cos"] = np.cos(2 * np.pi * d.dt.day_of_year / 365.25)
    X["med_code"] = X["med_id"].str[-3:].astype(int); X["loc_code"] = X["location_id"].str[-1].map({"A": 0, "B": 1, "C": 2})
    return X


def targets(W: pd.DataFrame, origins: pd.DatetimeIndex, h: int = H) -> pd.DataFrame:
    fut = W[::-1].rolling(h, min_periods=h).mean()[::-1].shift(-1)  # mean over t+1..t+H
    s = fut.loc[origins].stack(["location_id", "med_id"], future_stack=True); s.name = "y"
    return s.reset_index()


def build_frame(W: pd.DataFrame, origins: pd.DatetimeIndex, h: int = H) -> pd.DataFrame:
    X = _features(W, origins); y = targets(W, origins, h)
    key = ["date", "location_id", "med_id"]
    return X.merge(y, on=key, how="left")


FEATURES = ["r7", "r14", "r28", "r56", "sd28", "last", "lag7", "lag14", "lag364_mean", "dow", "doy_sin", "doy_cos", "med_code", "loc_code"]


def baseline_predictions(F: pd.DataFrame) -> dict[str, pd.Series]:
    """Statistical baselines (all computed from the origin-time features)."""
    return {"naive_7d_mean": F["r7"], "moving_avg_28d": F["r28"], "moving_avg_56d": F["r56"],
            "seasonal_naive_364d": F["lag364_mean"].fillna(F["r28"])}


def fit_gbm(train: pd.DataFrame, seed: int = 0) -> HistGradientBoostingRegressor:
    m = HistGradientBoostingRegressor(loss="poisson", max_iter=300, learning_rate=0.06, max_leaf_nodes=24, min_samples_leaf=40, l2_regularization=1.0,
                                      categorical_features=[FEATURES.index("med_code"), FEATURES.index("loc_code"), FEATURES.index("dow")], random_state=seed)
    d = train.dropna(subset=FEATURES + ["y"])
    return m.fit(d[FEATURES], d["y"])


def metrics(y: pd.Series, p: pd.Series) -> dict[str, float]:
    e = (p - y).to_numpy(); ya = np.abs(y.to_numpy())
    return {"WAPE": float(np.abs(e).sum() / max(ya.sum(), 1e-9)), "MAE": float(np.abs(e).mean()), "RMSE": float(np.sqrt((e ** 2).mean())), "bias": float(e.mean() / max(y.mean(), 1e-9))}


def run_benchmark(demand: pd.DataFrame, train_end: pd.Timestamp, val_end: pd.Timestamp, origin_step: int = 3) -> dict:
    """Train on origins whose targets end before train_end; select on validation; report test once."""
    W = wide_demand(demand)
    all_origins = W.index[56:-H][::origin_step]
    F = build_frame(W, all_origins)
    tr = F[F["date"] + pd.Timedelta(days=H) < train_end]
    va = F[(F["date"] >= train_end) & (F["date"] + pd.Timedelta(days=H) < val_end)]
    te = F[F["date"] >= val_end].dropna(subset=FEATURES + ["y"])
    gbm = fit_gbm(tr)
    out: dict[str, Any] = {}
    for name, part in (("validation", va.dropna(subset=FEATURES + ["y"])), ("test", te)):
        preds = baseline_predictions(part); preds["gradient_boosting"] = pd.Series(np.clip(gbm.predict(part[FEATURES]), 0, None), index=part.index)
        out[name] = {k: metrics(part["y"], v) for k, v in preds.items()}
        out[name]["_n"] = int(len(part))
    out["train_rows"] = int(len(tr)); out["selected"] = min((k for k in out["validation"] if not k.startswith("_")), key=lambda k: out["validation"][k]["WAPE"])
    return out | {"_model": gbm, "_frame": F}
