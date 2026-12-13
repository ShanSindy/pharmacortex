"""Shared evaluation plumbing for forecasting experiments and the model lifecycle (one definition of split/metrics)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import forecast as fc
from . import forecast_methods as fm
from .synth import Dataset, split_dates

ALPHAS = [0.03, 0.06, 0.1, 0.2]


def wape(y, p) -> float:
    return float(np.abs(p - y).sum() / max(float(np.sum(y)), 1e-9))


def mae(y, p) -> float:
    return float(np.abs(p - y).mean())


def bias(y, p) -> float:
    return float((p - y).sum() / max(float(np.sum(y)), 1e-9))


def method_frames(W: pd.DataFrame, h: int) -> dict[str, pd.DataFrame]:
    methods: dict[str, pd.DataFrame] = {"naive_7d": W.rolling(7, min_periods=7).mean(), "ma28": fm.moving_average(W, h, 28),
                                       "ma56": fm.moving_average(W, h, 56), "robust_ma28": fm.robust_ma(W, h, 28),
                                       "snaive_364": fm.seasonal_naive(W, h, 364)}
    for a in ALPHAS:
        methods[f"ets_a{a}"] = fm.ets_weekly(W, h, a)
        for v in ("croston", "sba", "tsb"):
            methods[f"{v}_a{a}"] = fm.croston(W, h, a, v)
    return methods


def forecast_with(method: str, W: pd.DataFrame, h: int) -> pd.DataFrame:
    """Re-create a single named method (the form stored in a model config), causal at every date."""
    if method in ("ma28", "ma56"):
        return fm.moving_average(W, h, int(method[2:]))
    if method == "robust_ma28":
        return fm.robust_ma(W, h, 28)
    if method == "snaive_364":
        return fm.seasonal_naive(W, h, 364)
    if method == "naive_7d":
        return W.rolling(7, min_periods=7).mean()
    fam, a = method.split("_a")
    return fm.ets_weekly(W, h, float(a)) if fam == "ets" else fm.croston(W, h, float(a), fam)


def prepare(ds: Dataset, seed: int, h: int, origin_step: int = 3) -> tuple[pd.DataFrame, list[str]]:
    """One row per (origin, series): features, target y, class, and every method's forecast; adds split labels."""
    W = fc.wide_demand(ds.demand)
    origins = W.index[56:-h][::origin_step]
    base = fc.build_frame(W, origins, h)
    base["cls"] = base["med_id"].map(ds.catalog.set_index("med_id")["class"])
    base["seed"] = seed
    key = ["date", "location_id", "med_id"]
    methods = method_frames(W, h)
    cols = {}
    for n, M in methods.items():
        s = M.loc[origins].stack(["location_id", "med_id"], future_stack=True).rename(n).reset_index()
        cols[n] = base[key].merge(s, on=key, how="left")[n].to_numpy()
    base = pd.concat([base, pd.DataFrame(cols, index=base.index)], axis=1)
    train_end, val_end = split_dates(len(W))
    base["split"] = np.where(base["date"] + pd.Timedelta(days=h) < train_end, "train",
                    np.where((base["date"] >= train_end) & (base["date"] + pd.Timedelta(days=h) < val_end), "val",
                    np.where(base["date"] >= val_end, "test", "gap")))
    return base, list(methods)
