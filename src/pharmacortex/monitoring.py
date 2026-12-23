"""Report-only monitoring of the served forecasts over past windows.

For each past 28-day window it recomputes, from the current data, the forecasts the active router would have served at non-overlapping origins (causal: only data up to the
origin) with the same point and interval formulas the API uses, and compares them with the demand recorded afterwards. A plain 28-day moving average is scored on the same
series and origins, as a point of comparison; it cannot by itself separate a data change from a model problem. Data completeness is reported beside the
errors, and a target period with any unrecorded day is excluded and counted, never read as zero. A recorded target with no finite forecast (too little recent data) is
counted separately as unforecastable; the forecast endpoint shows 0 in that case, which this view does not score. There are no thresholds, alerts or verdicts, and nothing is written,
retrained or promoted."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .forecast_eval import forecast_with

WINDOW_DAYS = 28
MIN_HISTORY = 56          # days before the first origin of a window, the same warm-up the evaluation uses
REFERENCE = "ma28"
LIMITATIONS = [
    "Report only: there is no threshold, alert or verdict, and nothing is retrained, promoted or changed by this view.",
    "These are not out-of-sample results. The active configuration may have been selected and its intervals calibrated on data that overlaps these windows.",
    "Forecasts are recomputed from today's data, so a later correction of a past record changes the window it falls in; this is not a log of what was shown at the time.",
    "Few origins per window: differences between windows are noisy. A rise in both errors suggests the data changed; a rise only in the active model can also be a data change that its method adapts to slowly.",
    "Today's active configuration is applied to every window, including windows from before it was promoted.",
    "Unrecorded days in the history change the forecasts themselves (for example missing weekends raise or lower the level); see the completeness before each window.",
    "Synthetic data: nothing here is evidence of real-world accuracy.",
]


def _score(actual: np.ndarray, point: np.ndarray, lo: np.ndarray | None = None, hi: np.ndarray | None = None) -> dict[str, Any]:
    n, total = int(len(actual)), float(actual.sum()) if len(actual) else 0.0
    out: dict[str, Any] = {"n": n, "wape": round(float(np.abs(point - actual).sum() / total), 4) if total > 0 else None,
                           "bias": round(float((point - actual).sum() / total), 4) if total > 0 else None}
    if lo is not None and hi is not None:
        out["interval_coverage"] = round(float(((actual >= lo) & (actual <= hi)).mean()), 3) if n else None
    return out


def _demand_level(W: pd.DataFrame) -> dict[str, Any]:
    """Recent 28-day mean demand of each series relative to its mean over the 182 days before (descriptive only)."""
    recent, before = W.iloc[-WINDOW_DAYS:], W.iloc[-(WINDOW_DAYS + 182):-WINDOW_DAYS]
    def by_weekday(part: pd.DataFrame) -> pd.Series:     # mean of the seven weekday means, NaN unless every weekday was recorded at least once
        return part.groupby(part.index.day_of_week).mean().reindex(range(7)).mean(skipna=False)

    now, then = by_weekday(recent), by_weekday(before)
    ok = (recent.count() >= 14) & (before.count() >= 91) & now.notna() & (then > 0)
    ratios = (now[ok] / then[ok]).to_numpy(dtype=float)
    return {"series_compared": int(ok.sum()), "series_not_comparable": int((~ok).sum()),
            "ratio_quartiles": [round(float(q), 3) for q in np.quantile(ratios, [0.25, 0.5, 0.75])] if len(ratios) else None,
            "meaning": "mean demand of the last 28 days divided by that of the 182 days before, per series, weekday by weekday; 1.0 is unchanged"}


def forecast_report(W: pd.DataFrame, classes: dict[str, str], cfg: dict[str, Any], windows: int = 6, series: list[tuple[str, str]] | None = None,
                    as_of: pd.Timestamp | None = None) -> dict[str, Any]:
    """`W`: dates x (location, medication) daily demand; `classes`: med_id -> category; `cfg`: the active router configuration."""
    # Every expected series and day up to the data date is a row or column, so a series or trailing days with no records at all count as missing.
    W = W.reindex(index=pd.date_range(W.index[0], as_of if as_of is not None else W.index[-1]), columns=pd.MultiIndex.from_tuples(series) if series else W.columns)
    h = int(cfg["horizon_days"])
    per_window = max(WINDOW_DAYS // h, 1)
    end = len(W) - 1
    plans = []                                                            # newest first: (window end index, origin indices)
    for k in range(windows):
        last = end - WINDOW_DAYS * k
        origins = [last - h * j for j in range(per_window, 0, -1)]
        if origins[0] < MIN_HISTORY:
            break
        plans.append((last, origins))
    base = {"horizon_days": h, "window_days": WINDOW_DAYS, "reference_method": REFERENCE, "limitations": LIMITATIONS, "demand_level": _demand_level(W)}
    if not plans:
        return {**base, "windows": [], "by_class": {}, "note": "not enough history for one window"}

    routes = {key: cfg["routes"].get(classes[key[1]], cfg["fallback"]) for key in W.columns}
    frames: dict[str, pd.DataFrame] = {}
    for method in {r["method"] for r in routes.values()} | {REFERENCE}:
        cols = list(W.columns) if method == REFERENCE else [k for k in W.columns if routes[k]["method"] == method]
        frames[method] = forecast_with(method, W[cols], h)
    served = pd.concat([frames[routes[k]["method"]][k] for k in W.columns], axis=1)
    served.columns = W.columns
    served = served.clip(lower=0)
    reference = frames[REFERENCE][W.columns].clip(lower=0)
    spread = np.sqrt(served.clip(lower=0.5))
    z_lo = np.array([routes[k]["z_lo"] for k in W.columns]); z_hi = np.array([routes[k]["z_hi"] for k in W.columns])
    lower = (served + spread * z_lo).clip(lower=0)
    upper = served + spread * z_hi
    actual = _targets(W, h)

    cls = np.array([classes[k[1]] for k in W.columns])
    rows: list[dict[str, Any]] = []
    pooled: dict[str, list[tuple[np.ndarray, np.ndarray, np.ndarray]]] = {}
    for last, origins in reversed(plans):                                  # oldest first
        a, p, r = actual.iloc[origins].to_numpy(dtype=float), served.iloc[origins].to_numpy(dtype=float), reference.iloc[origins].to_numpy(dtype=float)
        lo, hi = lower.iloc[origins].to_numpy(dtype=float), upper.iloc[origins].to_numpy(dtype=float)
        recorded_target = np.isfinite(a)
        use = recorded_target & np.isfinite(p) & np.isfinite(r)
        span = W.iloc[last - WINDOW_DAYS + 1:last + 1]
        expected = int(span.shape[0] * span.shape[1])
        recorded = int(span.count().sum())
        inputs = W.iloc[max(last - 2 * WINDOW_DAYS + 1, 0):last - WINDOW_DAYS + 1]      # the 28 days before the first origin (some methods also read further back)
        rows.append({"first_target_day": str(span.index[0].date()), "last_target_day": str(span.index[-1].date()),
                     "data": {"completeness": round(recorded / expected, 4) if expected else None, "missing_series_days": expected - recorded,
                              "input_completeness": round(int(inputs.count().sum()) / inputs.size, 4) if inputs.size else None},
                     "active": {**_score(a[use], p[use], lo[use], hi[use]), "excluded": int((~recorded_target).sum()), "unforecastable": int((recorded_target & ~use).sum())},
                     "reference": _score(a[use], r[use])})
        for c in np.unique(cls):
            m = use & (cls == c)[None, :]
            pooled.setdefault(str(c), []).append((a[m], p[m], r[m]))
    by_class = {}
    for c, parts in sorted(pooled.items()):
        a, p, r = (np.concatenate([x[i] for x in parts]) for i in range(3))
        by_class[c] = {"active": _score(a, p), "reference": _score(a, r)}
    return {**base, "windows": rows, "by_class": by_class, "note": None}


def _targets(W: pd.DataFrame, h: int) -> pd.DataFrame:
    """Mean demand over the h days after each date (NaN unless every one of them was recorded): the target definition of the forecast evaluation."""
    return W[::-1].rolling(h, min_periods=h).mean()[::-1].shift(-1)
