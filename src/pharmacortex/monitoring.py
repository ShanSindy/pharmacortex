"""Report-only monitoring of the served forecasts over past windows.

For each past 28-day window it recomputes, from the current data, the forecasts the active router would have served at non-overlapping origins (causal: only data up to the
origin) with the same point and interval formulas the API uses, and compares them with the demand recorded afterwards. A plain 28-day moving average is scored on the same
series and origins, as a point of comparison; it cannot by itself separate a data change from a model problem. Data completeness is reported beside the
errors, and a target period with any unrecorded day is excluded and counted, never read as zero. A recorded target with no finite forecast (too little recent data) is
counted separately as unforecastable and is not scored. There are no thresholds, alerts or verdicts, and nothing is written,
retrained or promoted."""
from __future__ import annotations

import hashlib
from typing import Any

import numpy as np
import pandas as pd

from .forecast_eval import forecast_with

WINDOW_DAYS = 28
MIN_HISTORY = 56          # days before the first origin of a window, the same warm-up the evaluation uses
REFERENCE = "ma28"
NOMINAL_COVERAGE = 0.8    # what the served bounds are labelled as; the interval score penalises a miss by 2 / (1 - nominal) per unit
MIN_SCALE_PAIRS = 28
LARGEST_SERIES = 5
ADI_LIMIT, CV2_LIMIT = 1.32, 0.49     # the Syntetos-Boylan cut-offs: mean days between demands, and squared variation of the demand sizes
MIN_DEMAND_DAYS = 8                   # fewer days with demand than this are not enough to describe a pattern
PATTERNS = ("smooth", "erratic", "intermittent", "lumpy", "not classified")
LIMITATIONS = [
    "Report only: there is no threshold, alert or verdict, and nothing is retrained, promoted or changed by this view.",
    "These are not out-of-sample results. The active configuration may have been selected and its intervals calibrated on data that overlaps these windows.",
    "Forecasts are recomputed from today's data, so a later correction of a past record changes the window it falls in; this is not a log of what was shown at the time.",
    "Few origins per window: differences between windows are noisy. A rise in both errors suggests the data changed; a rise only in the active model can also be a data change that its method adapts to slowly.",
    "Today's active configuration is applied to every window, including windows from before it was promoted.",
    "Unrecorded days in the history change the forecasts themselves (for example missing weekends raise or lower the level); see the completeness before each window.",
    "Demand pattern is fixed from the days before the oldest window (cut-offs: 1.32 days between demands, squared size variation 0.49). Percentage error is unstable where demand is sparse.",
    "A pattern label reflects season and one-off spikes as well as day-to-day variation, and a pattern can be mostly one medication group: a difference between patterns is not shown to be caused by the pattern.",
    "Synthetic data: nothing here is evidence of real-world accuracy.",
]


def _score(actual: np.ndarray, point: np.ndarray, lo: np.ndarray | None = None, hi: np.ndarray | None = None) -> dict[str, Any]:
    n, total = int(len(actual)), float(actual.sum()) if len(actual) else 0.0
    out: dict[str, Any] = {"n": n, "wape": round(float(np.abs(point - actual).sum() / total), 4) if total > 0 else None,
                           "bias": round(float((point - actual).sum() / total), 4) if total > 0 else None}
    out["mae"] = round(float(np.abs(point - actual).mean()), 4) if n else None
    if lo is not None and hi is not None:
        miss = np.maximum(lo - actual, 0) + np.maximum(actual - hi, 0)
        out["interval_coverage"] = round(float(((actual >= lo) & (actual <= hi)).mean()), 3) if n else None
        out["interval_width"] = round(float((hi - lo).mean()), 3) if n else None
        out["interval_score"] = round(float((hi - lo + 2 / (1 - NOMINAL_COVERAGE) * miss).mean()), 3) if n else None
    return out


def _scales(W: pd.DataFrame, h: int, before: int) -> np.ndarray:
    """Per series, the mean absolute error of forecasting the next h days by the mean of the last h, over targets that end before row `before`. NaN when there
    are too few pairs or that rule never erred: a scaled error is then undefined. Fixed before the oldest window, so a change inside the windows cannot move it."""
    past = W.rolling(h, min_periods=h).mean()
    errors = (_targets(W, h) - past).abs().iloc[: max(before - h, 0)]
    scale = errors.mean()
    return np.where((errors.count() >= MIN_SCALE_PAIRS) & (scale > 1e-12), scale, np.nan)


def _demand_patterns(W: pd.DataFrame, before: int) -> np.ndarray:
    """Each series' demand pattern from the recorded days before row `before` only, so nothing inside the scored windows can move a series between groups."""
    past = W.iloc[:before]
    sizes = past.where(past > 0)
    demand_days = sizes.count()
    adi = past.count() / demand_days.where(demand_days > 0)
    cv2 = (sizes.std(ddof=0) / sizes.mean()) ** 2
    sporadic, variable = adi >= ADI_LIMIT, cv2 >= CV2_LIMIT
    names = np.select([sporadic & variable, sporadic, variable], ["lumpy", "intermittent", "erratic"], "smooth")
    return np.where(demand_days >= MIN_DEMAND_DAYS, names, "not classified")


def _series_errors(absolute: np.ndarray, scale: np.ndarray) -> np.ndarray:
    """Each series' mean absolute error (rows: origins, NaN where not scored) divided by its scale; NaN when either is undefined."""
    n = np.isfinite(absolute).sum(axis=0)
    mae = np.where(n > 0, np.nansum(absolute, axis=0) / np.maximum(n, 1), np.nan)
    return mae / scale


def _scaled(absolute: np.ndarray, scale: np.ndarray) -> dict[str, Any]:
    values = _series_errors(absolute, scale)
    ok = np.isfinite(values)
    return {"median_scaled_error": round(float(np.median(values[ok])), 3) if ok.any() else None,   # the median: one series with a near-zero scale cannot set it
            "scaled_series": int(ok.sum()), "scaled_undefined": int((~ok).sum())}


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
    base = {"horizon_days": h, "nominal_coverage": NOMINAL_COVERAGE, "window_days": WINDOW_DAYS, "reference_method": REFERENCE, "limitations": LIMITATIONS, "demand_level": _demand_level(W)}
    if not plans:
        return {**base, "windows": [], "by_class": {}, "by_pattern": {}, "series": None, "note": "not enough history for one window"}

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
    pooled: dict[str, list[tuple[np.ndarray, ...]]] = {}
    missing_by_class: dict[str, dict[str, int]] = {}
    scale = _scales(W, h, plans[-1][1][0] + 1)                              # rows up to and including the oldest window's first origin
    absolute: list[np.ndarray] = []
    absolute_ref: list[np.ndarray] = []
    scored: list[tuple[np.ndarray, ...]] = []                               # per window: actual, point, reference, low, high, usable
    for last, origins in reversed(plans):                                  # oldest first
        a, p, r = actual.iloc[origins].to_numpy(dtype=float), served.iloc[origins].to_numpy(dtype=float), reference.iloc[origins].to_numpy(dtype=float)
        lo, hi = lower.iloc[origins].to_numpy(dtype=float), upper.iloc[origins].to_numpy(dtype=float)
        recorded_target = np.isfinite(a)
        use = recorded_target & np.isfinite(p) & np.isfinite(r)
        span = W.iloc[last - WINDOW_DAYS + 1:last + 1]
        expected = int(span.shape[0] * span.shape[1])
        recorded = int(span.count().sum())
        scored.append((a, p, r, lo, hi, use))
        absolute.append(np.where(use, np.abs(p - a), np.nan)); absolute_ref.append(np.where(use, np.abs(r - a), np.nan))
        inputs = W.iloc[max(last - 2 * WINDOW_DAYS + 1, 0):last - WINDOW_DAYS + 1]      # the 28 days before the first origin (some methods also read further back)
        rows.append({"first_target_day": str(span.index[0].date()), "last_target_day": str(span.index[-1].date()),
                     "data": {"completeness": round(recorded / expected, 4) if expected else None, "missing_series_days": expected - recorded,
                              "input_completeness": round(int(inputs.count().sum()) / inputs.size, 4) if inputs.size else None},
                     "active": {**_score(a[use], p[use], lo[use], hi[use]), **_scaled(absolute[-1], scale), "excluded": int((~recorded_target).sum()), "unforecastable": int((recorded_target & ~use).sum())},
                     "reference": {**_score(a[use], r[use]), **_scaled(absolute_ref[-1], scale)}})
        groups: dict[str, dict[str, Any]] = {}            # pooled figures can hide a group getting worse, or losing its data, in one window
        for c in np.unique(cls):
            mine = (cls == c)[None, :]
            m = use & mine
            pooled.setdefault(str(c), []).append((a[m], p[m], r[m], lo[m], hi[m]))
            gaps = {"excluded": int((~recorded_target & mine).sum()), "unforecastable": int((recorded_target & ~use & mine).sum())}
            missing_by_class.setdefault(str(c), {"excluded": 0, "unforecastable": 0})
            for gap, count in gaps.items():
                missing_by_class[str(c)][gap] += count
            groups[str(c)] = {**_score(a[m], p[m], lo[m], hi[m]), **gaps}
        rows[-1]["by_class"] = groups
    by_class = {}
    for c, parts in sorted(pooled.items()):
        a, p, r, lo, hi = (np.concatenate([x[i] for x in parts]) for i in range(5))
        by_class[c] = {"active": {**_score(a, p, lo, hi), **missing_by_class[c]}, "reference": _score(a, r)}
    a, p, r, lo, hi, use = (np.vstack([x[i] for x in scored]) for i in range(6))
    pattern = _demand_patterns(W, plans[-1][1][0] + 1)
    by_pattern = {}
    for name in PATTERNS:
        mine = pattern == name
        if not mine.any():
            continue
        m = use & mine[None, :]
        has_target = np.isfinite(a)
        gaps = {"excluded": int((~has_target & mine[None, :]).sum()), "unforecastable": int((has_target & ~use & mine[None, :]).sum())}   # as for the medication groups
        by_pattern[name] = {"series": int(mine.sum()), "medications": len({str(med) for _, med in W.columns[mine]}),
                            "active": {**_score(a[m], p[m], lo[m], hi[m]), **gaps}, "reference": _score(a[m], r[m])}
    return {**base, "windows": rows, "by_class": by_class, "by_pattern": by_pattern, "series": _series_summary(W.columns, np.vstack(absolute), np.vstack(absolute_ref), scale), "note": None}


def _series_summary(columns: pd.Index, absolute: np.ndarray, absolute_ref: np.ndarray, scale: np.ndarray) -> dict[str, Any]:
    """Spread of the scaled error over series, all windows together, and the series with the largest. Descriptive: a position in this list is not a verdict."""
    values, reference = _series_errors(absolute, scale), _series_errors(absolute_ref, scale)
    ok = np.isfinite(values)
    order = [i for i in np.argsort(-np.where(ok, values, -np.inf), kind="stable") if ok[i]][:LARGEST_SERIES]
    n = np.isfinite(absolute).sum(axis=0)
    return {"scored": int(ok.sum()), "scale_undefined": int((~np.isfinite(scale)).sum()), "no_scored_forecast": int((n == 0).sum()),
            "scaled_mae_quartiles": [round(float(q), 3) for q in np.quantile(values[ok], [0.25, 0.5, 0.75])] if ok.any() else None,
            "above_reference": int((values[ok] > reference[ok]).sum()),
            "scales_fingerprint": hashlib.sha256(np.nan_to_num(scale, nan=-1.0).round(9).tobytes()).hexdigest()[:16],
            "largest_scaled_error": [{"location_id": str(columns[i][0]), "med_id": str(columns[i][1]), "n": int(n[i]),
                                      "scaled_mae": round(float(values[i]), 3), "reference_scaled_mae": round(float(reference[i]), 3)} for i in order],
            "meaning": "a series' mean absolute error divided by the error of repeating its last week, measured before the oldest window; below 1 means smaller than that"}


def _targets(W: pd.DataFrame, h: int) -> pd.DataFrame:
    """Mean demand over the h days after each date (NaN unless every one of them was recorded): the target definition of the forecast evaluation."""
    return W[::-1].rolling(h, min_periods=h).mean()[::-1].shift(-1)
