"""Report-only study of the interval around the built-in fallback forecast (development seeds only; changes nothing in the application).

    python -m evals.interval_calibration --out docs/results/interval_calibration_development.json

Candidates are fitted on residuals whose target ends before the evaluation window and scored on the later window, at non-overlapping origins. Targets with any unrecorded day are
dropped. Nothing here selects or promotes a model."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pharmacortex import forecast as fc
from pharmacortex.forecast_eval import forecast_with
from pharmacortex.lifecycle import FALLBACK
from pharmacortex.synth import Dataset, generate

SEEDS = (2026, 11, 12)          # already used for development; no validation, hold-out or fresh seed
FIXED_Z = (-1.3, 1.3)           # what the application applies today when no router is active
ALPHA = 0.2                     # nominal 80 % interval
MIN_GROUP = 50                  # a group with fewer fitting residuals uses the pooled quantiles
INTERMITTENT_ZERO_SHARE = 0.5   # descriptive split for this study, not a standard


def interval_score(y: np.ndarray, lo: np.ndarray, hi: np.ndarray, alpha: float = ALPHA) -> float:
    """Gneiting-Raftery interval score (lower is better): width plus 2/alpha times the distance of each miss."""
    return float(np.mean((hi - lo) + 2 / alpha * (np.maximum(lo - y, 0) + np.maximum(y - hi, 0))))


def residuals(demand: pd.DataFrame, h: int) -> pd.DataFrame:
    """One row per origin and series: actual mean over the next h days, forecast, standardised residual and the share of zero days before the origin."""
    W = fc.wide_demand(demand)
    W = W.reindex(pd.date_range(W.index[0], W.index[-1]))
    F = forecast_with(FALLBACK, W, h).clip(lower=0)
    Y = W[::-1].rolling(h, min_periods=h).mean()[::-1].shift(-1)
    zero = (W == 0).astype(float).where(W.notna()).rolling(91, min_periods=28).mean()
    origins = W.index[56:-h][::h]
    parts = [X.loc[origins].stack(["location_id", "med_id"], future_stack=True).rename(n) for n, X in (("y", Y), ("f", F), ("zero_share", zero))]
    out = pd.concat(parts, axis=1).dropna().reset_index().rename(columns={"level_0": "origin"})
    out["scale"] = np.sqrt(np.maximum(out.f, 0.5))
    out["z"] = (out.y - out.f) / out.scale
    out["target_end"] = out.origin + pd.Timedelta(days=h)
    out["intermittent"] = out.zero_share >= INTERMITTENT_ZERO_SHARE
    return out


def fit(train: pd.DataFrame) -> tuple[float, float]:
    return float(np.quantile(train.z, ALPHA / 2)), float(np.quantile(train.z, 1 - ALPHA / 2))


def _bounds(name: str, train: pd.DataFrame, test: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    pooled = FIXED_Z if name == "current_fixed" else fit(train)
    zlo, zhi = np.full(len(test), pooled[0]), np.full(len(test), pooled[1])
    column = {"by_intermittence": "intermittent", "by_class": "cls"}.get(name)
    if column:
        for value, group in train.groupby(column):
            if len(group) >= MIN_GROUP:
                mask = (test[column] == value).to_numpy()
                zlo[mask], zhi[mask] = fit(group)
    return np.maximum(test.f.to_numpy() + zlo * test.scale.to_numpy(), 0), test.f.to_numpy() + zhi * test.scale.to_numpy()


def _score(y: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> dict[str, Any]:
    return {"n": int(len(y)), "coverage": round(float(((y >= lo) & (y <= hi)).mean()), 3), "mean_width": round(float((hi - lo).mean()), 3),
            "interval_score": round(interval_score(y, lo, hi), 3), "below": round(float((y < lo).mean()), 3), "above": round(float((y > hi).mean()), 3)}


def _date_bootstrap(test: pd.DataFrame, lo: np.ndarray, hi: np.ndarray, n_boot: int = 2000) -> list[float]:
    """95 % range of coverage when whole (seed, origin date) groups are resampled, since series on one date are not independent."""
    hit = pd.Series((test.y.to_numpy() >= lo) & (test.y.to_numpy() <= hi), index=test.index)
    g = hit.groupby([test.seed, test.origin]).agg(["sum", "count"]).to_numpy(dtype=float)
    pick = np.random.default_rng(0).integers(0, len(g), size=(n_boot, len(g)))
    cov = g[pick, 0].sum(axis=1) / g[pick, 1].sum(axis=1)
    return [round(float(q), 3) for q in np.quantile(cov, [0.025, 0.975])]


def study(datasets: dict[int, Dataset], horizons: tuple[int, ...] = (7, 14, 28), test_days: int = 180) -> dict[str, Any]:
    names = ("current_fixed", "pooled_quantiles", "by_intermittence", "by_class")
    out: dict[str, Any] = {"report_only": True, "seeds": sorted(datasets), "method": FALLBACK, "nominal_coverage": 1 - ALPHA, "test_days": test_days, "horizons": {}}
    for h in horizons:
        trains, tests = [], []
        for seed, ds in datasets.items():
            r = residuals(ds.demand, h)
            r["cls"] = r.med_id.map(ds.catalog.set_index("med_id")["class"].astype(str))
            r["seed"] = seed
            start = ds.demand.date.max() - pd.Timedelta(days=test_days)
            trains.append(r[r.target_end < start]); tests.append(r[r.origin >= start])
        train, test = pd.concat(trains, ignore_index=True), pd.concat(tests, ignore_index=True)
        y = test.y.to_numpy()
        bounds = {n: _bounds(n, train, test) for n in names}
        block = {"n_fit": int(len(train)), "n_origin_dates": int(test.groupby(["seed", "origin"]).ngroups), "overall": {}, "intermittent": {}, "regular": {}, "by_class": {}}
        for n, (lo, hi) in bounds.items():
            block["overall"][n] = {**_score(y, lo, hi), "coverage_95_range": _date_bootstrap(test, lo, hi)}
            for label, mask in (("intermittent", test.intermittent.to_numpy()), ("regular", ~test.intermittent.to_numpy())):
                if mask.any():
                    block[label][n] = _score(y[mask], lo[mask], hi[mask])
            for c in sorted(test.cls.unique()):
                mask = (test.cls == c).to_numpy()
                block["by_class"].setdefault(c, {})[n] = _score(y[mask], lo[mask], hi[mask])
        block["fitted_pooled_z"] = [round(v, 3) for v in fit(train)]
        out["horizons"][str(h)] = block
    return out


def _with_unrecorded_days(ds: Dataset, seed: int, share: float = 0.1) -> Dataset:
    keep = np.random.default_rng(seed).random(len(ds.demand)) >= share
    return type(ds)(**{**vars(ds), "demand": ds.demand[keep]})


def scenarios() -> dict[str, dict[int, Dataset]]:
    default = {s: generate(seed=s) for s in SEEDS}
    return {"default": default,
            "with_slow_movers": {s: generate(seed=s, slow_movers=6) for s in SEEDS},
            "ten_percent_unrecorded": {s: _with_unrecorded_days(d, s) for s, d in default.items()}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    out = Path(ap.parse_args().out)
    result = {name: study(datasets) for name, datasets in scenarios().items()}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    for name, r in result.items():
        for h, b in r["horizons"].items():
            for n, v in b["overall"].items():
                print(name, h, n, v["n"], v["coverage"], v["mean_width"], v["interval_score"], v["coverage_95_range"], v["below"], v["above"])
            for n, v in b["intermittent"].items():
                print(name, h, "intermittent", n, v["n"], v["coverage"], v["mean_width"], v["interval_score"])
            print(name, h, "z", b["fitted_pooled_z"], "by_class", {c: (v["current_fixed"]["coverage"], v["pooled_quantiles"]["coverage"], v["by_class"]["coverage"]) for c, v in b["by_class"].items()})


if __name__ == "__main__":
    main()
