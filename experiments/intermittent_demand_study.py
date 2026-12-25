"""Sparse and uneven demand: is the reported error reducible, and what do different forecasters mean for stock? (development evidence, synthetic data)

    python experiments/intermittent_demand_study.py [--out docs/results/intermittent_demand_development.json]

Protocol, fixed before the first run:
* Development seeds 9201-9203 with 12 slow movers each (the generator's `specialty` items). No validation, hold-out or sealed seed is used.
* Series studied: intermittent or lumpy by the Syntetos-Boylan cut-offs, classified from the days BEFORE the selection period only. Mostly the specialty items, but a few
  seasonal core items qualify too; results are also reported for the two groups separately.
* Target: total demand over the next h days (h = 7 and 14), non-overlapping origins every h days.
* Chronological: smoothing constants are chosen on days 365-547 (targets end before day 548); days 548-729 are then scored. Every forecast at day t uses days <= t.
* Primary point score: squared error scaled by each series' error of repeating the previous h days, measured before the selection period (RMSSE). Absolute
  error is also reported, but it is minimised by the median, which is zero for much sparse demand, so a forecast of nothing is included to show that.
* `oracle` is the generator's true mean: not available in reality, it shows how much error no forecaster could remove.
Nothing is promoted and no active policy changes."""
from __future__ import annotations

import argparse
import json
import math
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
warnings.filterwarnings("ignore")
from pharmacortex import forecast as fc  # noqa: E402
from pharmacortex import forecast_methods as fm  # noqa: E402
from pharmacortex.synth import generate  # noqa: E402

SEEDS = (9201, 9202, 9203)
SLOW_MOVERS = 12
HORIZONS = (7, 14)
ALPHAS = (0.03, 0.06, 0.1, 0.2)
SELECT_FROM, TEST_FROM = 365, 548
LEVELS = (0.1, 0.5, 0.8, 0.9, 0.95)
REVIEW_DAYS = 7
SHELF_FRACTION = 0.625          # middle of the generator's 35-90 % of catalogue shelf life
REFERENCE = "ma28"
ADI_LIMIT, CV2_LIMIT, MIN_DEMAND_DAYS = 1.32, 0.49, 8


def future_totals(W: pd.DataFrame, h: int) -> pd.DataFrame:
    """Total demand over days t+1..t+h (NaN unless all were recorded)."""
    return W[::-1].rolling(h, min_periods=h).sum()[::-1].shift(-1)


def point_forecasts(W: pd.DataFrame, h: int) -> dict[str, pd.DataFrame]:
    """Each method's forecast of the h-day total, made at each day from that day and earlier."""
    out = {"ma28": fm.moving_average(W, h, 28), "ma182": W.rolling(182, min_periods=56).mean(), "history_mean": W.expanding(min_periods=56).mean(),
           "served_fallback": fm.robust_ma(W, h, 28), "zero": W.rolling(28, min_periods=14).mean() * 0}
    for variant in ("croston", "sba", "tsb"):
        for a in ALPHAS:
            out[f"{variant}_a{a}"] = fm.croston(W, h, a, variant)
    return {name: frame * h for name, frame in out.items()}


def quantile_forecasts(W: pd.DataFrame, h: int) -> dict[str, dict[float, pd.DataFrame]]:
    """Quantiles of the h-day total: the empirical distribution of all past h-day totals, a negative binomial fitted by moments to the past year of them, and the
    bounds the built-in fallback serves (±1.3·sqrt of the daily forecast, labelled 80 %: its levels 0.1 and 0.9 only)."""
    past = W.rolling(h, min_periods=h).sum()
    empirical = {q: past.expanding(min_periods=56).quantile(q, interpolation="higher") for q in LEVELS}
    roll = past.rolling(365, min_periods=56)
    mean, var = roll.mean().to_numpy(), roll.var().to_numpy()
    over = var > mean * 1.001                                   # otherwise there is no extra spread to fit: Poisson
    size = np.where(over, mean**2 / np.where(over, var - mean, 1), 1.0)
    known = np.isfinite(mean) & np.isfinite(var)
    negbin = {}
    for q in LEVELS:
        nb = stats.nbinom.ppf(q, size, size / (size + np.where(known, mean, 1)))
        values = np.where(over, nb, stats.poisson.ppf(q, np.where(known, mean, 1)))
        negbin[q] = pd.DataFrame(np.where(known, values, np.nan), index=W.index, columns=W.columns)
    daily = fm.robust_ma(W, h, 28)
    spread = 1.3 * np.sqrt(daily.clip(lower=0.5))
    served = {0.1: (daily - spread).clip(lower=0) * h, 0.9: (daily + spread) * h}
    return {"empirical": empirical, "negative_binomial": negbin, "served_bounds": served}


def pinball(y: np.ndarray, q: np.ndarray, level: float) -> np.ndarray:
    return np.where(y >= q, level * (y - q), (1 - level) * (q - y))


def simulate(demand: np.ndarray, up_to: np.ndarray, lead: int, review: int, shelf: int, opening: float | None = None) -> dict[str, float]:
    """One item: every `review` days order up to `up_to`, deliveries after `lead` days, oldest units first, unmet demand lost. Starts stocked to `opening` (else the first target). An order placed after day t's demand
    arrives before day t+lead's, so the target has to cover review + lead - 1 days."""
    start = math.ceil(up_to[0] if opening is None else opening)
    lots: list[list[float]] = [[start, shelf]]          # [units, first day they can no longer be used]
    out = {"demanded": 0.0, "served": 0.0, "lost": 0.0, "expired": 0.0, "received": float(start), "stockout_days": 0, "demand_days": 0}
    pending: list[tuple[int, float]] = []
    on_hand = []
    for t, need in enumerate(demand):
        for arrival in [p for p in pending if p[0] <= t]:
            pending.remove(arrival)
            lots.append([arrival[1], t + shelf])
            out["received"] += arrival[1]
        out["expired"] += sum(units for units, end in lots if end <= t)
        lots = [lot for lot in lots if lot[1] > t]
        left = need
        for lot in lots:
            take = min(lot[0], left)
            lot[0] -= take
            left -= take
        out["demanded"] += need
        out["served"] += need - left
        out["lost"] += left
        out["demand_days"] += int(need > 0)
        out["stockout_days"] += int(left > 0)
        lots = [lot for lot in lots if lot[0] > 0]
        stock = sum(units for units, _ in lots)
        on_hand.append(stock)
        if t % review == 0:
            order = math.ceil(max(up_to[t] - stock - sum(q for _, q in pending), 0))
            if order:
                pending.append((t + max(lead, 1), float(order)))
    out["ending"] = sum(units for units, _ in lots)
    out["mean_on_hand"] = float(np.mean(on_hand))
    return out


def _sparse_series(W: pd.DataFrame, before: int) -> dict[tuple[str, str], str]:
    out = {}
    for key in W.columns:
        known = W[key].iloc[:before].dropna()
        sizes = known[known > 0]
        if len(sizes) < MIN_DEMAND_DAYS or len(known) / len(sizes) < ADI_LIMIT:
            continue
        out[key] = "lumpy" if (sizes.std(ddof=0) / sizes.mean()) ** 2 >= CV2_LIMIT else "intermittent"
    return out


def _collect(h: int) -> tuple[pd.DataFrame, dict[str, int]]:
    """One row per (seed, series, origin) with every forecast."""
    rows, patterns = [], {}
    for seed in SEEDS:
        ds = generate(seed=seed, slow_movers=SLOW_MOVERS)
        W = fc.wide_demand(ds.demand)
        sparse = _sparse_series(W, SELECT_FROM)
        for pattern in sparse.values():
            patterns[pattern] = patterns.get(pattern, 0) + 1
        W = W[list(sparse)]
        target, points, quantiles = future_totals(W, h), point_forecasts(W, h), quantile_forecasts(W, h)
        tsb_probability = {a: 1 - (1 - _tsb_probability(W, a)) ** h for a in ALPHAS}
        catalog_class = ds.catalog.set_index("med_id")["class"]
        seen = (W.rolling(h, min_periods=h).sum() > 0).astype(float).where(W.rolling(h, min_periods=h).sum().notna())
        base_occurrence = seen.expanding(min_periods=56).mean()
        true_mean = {key: ds.truth["demand_mean"][key] for key in sparse}
        previous = W.rolling(h, min_periods=h).sum()
        for key in W.columns:
            before = previous[key].iloc[h - 1:SELECT_FROM:h].dropna().to_numpy()
            scale = float(np.mean(np.diff(before) ** 2))
            if not scale > 0:
                continue
            for split, start, stop in (("selection", SELECT_FROM, TEST_FROM - h), ("test", TEST_FROM, len(W) - h)):
                for t in range(start, stop, h):
                    y = target[key].iloc[t]
                    if not np.isfinite(y):
                        continue
                    row = {"seed": seed, "location_id": key[0], "med_id": key[1], "pattern": sparse[key], "group": "specialty" if catalog_class[key[1]] == "specialty" else "core", "split": split, "t": t, "y": float(y), "scale": scale,
                           "p:oracle": float(true_mean[key][t + 1:t + 1 + h].sum()), **{f"o:tsb_a{a}": float(tsb_probability[a][key].iloc[t]) for a in ALPHAS},
                           "o:history": float(base_occurrence[key].iloc[t])}
                    row.update({f"p:{name}": float(frame[key].iloc[t]) for name, frame in points.items()})
                    row.update({f"q:{name}:{q}": float(frame[key].iloc[t]) for name, levels in quantiles.items() for q, frame in levels.items()})
                    rows.append(row)
    frame = pd.DataFrame(rows).dropna()
    select = frame[frame.split == "selection"]                   # occurrence is scored with the same TSB constant as the forecast reported
    frame["o:tsb"] = frame["o:tsb_a" + min(ALPHAS, key=lambda a: _point_scores(select, f"tsb_a{a}")["rmsse"]).__str__()]
    return frame, patterns


def _tsb_probability(W: pd.DataFrame, alpha: float) -> pd.DataFrame:
    """The TSB demand probability: the same recursion as the forecaster's, started the same way."""
    occurred = (W > 0).astype(float).where(W.notna())
    first = occurred.copy()
    first.iloc[0] = occurred.iloc[0].clip(lower=0.05)
    return first.ewm(alpha=alpha, adjust=False, ignore_na=True).mean()


def _point_scores(d: pd.DataFrame, name: str) -> dict[str, float]:
    e = d[f"p:{name}"] - d["y"]
    total = d["y"].sum()
    squared = (e**2 / d["scale"]).groupby([d["seed"], d["location_id"], d["med_id"]]).mean()
    return {"mae_units": round(float(e.abs().mean()), 4), "bias_units": round(float(e.mean()), 4), "relative_bias": round(float(e.sum() / total), 4),
            "rmse_units": round(float(np.sqrt((e**2).mean())), 4), "rmsse": round(float(np.sqrt(squared.mean())), 4),
            "wape": round(float(e.abs().sum() / total), 4)}


def _difference_interval(d: pd.DataFrame, name: str, draws: int = 2000) -> list[float]:
    """95 % interval for (method - reference) mean scaled squared error, resampling whole medication clusters (seed, medication)."""
    diff = ((d[f"p:{name}"] - d["y"]) ** 2 - (d[f"p:{REFERENCE}"] - d["y"]) ** 2) / d["scale"]
    cluster = diff.groupby([d["seed"], d["med_id"]]).agg(["sum", "count"]).to_numpy()
    g = np.random.default_rng(0)
    picks = g.integers(0, len(cluster), size=(draws, len(cluster)))
    means = cluster[picks, 0].sum(axis=1) / cluster[picks, 1].sum(axis=1)
    return [round(float(x), 4) for x in np.quantile(means, [0.025, 0.975])]


def _stock(h_total_levels: tuple[float, ...] = (0.8, 0.9, 0.95)) -> list[dict]:
    """Stock consequences over the scored period only, for each way of setting the order-up-to level and each service level."""
    totals: dict[tuple[str, float], dict[str, float]] = {}
    for seed in SEEDS:
        ds = generate(seed=seed, slow_movers=SLOW_MOVERS)
        W = fc.wide_demand(ds.demand)
        sparse = _sparse_series(W, SELECT_FROM)
        W = W[list(sparse)]
        catalog = ds.catalog.set_index("med_id")
        lead_of = ds.suppliers.set_index("supplier_id")["lead_mean"]
        cache: dict[int, dict] = {}
        for key in W.columns:
            item = catalog.loc[key[1]]
            lead = max(1, int(round(lead_of[item.supplier_id])))
            cover = REVIEW_DAYS + lead - 1
            if cover not in cache:
                cache[cover] = quantile_forecasts(W, cover)
            arms = {(name, q): cache[cover][name][q] for name in ("empirical", "negative_binomial") for q in h_total_levels}
            for arm, frame in arms.items():
                up_to = frame[key].iloc[TEST_FROM:].to_numpy(float)
                out = simulate(W[key].iloc[TEST_FROM:].to_numpy(float), up_to, lead, REVIEW_DAYS, int(item.shelf_life_days * SHELF_FRACTION),
                               opening=float(frame[key].iloc[TEST_FROM - 1]))
                out["expired_cost"] = out["expired"] * item.unit_cost
                out["stock_cost"] = out["mean_on_hand"] * item.unit_cost
                agg = totals.setdefault(arm, {})
                for k, v in out.items():
                    agg[k] = agg.get(k, 0.0) + v
                agg["items"] = agg.get("items", 0) + 1
    return [{"levels_from": name, "level": q, "items": int(a["items"]), "fill_rate": round(a["served"] / a["demanded"], 4),
             "stockout_share_of_demand_days": round(a["stockout_days"] / a["demand_days"], 4), "mean_units_on_hand_per_item": round(a["mean_on_hand"] / a["items"], 2),
             "expired_units": int(a["expired"]), "expired_cost": round(a["expired_cost"], 2), "mean_stock_value": round(a["stock_cost"], 2)}
            for (name, q), a in sorted(totals.items())]


def monitoring_audit() -> dict:
    """The monitoring view's error for sparse series, taken apart: the same data (seed 2026, 6 slow movers), 24 weekly origins ending at the last day, series
    classified from the days before the first of them. The target there is the mean daily demand of the next 7 days; as a ratio of sums, WAPE is the same for totals."""
    ds = generate(seed=2026, slow_movers=6)
    W = fc.wide_demand(ds.demand)
    origins = [len(W) - 1 - 7 * j for j in range(24, 0, -1)]
    keys = [k for k, pattern in _sparse_series(W, origins[0] + 1).items() if pattern == "lumpy"]
    y = future_totals(W, 7).iloc[origins][keys].to_numpy()
    points = point_forecasts(W, 7)
    forecasts = {n: points[n].iloc[origins][keys].to_numpy() for n in ("served_fallback", "ma28", "ma182", "history_mean", "sba_a0.03", "zero")}
    forecasts["oracle"] = np.column_stack([[ds.truth["demand_mean"][k][t + 1:t + 8].sum() for t in origins] for k in keys])
    return {"series": len(keys), "medications": len({k[1] for k in keys}), "targets": int(y.size), "units_demanded": int(y.sum()), "mean_units_per_week": round(float(y.mean()), 2),
            "share_of_targets_zero": round(float((y == 0).mean()), 4),
            "methods": {n: {"wape": round(float(np.abs(p - y).sum() / y.sum()), 4), "relative_bias": round(float((p - y).sum() / y.sum()), 4),
                            "mae_units_per_week": round(float(np.abs(p - y).mean()), 3)} for n, p in forecasts.items()}}


def study() -> dict:
    result: dict = {"seeds": list(SEEDS), "slow_movers": SLOW_MOVERS, "selection_days": [SELECT_FROM, TEST_FROM - 1], "scored_days": [TEST_FROM, 729], "horizons": {}}
    for h in HORIZONS:
        frame, patterns = _collect(h)
        select, test = frame[frame.split == "selection"], frame[frame.split == "test"]
        chosen = {v: min((f"{v}_a{a}" for a in ALPHAS), key=lambda n: _point_scores(select, n)["rmsse"]) for v in ("croston", "sba", "tsb")}
        names = ["ma28", "served_fallback", "ma182", "history_mean", *chosen.values(), "zero", "oracle"]
        block: dict = {"series_by_pattern": patterns, "rows": int(len(test)), "series": int(test.groupby(["seed", "location_id", "med_id"]).ngroups),
                       "share_of_targets_zero": round(float((test.y == 0).mean()), 4), "mean_total": round(float(test.y.mean()), 4), "chosen_alpha": chosen,
                       "point": {n: {**_point_scores(test, n), "scaled_sq_minus_reference_95": None if n == REFERENCE else _difference_interval(test, n)} for n in names},
                       "selection_rmsse": {n: _point_scores(select, n)["rmsse"] for n in names}}
        block["by_pattern"] = {p: {n: _point_scores(g, n) for n in names} for p, g in test.groupby("pattern")}
        block["by_group"] = {p: {n: _point_scores(g, n) for n in names} for p, g in test.groupby("group")}
        block["by_group_and_pattern"] = {f"{a}:{b}": {"series": int(g.groupby(["seed", "location_id", "med_id"]).ngroups), **{n: _point_scores(g, n) for n in names}}
                                         for (a, b), g in test.groupby(["group", "pattern"])}
        block["medication_clusters"] = int(test.groupby(["seed", "med_id"]).ngroups)
        occurred = (test.y > 0).astype(float)
        block["occurrence"] = {"share_with_demand": round(float(occurred.mean()), 4),
                               "brier": {n: round(float(((test[f"o:{n}"] - occurred) ** 2).mean()), 4) for n in ("tsb", "history")},
                               "brier_constant_at_observed_share": round(float(occurred.mean() * (1 - occurred.mean())), 4)}
        positive = test[test.y > 0]
        block["quantity_when_demand_occurred"] = {n: round(float((positive[f"p:{n}"] - positive.y).abs().mean()), 4) for n in names}
        quantiles: dict = {}
        for name, levels in (("empirical", LEVELS), ("negative_binomial", LEVELS), ("served_bounds", (0.1, 0.9))):
            y = test.y.to_numpy()
            per = {str(q): {"pinball": round(float(pinball(y, test[f"q:{name}:{q}"].to_numpy(), q).mean()), 4),
                            "share_at_or_below": round(float((y <= test[f"q:{name}:{q}"]).mean()), 4)} for q in levels}
            lo, hi = test[f"q:{name}:0.1"], test[f"q:{name}:0.9"]
            quantiles[name] = {"levels": per, "central_80_coverage": round(float(((y >= lo) & (y <= hi)).mean()), 4), "central_80_width": round(float((hi - lo).mean()), 3)}
        block["quantiles"] = quantiles
        result["horizons"][str(h)] = block
    result["stock"] = _stock()
    result["monitoring_audit"] = monitoring_audit()
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/results/intermittent_demand_development.json")
    args = ap.parse_args()
    out = study()
    Path(args.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
