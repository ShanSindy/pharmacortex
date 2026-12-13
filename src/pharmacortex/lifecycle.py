"""Model lifecycle: train a class-aware statistical forecast router, with selection on VALIDATION only.

The artifact is a plain JSON config (method names + parameters + interval quantiles), never a pickle, so loading it cannot
execute code. Test-window metrics are computed once and stored for reporting; they never influence selection."""
from __future__ import annotations

import hashlib
import json
from typing import Any

import numpy as np
import pandas as pd

from .forecast_eval import bias, mae, prepare, wape
from .synth import Dataset, split_dates

SCHEMA = "pharmacortex.router/v1"
FALLBACK = "robust_ma28"


def _z(y: pd.Series, p: pd.Series) -> np.ndarray:
    return ((y - p) / np.sqrt(np.maximum(p, 0.5))).to_numpy()


def train_router(datasets: list[Dataset], seeds: list[int], h: int = 7, interval: float = 0.8) -> dict[str, Any]:
    frames: list[pd.DataFrame] = []
    names: list[str] = []
    for ds, sd in zip(datasets, seeds, strict=True):
        F, names = prepare(ds, sd, h)
        frames.append(F)
    A = pd.concat(frames, ignore_index=True).dropna(subset=["y", "ma28"])
    val, test = A[A.split == "val"], A[A.split == "test"]
    calib = A[A.split.isin(["train", "val"])]   # every season before the test window (docs/forecasting.md, interval investigation)
    cands = [n for n in names if n != "naive_7d"]
    lo_q, hi_q = (1 - interval) / 2, 1 - (1 - interval) / 2
    routes: dict[str, Any] = {}
    for c, g in val.groupby("cls"):
        scores = {n: wape(g.y, g[n].fillna(g["ma28"])) for n in cands}
        best = min(scores, key=lambda n: scores[n])
        gc = calib[calib.cls == c]
        z = _z(gc.y, gc[best].fillna(gc["ma28"]))
        z = z[np.isfinite(z)]
        routes[str(c)] = {"method": best, "val_wape": round(scores[best], 4), "z_lo": float(np.quantile(z, lo_q)), "z_hi": float(np.quantile(z, hi_q)),
                          "n_val": int(len(g)), "n_calibration": int(len(z))}
    fb_z = _z(calib.y, calib[FALLBACK].fillna(calib["ma28"]))
    fb_z = fb_z[np.isfinite(fb_z)]
    fallback = {"method": FALLBACK, "z_lo": float(np.quantile(fb_z, lo_q)), "z_hi": float(np.quantile(fb_z, hi_q))}
    # report (test evaluated once; never used above)
    pred = pd.Series(np.nan, index=test.index)
    lo = pd.Series(np.nan, index=test.index); hi = pd.Series(np.nan, index=test.index)
    for c, g in test.groupby("cls"):
        r = routes.get(str(c), fallback)
        p = g[r["method"]].fillna(g["ma28"])
        pred[g.index] = p; lo[g.index] = np.maximum(p + r["z_lo"] * np.sqrt(np.maximum(p, 0.5)), 0); hi[g.index] = p + r["z_hi"] * np.sqrt(np.maximum(p, 0.5))
    metrics = {"test_WAPE": round(wape(test.y, pred), 4), "test_MAE": round(mae(test.y, pred), 4), "test_bias": round(bias(test.y, pred), 4),
               "test_ma28_WAPE": round(wape(test.y, test.ma28), 4), "interval_nominal": interval,
               "test_interval_coverage": round(float(((test.y >= lo) & (test.y <= hi)).mean()), 3),
               "test_coverage_by_class": {str(c): round(float(((g.y >= lo[g.index]) & (g.y <= hi[g.index])).mean()), 3) for c, g in test.groupby("cls")},
               "n_test": int(len(test)), "n_val": int(len(val))}
    train_end, val_end = split_dates(730)
    config = {"schema": SCHEMA, "horizon_days": h, "routes": routes, "fallback": fallback, "metrics": metrics,
              "provenance": {"seeds": seeds, "train_end": str(train_end.date()), "val_end": str(val_end.date()), "selection_data": "validation only",
                              "interval_calibration": "train+validation residuals (all seasons before the test window)",
                             "candidate_methods": cands}}
    config["fingerprint"] = hashlib.sha256(json.dumps({k: config[k] for k in ("schema", "horizon_days", "routes", "fallback")}, sort_keys=True).encode()).hexdigest()
    return config


def load_config(text: str) -> dict[str, Any]:
    """Safe load: JSON only, schema and structure checked, unknown methods rejected."""
    cfg = json.loads(text)
    if cfg.get("schema") != SCHEMA:
        raise ValueError("unsupported model schema")
    from .forecast_eval import ALPHAS
    allowed = {"ma28", "ma56", "robust_ma28", "snaive_364", "naive_7d"} | {f"{f}_a{a}" for f in ("ets", "croston", "sba", "tsb") for a in ALPHAS}
    for r in [*cfg["routes"].values(), cfg["fallback"]]:
        if r["method"] not in allowed:
            raise ValueError(f"unknown method {r['method']!r}")
    return cfg
