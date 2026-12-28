"""Report-only: why does a recalibrated interval cover the respiratory class so much worse? Development seeds only; nothing in the application changes.

    python -m evals.interval_coverage_diagnosis --out docs/results/interval_coverage_diagnosis.json

It separates four explanations on the same residuals as evals/interval_calibration.py: a shift of the residuals' centre (forecast bias), a wider spread, the season the
test window happens to fall in, and the forecasting method. The "centred" figure subtracts the TEST window's own mean residual, which no forecaster could know: it is a
diagnostic of how much of a shortfall comes from bias, not a candidate."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from pharmacortex.forecast_eval import forecast_with
from pharmacortex.synth import Dataset, generate

from . import interval_calibration as ic

CANDIDATES = ("current_fixed", "pooled_quantiles", "by_class")


def labelled(datasets: dict[int, Dataset], h: int) -> pd.DataFrame:
    frames = []
    for seed, ds in datasets.items():
        r = ic.residuals(ds.demand, h)
        r["cls"] = r.med_id.map(ds.catalog.set_index("med_id")["class"].astype(str))
        r["seed"] = seed
        frames.append(r)
    return pd.concat(frames, ignore_index=True)


def shape(frame: pd.DataFrame) -> dict[str, Any]:
    """Centre and spread of the standardised residuals (actual - forecast) / sqrt(forecast)."""
    return {"n": int(len(frame)), "series": int(frame.groupby(["seed", "location_id", "med_id"]).ngroups), "mean_z": round(float(frame.z.mean()), 3),
            "sd_z": round(float(frame.z.std()), 3), "q10": round(float(frame.z.quantile(0.1)), 3), "q90": round(float(frame.z.quantile(0.9)), 3)}


def coverage(frame: pd.DataFrame, zlo: float, zhi: float, shift: float = 0.0) -> float | None:
    if not len(frame):
        return None
    z = frame.z - shift
    return round(float(((z >= zlo) & (z <= zhi)).mean()), 3)          # the floor at zero demand only matters below the interval and is ignored here


def decompose(train: pd.DataFrame, test: pd.DataFrame, cls: str) -> dict[str, Any]:
    pooled = ic.fit(train)
    mine_train, mine_test = train[train.cls == cls], test[test.cls == cls]
    return {"fit_window": shape(mine_train), "test_window": shape(mine_test), "others_test_window": shape(test[test.cls != cls]),
            "pooled_coverage": coverage(mine_test, *pooled), "pooled_coverage_centred_on_test": coverage(mine_test, *pooled, shift=float(mine_test.z.mean())),
            "own_class_coverage": coverage(mine_test, *ic.fit(mine_train))}


def rolling_blocks(r: pd.DataFrame, cls: str, block_days: int = 91, blocks: int = 4) -> list[dict[str, Any]]:
    """Consecutive windows over the last year, each fitted only on targets that ended before it."""
    end = r.origin.max()
    out = []
    for k in range(blocks, 0, -1):
        start, stop = end - pd.Timedelta(days=block_days * k), end - pd.Timedelta(days=block_days * (k - 1))
        train, test = r[r.target_end < start], r[(r.origin > start) & (r.origin <= stop)]
        mine = test[test.cls == cls]
        out.append({"from": str(start.date()), "to": str(stop.date()), "n": int(len(mine)), "mean_z": round(float(mine.z.mean()), 3),
                    "current_fixed": coverage(mine, *ic.FIXED_Z), "pooled_quantiles": coverage(mine, *ic.fit(train)), "by_class": coverage(mine, *ic.fit(train[train.cls == cls])),
                    "other_classes_pooled": coverage(test[test.cls != cls], *ic.fit(train))})
    return out


def method_bias(datasets: dict[int, Dataset], cls: str, h: int, test_days: int, methods: tuple[str, ...] = ("robust_ma28", "ma28", "snaive_364")) -> dict[str, Any]:
    """Mean standardised residual and spread of other forecasters on the same test origins."""
    from pharmacortex import forecast as fc
    out: dict[str, Any] = {}
    for method in methods:
        values: list[float] = []
        for ds in datasets.values():
            W = fc.wide_demand(ds.demand)
            W = W.reindex(pd.date_range(W.index[0], W.index[-1]))
            meds = set(ds.catalog[ds.catalog["class"].astype(str) == cls].med_id)
            keys = [k for k in W.columns if k[1] in meds]
            F = forecast_with(method, W[keys], h).clip(lower=0)
            Y = W[keys][::-1].rolling(h, min_periods=h).mean()[::-1].shift(-1)
            origins = [t for t in W.index[56:-h][::h] if t >= W.index[-1] - pd.Timedelta(days=test_days)]
            z = ((Y - F) / np.sqrt(F.clip(lower=0.5))).loc[origins].to_numpy(dtype=float)
            values += z[np.isfinite(z)].tolist()
        a = np.array(values)
        out[method] = {"n": len(a), "mean_z": round(float(a.mean()), 3), "sd_z": round(float(a.std(ddof=1)), 3)}
    return out


def study(datasets: dict[int, Dataset], cls: str = "respiratory", horizons: tuple[int, ...] = (7, 28), test_days: int = 180) -> dict[str, Any]:
    out: dict[str, Any] = {"report_only": True, "class": cls, "seeds": sorted(datasets), "horizons": {}}
    for h in horizons:
        r = labelled(datasets, h)
        start = next(iter(datasets.values())).demand.date.max() - pd.Timedelta(days=test_days)
        train, test = r[r.target_end < start], r[r.origin >= start]
        out["horizons"][str(h)] = {"decomposition": decompose(train, test, cls), "rolling_quarters": rolling_blocks(r, cls), "rolling_quarters_by_class": {c: rolling_blocks(r, c) for c in sorted(r.cls.unique())}, "methods": method_bias(datasets, cls, h, test_days)}
    return out


def without_season(seeds: tuple[int, ...], cls: str) -> dict[int, Dataset]:
    """The same generator with the class's winter amplitude set to zero. One parameter changes (random draws shift with it, since all series share one stream), so a difference in the results is due to the season in this generator."""
    from pharmacortex import synth
    original = synth.CLASSES[cls]
    synth.CLASSES[cls] = (0.0, original[1])
    try:
        return {s: generate(seed=s) for s in seeds}
    finally:
        synth.CLASSES[cls] = original


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    out = Path(ap.parse_args().out)
    result = study({s: generate(seed=s) for s in ic.SEEDS})
    result["ablation_no_season"] = study(without_season(ic.SEEDS, "respiratory"))["horizons"]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
