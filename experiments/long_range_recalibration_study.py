"""Can 28-day ranges be kept honest by recalibrating them as outcomes arrive? (development, synthetic, report only)

    python experiments/long_range_recalibration_study.py [--out docs/results/long_range_recalibration_development.json]

Point forecast: the served fallback, unchanged. Only the range around it differs. A 28-day outcome is known 28 days after it was forecast, so a range made on day t
uses residuals from forecasts made on day t-28 or earlier, and nothing later. Seeds 9211-9213 and the generator of demand_change_study; no validation, hold-out or
sealed seed is used. Nothing is selected or promoted here, whatever the numbers show.

Questions, written before the first run:
  Q1 After a change in demand, how far below 80 % does the range built once (frozen) fall, and does recalibrating on arriving outcomes bring it back?
  Q2 What does that cost in width, and is the interval score (which charges width and misses together) better or worse?
  Q3 If the upper end were used as a 28-day stock level, how do shortfall and excess units change?
  Q4 When records are limited by stock (sales recorded as demand), can any recalibration on those records repair coverage of true demand?"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import demand_change_study as change  # noqa: E402  (puts src/ on the path)

H, NOMINAL, STEP, RECENT, GAMMA = 28, 0.8, 7, 182, 0.05
SCENARIOS = ("stable", "step_up", "step_down", "trend", "seasonal", "censored")
METHODS = ("frozen", "expanding", "recent", "adaptive")


def scaled(actual: np.ndarray, forecast: np.ndarray) -> np.ndarray:
    return (actual - forecast) / np.sqrt(np.maximum(forecast, 0.5))


def ranges(recorded: np.ndarray, forecast: np.ndarray, method: str, origins: list[int]) -> tuple[np.ndarray, np.ndarray]:
    """[origin, series] lower and upper ends. `recorded` [day, series] is what the records say; residuals are pooled over the series."""
    residual = scaled(change.totals(recorded, H), forecast)          # row s is resolved on day s + H
    low, high = np.full((len(origins), forecast.shape[1]), np.nan), np.full((len(origins), forecast.shape[1]), np.nan)
    alpha, made = 1 - NOMINAL, []                                     # made: (origin, row, z_low, z_high) still awaiting its outcome
    for k, t in enumerate(origins):
        if method == "adaptive":                                      # learn from the ranges whose 28 days have now passed
            while made and made[0][0] + H <= t:
                s, _, z_lo, z_hi = made.pop(0)
                seen = residual[s][np.isfinite(residual[s])]
                if len(seen):
                    alpha = float(np.clip(alpha + GAMMA * ((1 - NOMINAL) - np.mean((seen < z_lo) | (seen > z_hi))), 0.02, 0.6))
        last = change.TEST_FROM - H if method == "frozen" else t - H     # the last origin whose outcome may be used
        first = max(0, last - RECENT + 1) if method == "recent" else 0
        pool = residual[first:last + 1]
        pool = pool[np.isfinite(pool)]
        z_lo, z_hi = np.quantile(pool, [alpha / 2, 1 - alpha / 2])
        made.append((t, k, z_lo, z_hi))
        scale = np.sqrt(np.maximum(forecast[t], 0.5))
        low[k], high[k] = np.maximum(forecast[t] + z_lo * scale, 0), forecast[t] + z_hi * scale
    return low, high


def score(low: np.ndarray, high: np.ndarray, actual: np.ndarray) -> dict[str, float]:
    ok = np.isfinite(low) & np.isfinite(actual)
    lo, hi, y = low[ok], high[ok], actual[ok]
    alpha = 1 - NOMINAL
    winkler = (hi - lo) + 2 / alpha * (np.maximum(lo - y, 0) + np.maximum(y - hi, 0))
    return {"n": int(ok.sum()), "coverage": round(float(np.mean((y >= lo) & (y <= hi))), 4), "width": round(float(np.mean(hi - lo)), 3),
            "interval_score": round(float(np.mean(winkler)), 3), "short_units_at_upper": round(float(np.mean(np.maximum(y - hi, 0))), 3),
            "excess_units_at_upper": round(float(np.mean(np.maximum(hi - y, 0))), 3)}


def series_of(seed: int, scenario: str) -> tuple[np.ndarray, np.ndarray]:
    """(what the records say, true demand)."""
    if scenario == "censored":
        w = change.world(seed, "stable")
        return change.recorded(w, seed, "censored_as_demand"), w["demand"]
    w = change.world(seed, scenario)
    return w["observed"], w["demand"]


def run() -> dict:
    origins = list(range(change.TEST_FROM, change.DAYS - H, STEP))
    out: dict = {"horizon_days": H, "nominal": NOMINAL, "seeds": list(change.SEEDS), "origins": len(origins), "scenarios": {}}
    for scenario in SCENARIOS:
        parts: dict[str, list] = {m: [] for m in METHODS}
        actuals = []
        for seed in change.SEEDS:
            records, truth = series_of(seed, scenario)
            forecast = change.forecasts(pd.DataFrame(records, index=change.DATES), H)["served_fallback"]
            actuals.append(change.totals(truth, H)[origins])
            for m in METHODS:
                parts[m].append(ranges(records, forecast, m, origins))
        actual = np.concatenate(actuals, axis=1)
        out["scenarios"][scenario] = {m: score(np.concatenate([p[0] for p in parts[m]], axis=1), np.concatenate([p[1] for p in parts[m]], axis=1), actual) for m in METHODS}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    result = run()
    text = json.dumps(result, indent=1) + "\n"
    if a.out:
        a.out.write_text(text, encoding="utf-8", newline="\n")
    for name, row in result["scenarios"].items():
        for m, v in row.items():
            print(f"{name:10} {m:10} cover {v['coverage']:.3f} width {v['width']:7.2f} score {v['interval_score']:7.2f} short {v['short_units_at_upper']:6.2f} excess {v['excess_units_at_upper']:6.2f}")
