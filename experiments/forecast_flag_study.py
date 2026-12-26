"""Warn or withhold? What a simple change flag would catch in 28-day forecasts (development, synthetic, report only).

    python experiments/forecast_flag_study.py [--out docs/results/forecast_flag_development.json]

The flag: a series' mean daily demand over the last 28 days is at least `ratio` times its mean over the 182 days before them. It uses records available on the day
of the forecast. Both ratios below were fixed before the first run and neither is selected afterwards. Data, forecast and ranges are those of
long_range_recalibration_study (seeds 9211-9213); no validation, hold-out or sealed seed is used."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import long_range_recalibration_study as study  # noqa: E402

RATIOS, RECENT, BASE = (1.5, 2.0), 28, 182
METHODS = ("frozen", "adaptive")


def flagged(records: np.ndarray, origins: list[int], ratio: float) -> np.ndarray:
    """[origin, series] True where recent demand is `ratio` times the longer average before it. `records` [day, series]; day t and earlier only."""
    out = np.zeros((len(origins), records.shape[1]), bool)
    for k, t in enumerate(origins):
        recent = np.nanmean(records[t - RECENT + 1:t + 1], axis=0)
        before = np.nanmean(records[t - RECENT - BASE + 1:t - RECENT + 1], axis=0)
        out[k] = recent >= ratio * np.maximum(before, 1 / BASE)
    return out


def split(low: np.ndarray, high: np.ndarray, actual: np.ndarray, flag: np.ndarray) -> dict[str, float | None]:
    ok = np.isfinite(low) & np.isfinite(actual)
    y, lo, hi, f = actual[ok], low[ok], high[ok], flag[ok]
    missed, short = (y < lo) | (y > hi), np.maximum(y - hi, 0)

    def share(part: float, whole: float) -> float | None:
        return round(float(part / whole), 4) if whole else None

    return {"n": int(ok.sum()), "flagged_share": share(f.sum(), ok.sum()), "coverage_flagged": share((~missed & f).sum(), f.sum()),
            "coverage_unflagged": share((~missed & ~f).sum(), (~f).sum()), "misses_in_flagged_share": share((missed & f).sum(), missed.sum()),
            "shortage_misses_in_flagged_share": share(((y > hi) & f).sum(), (y > hi).sum()),
            "above_flagged": share(((y > hi) & f).sum(), f.sum()), "below_flagged": share(((y < lo) & f).sum(), f.sum()),
            "above_unflagged": share(((y > hi) & ~f).sum(), (~f).sum()), "below_unflagged": share(((y < lo) & ~f).sum(), (~f).sum()),
            "short_units_in_flagged_share": share(short[f].sum(), short.sum())}


def intervals(low: np.ndarray, high: np.ndarray, actual: np.ndarray, flag: np.ndarray, draws: int = 2000) -> dict[str, list[float]]:
    """95 % intervals from resampling whole series (windows of one series overlap, so single forecasts are not independent).
    coverage_difference: flagged minus not flagged. catch_minus_flagged_share: misses caught minus what a random flag of the same size would catch.
    shortage_catch_minus_flagged_share: the same for misses above the range only. The seeds and the fitted ranges are held fixed."""
    ok = np.isfinite(low) & np.isfinite(actual)
    missed = ok & ((actual < low) | (actual > high))
    short = ok & (actual > high)
    counts = np.stack([ok.sum(0), (ok & flag).sum(0), missed.sum(0), (missed & flag).sum(0), short.sum(0), (short & flag).sum(0)])        # [6, series]
    rng = np.random.default_rng(0)
    pick = rng.integers(0, ok.shape[1], (draws, ok.shape[1]))
    n, f, miss, both, above, caught = counts[:, pick].sum(2).astype(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        found = {"coverage_difference": (f - both) / f - ((n - f) - (miss - both)) / (n - f), "catch_minus_flagged_share": both / miss - f / n,
                 "shortage_catch_minus_flagged_share": caught / above - f / n}
    return {k: [round(float(x), 4) for x in np.nanquantile(v, [0.025, 0.975])] for k, v in found.items()}


def run() -> dict:
    origins = list(range(study.change.TEST_FROM, study.change.DAYS - study.H, study.STEP))
    out: dict = {"horizon_days": study.H, "nominal": study.NOMINAL, "seeds": list(study.change.SEEDS), "recent_days": RECENT, "base_days": BASE, "scenarios": {}, "by_timing": {}}
    for scenario in study.SCENARIOS:
        actuals, flags, changes = [], {r: [] for r in RATIOS}, []
        parts: dict[str, list] = {m: [] for m in METHODS}
        for seed in study.change.SEEDS:
            records, truth = study.series_of(seed, scenario)
            forecast = study.change.forecasts(pd.DataFrame(records, index=study.change.DATES), study.H)["served_fallback"]
            actuals.append(study.change.totals(truth, study.H)[origins])
            changes.append(study.change.world(seed, "stable" if scenario == "censored" else scenario)["changed_from"])
            for r in RATIOS:
                flags[r].append(flagged(records, origins, r))
            for m in METHODS:
                parts[m].append(study.ranges(records, forecast, m, origins))
        actual = np.concatenate(actuals, axis=1)
        both = {m: tuple(np.concatenate([p[end] for p in parts[m]], axis=1) for end in (0, 1)) for m in METHODS}
        flag = {r: np.concatenate(flags[r], axis=1) for r in RATIOS}
        out["scenarios"][scenario] = {str(r): {m: {**split(*both[m], actual, flag[r]), **intervals(*both[m], actual, flag[r])} for m in METHODS} for r in RATIOS}
        if changes[0] is not None:
            when = study.phase(np.array(origins), np.concatenate(changes))
            made_after = np.isin(when, study.PHASES[2:])
            keep = {**{name: when == name for name in study.PHASES}, "all made after": made_after}
            out["by_timing"][scenario] = {name: split(*both["frozen"], np.where(k, actual, np.nan), flag[RATIOS[0]]) for name, k in keep.items()}
            out["after_change"] = out.get("after_change", {}) | {scenario: intervals(*both["frozen"], np.where(made_after, actual, np.nan), flag[RATIOS[0]])}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    result = run()
    if a.out:
        a.out.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8", newline="\n")
    for name, row in result["scenarios"].items():
        for r, methods in row.items():
            for m, v in methods.items():
                print(f"{name:10} x{r} {m:8} flagged {v['flagged_share']} cover flagged {v['coverage_flagged']} other {v['coverage_unflagged']} "
                      f"misses caught {v['misses_in_flagged_share']} shortfall caught {v['short_units_in_flagged_share']}")
