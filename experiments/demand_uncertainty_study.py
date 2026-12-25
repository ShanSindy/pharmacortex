"""How much of the error on sparse demand could any forecaster remove, and is a better uncertainty estimate worth more than a better average? (development, synthetic)

    python experiments/demand_uncertainty_study.py [--out docs/results/demand_uncertainty_development.json]

Follows `intermittent_demand_study.py` (same development seeds, series, origins and chronology). The generator is known, so the distribution of each future total
can be computed exactly: independent daily counts (negative binomial, a gamma-mixed Poisson of shape 0.4, for specialty items; Poisson for core items), with injected
spikes and outages at their overall rate. That
distribution is used only to score, never by a forecasting method. It gives the lowest expected value of each metric, which separates noise from model error.
Spikes are placed without replacement in the generator; treating days as independent is an approximation that the calibration check in the output tests."""
from __future__ import annotations

import argparse
import json
import math
import sys
from functools import cache
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
import intermittent_demand_study as base  # noqa: E402  (puts src/ on the path)

from pharmacortex import forecast as fc  # noqa: E402
from pharmacortex.synth import DAYS, generate  # noqa: E402

SHAPE = 0.4                                        # synth.generate: specialty demand is Poisson(mean * Gamma(0.4, 1/0.4))
ANOMALY_RATE = max(1, int(DAYS * 0.012)) / (DAYS - 45)
SPIKE_SHARE = 0.7
DAILY_MAX = 250
LEVELS = base.LEVELS
SERVICE_LEVELS = (0.7, 0.8, 0.9, 0.95, 0.98)
MEANS = ("ma28", "served_fallback", "history_mean", "sba_a0.03", "true_mean")
SPREADS = ("poisson", "fitted", "true")


@cache
def daily_pmf(mean: float, specialty: bool = True) -> np.ndarray:
    """Distribution of one day's recorded demand, days before the first possible anomaly aside."""
    k = np.arange(DAILY_MAX + 1)
    plain = stats.nbinom.pmf(k, SHAPE, SHAPE / (SHAPE + mean)) if specialty else stats.poisson.pmf(k, mean)
    plain[-1] += max(0.0, 1 - plain.sum())
    multipliers = 3 + 2 * (np.arange(200) + 0.5) / 200
    spiked = np.floor(np.maximum(np.outer(k, multipliers), mean + 8))             # max(demand * U(3,5), mean + 8), then truncated to a whole number
    spike = np.bincount(np.minimum(spiked, DAILY_MAX).astype(int).ravel(), weights=np.repeat(plain / len(multipliers), len(multipliers)), minlength=DAILY_MAX + 1)
    out = (1 - ANOMALY_RATE) * plain + ANOMALY_RATE * SPIKE_SHARE * spike
    out[0] += ANOMALY_RATE * (1 - SPIKE_SHARE)                                    # an outage records zero
    return out


def total_pmf(means: np.ndarray, specialty: bool = True) -> np.ndarray:
    out = np.array([1.0])
    for mean in means:
        out = np.convolve(out, daily_pmf(round(float(mean), 3), specialty))[: 2 * DAILY_MAX]
    return out / out.sum()


def quantile_of(pmf: np.ndarray, level: float) -> int:
    return int(min(np.searchsorted(np.cumsum(pmf), level - 1e-12), len(pmf) - 1))


def describe(pmf: np.ndarray) -> dict[str, float]:
    k = np.arange(len(pmf))
    mean = float(k @ pmf)
    median = quantile_of(pmf, 0.5)
    occurs = 1 - float(pmf[0])
    out = {"mean": mean, "variance": float((k - mean) ** 2 @ pmf), "median": median, "occurrence": occurs, "abs_dev_median": float(np.abs(k - median) @ pmf),
           "abs_dev_mean": float(np.abs(k - mean) @ pmf), "size_when_demand": mean / occurs}
    for level in LEVELS:
        out[f"pinball:{level}"] = float(base.pinball(k, np.full(len(pmf), quantile_of(pmf, level)), level) @ pmf)
    return out


def exact(frame: pd.DataFrame, truth: dict, h: int) -> tuple[pd.DataFrame, list[np.ndarray]]:
    """The exact predictive distribution behind every (series, origin) row."""
    pmfs = [total_pmf(truth[(r.seed, r.location_id, r.med_id)][r.t + 1:r.t + 1 + h], r.group == "specialty") for r in frame.itertuples()]
    return pd.DataFrame([describe(p) for p in pmfs], index=frame.index), pmfs


def decompose(frame: pd.DataFrame, ex: pd.DataFrame, names: list[str]) -> dict:
    """Expected scores under the true distribution. For a forecast f of the mean: E(Y-f)^2 = Var(Y) + (f - E[Y])^2."""
    expected = float(ex["mean"].sum())
    out: dict = {"expected_units_per_target": round(float(ex["mean"].mean()), 4), "realised_units_per_target": round(float(frame.y.mean()), 4),
                 "lowest_wape_any_forecast": round(float(ex.abs_dev_median.sum() / expected), 4), "expected_wape_of_true_mean": round(float(ex.abs_dev_mean.sum() / expected), 4),
                 "median_forecast_relative_bias": round(float((ex["median"] - ex["mean"]).sum() / expected), 4),
                 "noise_rmse_units": round(float(np.sqrt(ex.variance.mean())), 4),
                 # the true mean and median scored on the same outcomes as the methods: the like-for-like floor for a realised figure
                 "realised_wape_of_true_mean": round(float((ex["mean"] - frame.y).abs().sum() / frame.y.sum()), 4),
                 "realised_wape_of_true_median": round(float((ex["median"] - frame.y).abs().sum() / frame.y.sum()), 4), "methods": {}}
    for name in names:
        error = frame[f"p:{name}"] - ex["mean"]
        mse = float((error**2).mean())
        out["methods"][name] = {"rmse_from_true_mean_units": round(math.sqrt(mse), 4), "bias_units": round(float(error.mean()), 4),
                                "squared_bias": round(float(error.mean() ** 2), 4), "error_variance": round(float(error.var(ddof=0)), 4),
                                # each series' own average error, so that over- and under-forecast series do not cancel
                                "share_from_each_series_average_error": round(float((error.groupby([frame.seed, frame.location_id, frame.med_id]).transform("mean") ** 2).mean() / mse), 4),
                                "share_of_expected_squared_error_removable": round(mse / (mse + float(ex.variance.mean())), 4),
                                "realised_wape": round(float((frame[f"p:{name}"] - frame.y).abs().sum() / frame.y.sum()), 4),
                                "realised_rmse_units": round(float(np.sqrt(((frame[f"p:{name}"] - frame.y) ** 2).mean())), 4)}
    return out


def occurrence_and_size(frame: pd.DataFrame, ex: pd.DataFrame) -> dict:
    occurred = (frame.y > 0).astype(float)
    positive = frame.y > 0
    return {"share_with_demand": round(float(occurred.mean()), 4), "true_expected_share": round(float(ex.occurrence.mean()), 4),
            "brier_true_probability": round(float(((ex.occurrence - occurred) ** 2).mean()), 4),
            "brier_history_share": round(float(((frame["o:history"] - occurred) ** 2).mean()), 4), "brier_tsb": round(float(((frame["o:tsb"] - occurred) ** 2).mean()), 4),
            "size_mae_when_demand": {"true_conditional_mean": round(float((ex.size_when_demand[positive] - frame.y[positive]).abs().mean()), 4),
                                     **{n: round(float((frame[f"p:{n}"][positive] / frame["o:history"][positive].clip(lower=0.05) - frame.y[positive]).abs().mean()), 4)
                                        for n in ("history_mean", "sba_a0.03", "ma28")}}}


def spread_quantile(mean: np.ndarray, ratio: np.ndarray, level: float) -> np.ndarray:
    """Quantile of a count with this mean and variance-to-mean ratio: Poisson when there is no extra spread, otherwise negative binomial."""
    mean = np.clip(mean, 1e-9, None)
    over = ratio > 1.001
    size = mean / np.where(over, ratio - 1, 1)
    return np.where(over, stats.nbinom.ppf(level, size, size / (size + mean)), stats.poisson.ppf(level, mean))


def fitted_ratio(W: pd.DataFrame, h: int) -> pd.DataFrame:
    """Variance over mean of past h-day totals, past year, seen at each day."""
    past = W.rolling(h, min_periods=h).sum().rolling(365, min_periods=56)
    return (past.var() / past.mean()).replace([np.inf, -np.inf], np.nan).clip(lower=1).fillna(1)


def interval_scores(y: np.ndarray, lo: np.ndarray, hi: np.ndarray, levels: dict[float, np.ndarray]) -> dict:
    return {"central_80_coverage": round(float(((y >= lo) & (y <= hi)).mean()), 4), "central_80_width": round(float((hi - lo).mean()), 3),
            "pinball": {str(q): round(float(base.pinball(y, v, q).mean()), 4) for q, v in levels.items()},
            "share_at_or_below": {str(q): round(float((y <= v).mean()), 4) for q, v in levels.items()}}


def uncertainty(frame: pd.DataFrame, ex: pd.DataFrame, pmfs: list[np.ndarray], data: dict, h: int) -> dict:
    """Quantile scores when the average and the spread are chosen separately."""
    y = frame.y.to_numpy()
    ratios = np.array([data[r.seed]["ratio"][h][(r.location_id, r.med_id)].iloc[r.t] for r in frame.itertuples()])
    out: dict = {}
    for mean_name in MEANS:
        mean = (ex["mean"] if mean_name == "true_mean" else frame[f"p:{mean_name}"]).to_numpy()
        for spread in ("poisson", "fitted"):
            ratio = np.ones(len(y)) if spread == "poisson" else ratios
            values = {q: spread_quantile(mean, ratio, q) for q in LEVELS}
            out[f"{mean_name}+{spread}"] = interval_scores(y, values[0.1], values[0.9], values)
    values = {q: np.array([quantile_of(p, q) for p in pmfs], float) for q in LEVELS}
    out["true_distribution"] = interval_scores(y, values[0.1], values[0.9], values)
    return out


def stock(data: dict) -> list[dict]:
    """The stylised weekly order-up-to policy of the first study, with the average and the spread varied separately, over days 548-729."""
    totals: dict[tuple[str, str, float], dict[str, float]] = {}
    for d in data.values():
        W, ds = d["W"], d["ds"]
        catalog = ds.catalog.set_index("med_id")
        lead_of = ds.suppliers.set_index("supplier_id")["lead_mean"]
        cache: dict[int, tuple[dict, pd.DataFrame]] = {}
        for key in W.columns:
            item = catalog.loc[key[1]]
            lead = max(1, int(round(lead_of[item.supplier_id])))
            cover = base.REVIEW_DAYS + lead - 1
            if cover not in cache:
                cache[cover] = (base.point_forecasts(W, cover), fitted_ratio(W, cover))
            points, ratios = cache[cover]
            days = range(base.TEST_FROM, len(W))
            truth = d["truth"][key]
            # the order placed at day t covers the next `cover` days; past the end of the data the last day's average is carried forward
            padded = np.concatenate([truth, np.repeat(truth[-1], cover)])
            specialty = item["class"] == "specialty"
            pmfs = {t: total_pmf(padded[t + 1:t + 1 + cover], specialty) for t in [base.TEST_FROM - 1, *days] if (t - base.TEST_FROM) % base.REVIEW_DAYS == 0 or t == base.TEST_FROM - 1}
            true_mean = {t: float(np.arange(len(p)) @ p) for t, p in pmfs.items()}
            for level in SERVICE_LEVELS:
                true_q = np.zeros(len(days))
                for t, p in pmfs.items():
                    if t >= base.TEST_FROM:
                        true_q[t - base.TEST_FROM] = quantile_of(p, level)
                for mean_name in MEANS:
                    if mean_name == "true_mean":
                        mean = np.zeros(len(days))
                        for t, v in true_mean.items():
                            if t >= base.TEST_FROM:
                                mean[t - base.TEST_FROM] = v
                        before = true_mean[base.TEST_FROM - 1]
                    else:
                        mean = points[mean_name][key].iloc[base.TEST_FROM:].to_numpy(float)
                        before = float(points[mean_name][key].iloc[base.TEST_FROM - 1])
                    for spread in ("poisson", "fitted"):
                        ratio = np.ones(len(days)) if spread == "poisson" else ratios[key].iloc[base.TEST_FROM:].to_numpy(float)
                        opening = spread_quantile(np.array([before]), np.ones(1) if spread == "poisson" else ratios[key].iloc[[base.TEST_FROM - 1]].to_numpy(float), level)[0]
                        _add(totals, (mean_name, spread, level), W[key], spread_quantile(mean, ratio, level), lead, item, float(opening))
                _add(totals, ("true_mean", "true", level), W[key], true_q, lead, item, float(quantile_of(pmfs[base.TEST_FROM - 1], level)))
    return [{"mean": m, "spread": s, "level": q, "fill_rate": round(a["served"] / a["demanded"], 4), "stockout_share_of_demand_days": round(a["stockout_days"] / a["demand_days"], 4),
             "mean_units_on_hand_per_item": round(a["mean_on_hand"] / a["items"], 3), "expired_units": int(a["expired"]), "expired_cost": round(a["expired_cost"], 2),
             "mean_stock_value": round(a["stock_cost"], 2)} for (m, s, q), a in sorted(totals.items())]


def _add(totals: dict, arm: tuple, demand: pd.Series, up_to: np.ndarray, lead: int, item: pd.Series, opening: float) -> None:
    out = base.simulate(demand.iloc[base.TEST_FROM:].to_numpy(float), up_to, lead, base.REVIEW_DAYS, int(item.shelf_life_days * base.SHELF_FRACTION), opening)
    out["expired_cost"] = out["expired"] * item.unit_cost
    out["stock_cost"] = out["mean_on_hand"] * item.unit_cost
    agg = totals.setdefault(arm, {})
    for key, value in out.items():
        agg[key] = agg.get(key, 0.0) + value
    agg["items"] = agg.get("items", 0) + 1


def at_fill_rate(rows: list[dict], target: float) -> dict[str, dict[str, float] | None]:
    """Stock and expiry each combination needs for the same fill rate, by straight-line interpolation between tested levels; null if the target is outside them."""
    out: dict = {}
    for arm in sorted({(r["mean"], r["spread"]) for r in rows}):
        line = sorted((r for r in rows if (r["mean"], r["spread"]) == arm), key=lambda r: r["fill_rate"])
        x = [r["fill_rate"] for r in line]
        if not x[0] <= target <= x[-1]:
            out["+".join(arm)] = None
            continue
        out["+".join(arm)] = {k: round(float(np.interp(target, x, [r[k] for r in line])), 3) for k in ("mean_units_on_hand_per_item", "expired_units", "mean_stock_value", "expired_cost")}
    return out


def _data(seed: int, slow_movers: int, before: int) -> dict:
    ds = generate(seed=seed, slow_movers=slow_movers)
    W = fc.wide_demand(ds.demand)
    W = W[list(base._sparse_series(W, before))]
    return {"ds": ds, "W": W, "truth": {k: np.asarray(ds.truth["demand_mean"][k]) for k in W.columns}, "ratio": {h: fitted_ratio(W, h) for h in base.HORIZONS}}


def monitoring_case() -> dict:
    """The 72% case itself (seed 2026, 6 slow movers, 24 weekly origins, lumpy series): what is the lowest it could be?"""
    ds = generate(seed=2026, slow_movers=6)
    W = fc.wide_demand(ds.demand)
    origins = [len(W) - 1 - 7 * j for j in range(24, 0, -1)]
    keys = [k for k, pattern in base._sparse_series(W, origins[0] + 1).items() if pattern == "lumpy"]
    y, points = base.future_totals(W, 7), base.point_forecasts(W, 7)
    names = ["served_fallback", "ma28", "history_mean", "sba_a0.03"]
    frame = pd.DataFrame([{"seed": 2026, "location_id": k[0], "med_id": k[1], "t": t, "y": float(y[k].iloc[t]), **{f"p:{n}": float(points[n][k].iloc[t]) for n in names}}
                          for k in keys for t in origins])
    classes = ds.catalog.set_index("med_id")["class"]
    frame["group"] = np.where(classes[frame.med_id].to_numpy() == "specialty", "specialty", "core")
    ex, _ = exact(frame, {(2026, *k): np.asarray(ds.truth["demand_mean"][k]) for k in keys}, 7)
    return decompose(frame, ex, names)


def study() -> dict:
    data = {seed: _data(seed, base.SLOW_MOVERS, base.SELECT_FROM) for seed in base.SEEDS}
    truth = {(seed, *k): v for seed, d in data.items() for k, v in d["truth"].items()}
    result: dict = {"seeds": list(base.SEEDS), "scored_days": [base.TEST_FROM, 729], "horizons": {}}
    for h in base.HORIZONS:
        frame, _ = base._collect(h)
        frame = frame[frame.split == "test"].reset_index(drop=True)
        ex, pmfs = exact(frame, truth, h)
        names = ["ma28", "served_fallback", "ma182", "history_mean", "sba_a0.03", "tsb_a0.03", "zero"]
        block: dict = {"rows": int(len(frame)), "all": decompose(frame, ex, names), "by_pattern": {}, "occurrence_and_size": occurrence_and_size(frame, ex)}
        for pattern, group in frame.groupby("pattern"):
            block["by_pattern"][pattern] = decompose(group, ex.loc[group.index], names)
        block["quantiles"] = uncertainty(frame, ex, pmfs, data, h)
        below = np.array([np.concatenate([[0.0], np.cumsum(p)])[int(v)] for p, v in zip(pmfs, frame.y.clip(upper=2 * DAILY_MAX - 1), strict=True)])
        mass = np.array([p[min(int(v), len(p) - 1)] for p, v in zip(pmfs, frame.y, strict=True)])
        pit = below + np.random.default_rng(0).random(len(frame)) * mass      # uniform on 0..1 if the computed distribution is the right one
        block["calibration_of_true_distribution"] = {name: {str(q): round(float((pit[mask] <= q).mean()), 4) for q in LEVELS}
                                                     for name, mask in (("all", np.ones(len(frame), bool)), ("specialty", (frame.group == "specialty").to_numpy()),
                                                                        ("core", (frame.group == "core").to_numpy()))}
        block["by_group"] = {name: decompose(group, ex.loc[group.index], names) for name, group in frame.groupby("group")}
        result["horizons"][str(h)] = block
    rows = stock(data)
    result["stock"] = rows
    result["stock_at_equal_fill_rate"] = {str(t): at_fill_rate(rows, t) for t in (0.9, 0.95)}
    result["monitoring_case"] = monitoring_case()
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/results/demand_uncertainty_development.json")
    args = ap.parse_args()
    out = study()
    Path(args.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out))


if __name__ == "__main__":
    main()
