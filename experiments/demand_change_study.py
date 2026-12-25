"""What happens to sparse-demand forecasts when demand changes, goes unrecorded or is censored by stockouts? (development, synthetic, report only)

    python experiments/demand_change_study.py [--out docs/results/demand_change_development.json]

The earlier studies used an almost constant generator, which favours long memory. This one has its own small generator, so that each situation can be switched on
alone and scored against the true expected demand. Seeds 9211-9213 are development seeds used by no other reported evaluation; no validation, hold-out or sealed seed is used.

Questions, written before the first run:
  Q1 After a change in use (step up, step down, discontinuation, trend, new item), how much worse are long averages and SBA than short ones, and than TSB?
  Q2 For seasonal sparse items, does a season estimated from the whole group repair what long memory loses?
  Q3 How much does treating an unrecorded day as zero, or a stockout day's sales as demand, bias a forecast? Does excluding those days remove the bias?
  Q4 Does a fitted spread keep its 80 % range honest after a change?
  Q5 With a variable lead time, does planning on the mean lead time lose service against planning on its distribution?
Nothing is selected or promoted here, whatever the numbers show."""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parent))
import intermittent_demand_study as base  # noqa: E402  (puts src/ on the path)

from pharmacortex import forecast_methods as fm  # noqa: E402

SEEDS = (9211, 9212, 9213)
SERIES_PER_SEED = 40
DAYS, TEST_FROM = 730, 548
HORIZONS = (7, 14, 28)
SHAPE = 0.4                                         # gamma mixing of the specialty items in synth.generate
WEEKDAY = np.array([1.15, 1.1, 1.05, 1.0, 1.0, 0.7, 0.55])
SCENARIOS = ("stable", "step_up", "step_down", "discontinued", "trend", "seasonal", "new_item")
RECORDS = ("missing_unknown", "missing_as_zero", "censored_as_demand", "censored_excluded", "censored_empty_shelf_excluded")
METHODS = ("served_fallback", "ma28", "ma182", "history_mean", "sba_a0.03", "sba_a0.1", "tsb_a0.03", "tsb_a0.1", "seasonal_naive", "pooled_season")
DECIDE_LEVEL, REVIEW, LEAD, SHELF = 0.95, 7, 3, 150
LEADS, LEAD_P = np.array([2, 3, 4, 9]), np.array([0.35, 0.35, 0.2, 0.1])      # variable lead time, mean 3.45 days
DATES = pd.date_range("2025-01-01", periods=DAYS)


def world(seed: int, scenario: str) -> dict:
    """True daily means and realised demand. The same base levels and random streams in every scenario, so scenarios are paired."""
    g = np.random.default_rng([seed, 1])
    level = g.uniform(0.15, 1.2, SERIES_PER_SEED)
    change = g.integers(560, 651, SERIES_PER_SEED)
    start = g.integers(520, 641, SERIES_PER_SEED)
    t = np.arange(DAYS)[:, None]
    mean = level[None, :] * WEEKDAY[DATES.dayofweek.to_numpy()][:, None]
    factor = {"step_up": 2.5, "step_down": 0.4, "discontinued": 0.05}.get(scenario)
    if factor is not None:
        mean = mean * np.where(t >= change[None, :], factor, 1.0)
    if scenario == "trend":
        mean = mean * (1 + 1.5 * np.clip((t - 365) / 364, 0, 1))
    if scenario == "seasonal":
        mean = mean * (1 + 0.8 * np.cos(2 * np.pi * (DATES.dayofyear.to_numpy()[:, None] - 20) / 365.25))
    if scenario == "new_item":
        mean = mean * (t >= start[None, :])
    d = np.random.default_rng([seed, 2])
    mix = d.gamma(SHAPE, 1 / SHAPE, (DAYS, SERIES_PER_SEED))
    uniform = np.random.default_rng([seed, 3]).random((DAYS, SERIES_PER_SEED))      # inverse transform: a day with the same mean gets the same demand
    demand = np.nan_to_num(stats.poisson.ppf(uniform, mean * mix), nan=0.0).astype(float)
    observed = demand.copy()
    if scenario == "new_item":
        observed[t < start[None, :]] = np.nan             # before the item existed there is no record, not a zero
    changed_from = start if scenario == "new_item" else change if factor is not None else None
    return {"mean": mean, "demand": demand, "observed": observed, "changed_from": changed_from, "level": level}


def opening_stock(w: dict) -> np.ndarray:
    """[day, series] stock on the shelf before the day's demand, under a deliberately tight weekly top-up, so that stock runs out."""
    target = np.ceil(w["level"] * 7 + 1)
    stock = target.copy()
    out = np.zeros(w["demand"].shape)
    for t in range(DAYS):
        if t % 7 == 0:
            stock = target.copy()
        out[t] = stock
        stock = stock - np.minimum(w["demand"][t], stock)
    return out


def censoring_diagnosis() -> dict[str, float]:
    """Which days each exclusion rule removes, measured against the true demand (known only because the data are generated)."""
    worlds = [world(seed, "stable") for seed in SEEDS]
    demand = np.concatenate([w["demand"] for w in worlds], axis=1)
    opening = np.concatenate([opening_stock(w) for w in worlds], axis=1)
    short, empty = demand > opening, opening == 0
    values = {"share_of_days_dropped_as_short": short.mean(), "true_demand_all_days": demand.mean(), "true_demand_on_days_dropped_as_short": demand[short].mean(),
              "true_demand_on_days_kept": demand[~short].mean(), "share_of_days_with_an_empty_shelf": empty.mean(),
              "share_of_empty_shelf_days_kept": (empty & ~short).sum() / empty.sum(), "true_demand_kept_on_empty_shelf_days": demand[empty & ~short].mean()}
    return {k: round(float(v), 4) for k, v in values.items()}


def recorded(w: dict, seed: int, kind: str) -> np.ndarray:
    """What the records say about a stable item when days go unrecorded or sales are limited by stock."""
    demand = w["demand"]
    out = demand.copy()
    if kind.startswith("missing"):
        g = np.random.default_rng([seed, 4])
        lost = g.random(demand.shape) < 0.10
        gap = g.integers(430, 500, demand.shape[1])
        lost |= (np.arange(DAYS)[:, None] >= gap[None, :]) & (np.arange(DAYS)[:, None] < gap[None, :] + 30)
        out[lost] = np.nan if kind == "missing_unknown" else 0.0
        return out
    opening = opening_stock(w)
    out = np.minimum(demand, opening)
    if kind == "censored_excluded":                       # known only afterwards, from the day's own demand
        out[demand > opening] = np.nan
    if kind == "censored_empty_shelf_excluded":           # known before the day's demand
        out[opening == 0] = np.nan
    return out


def season_index(W: pd.DataFrame) -> np.ndarray:
    """[day, calendar month] demand relative to average, pooled over all series and using only days up to that day; 1 for a month not yet seen."""
    pooled = W.mean(axis=1)
    month = DATES.month.to_numpy()
    overall = pooled.expanding(min_periods=28).mean().to_numpy()
    out = np.ones((len(W), 12))
    for m in range(1, 13):
        seen = pooled.where(month == m).expanding(min_periods=14).mean().ffill().to_numpy()
        out[:, m - 1] = np.where(np.isfinite(seen) & (overall > 0), seen / np.where(overall > 0, overall, 1), 1.0)
    return np.clip(out, 0.1, 5.0)


def forecasts(W: pd.DataFrame, h: int) -> dict[str, np.ndarray]:
    """Forecast of the total over the next h days, made at each day from that day and earlier. NaN where a method has no basis."""
    month = DATES.month.to_numpy() - 1
    index = season_index(W)
    today = index[np.arange(DAYS), month]
    level = fm.croston(W.div(today, axis=0), 1, 0.03, "sba").to_numpy()
    ahead = np.array([index[t, month[np.minimum(t + 1 + np.arange(h), DAYS - 1)]].mean() for t in range(DAYS)])
    return {"served_fallback": fm.robust_ma(W, h, 28).to_numpy() * h, "ma28": W.rolling(28, min_periods=14).mean().to_numpy() * h, "ma182": W.rolling(182, min_periods=14).mean().to_numpy() * h,
            "history_mean": W.expanding(min_periods=14).mean().to_numpy() * h,
            **{f"{v}_a{a}": fm.croston(W, h, a, v).to_numpy() * h for v in ("sba", "tsb") for a in (0.03, 0.1)},
            "seasonal_naive": fm.seasonal_naive(W, h).to_numpy() * h, "pooled_season": level * ahead[:, None] * h}


def totals(x: np.ndarray, h: int) -> np.ndarray:
    """Sum of days t+1..t+h at each t; NaN where the window runs past the end."""
    return base.future_totals(pd.DataFrame(x), h).to_numpy()


def dispersion(W: pd.DataFrame, h: int) -> np.ndarray:
    """Variance over mean of past h-day totals (recorded days scaled up where a few are missing), over the past year."""
    past = W.rolling(h, min_periods=max(1, int(0.8 * h))).mean() * h
    roll = past.rolling(365, min_periods=56)
    return (roll.var() / roll.mean()).replace([np.inf, -np.inf], np.nan).clip(lower=1).fillna(1).to_numpy()


def quantile(mean: np.ndarray, ratio: np.ndarray, level: float) -> np.ndarray:
    mean = np.clip(mean, 1e-9, None)
    over = ratio > 1.001
    size = mean / np.where(over, ratio - 1, 1)
    return np.where(over, stats.nbinom.ppf(level, size, size / (size + mean)), stats.poisson.ppf(level, mean))


def score(f: np.ndarray, ratio: np.ndarray, mu: np.ndarray, y: np.ndarray, mask: np.ndarray) -> dict | None:
    keep = mask & np.isfinite(f) & np.isfinite(y)
    if not keep.any():
        return None
    share = float(keep.sum() / (mask & np.isfinite(y)).sum())
    f, mu, y, ratio = f[keep], mu[keep], y[keep], ratio[keep]
    lo, hi, q95 = quantile(f, ratio, 0.1), quantile(f, ratio, 0.9), quantile(f, ratio, 0.95)
    units = max(float(mu.sum()), 1e-9)
    return {"rows": int(keep.sum()), "share_of_rows_with_a_forecast": round(share, 4),
            "relative_rmse_from_true_mean": round(float(np.sqrt(((f - mu) ** 2).mean()) / max(mu.mean(), 1e-9)), 4), "relative_bias": round(float((f - mu).sum() / units), 4),
            "wape": round(float(np.abs(f - y).sum() / max(float(y.sum()), 1.0)), 4), "central_80_coverage": round(float(((y >= lo) & (y <= hi)).mean()), 4),
            "central_80_width": round(float((hi - lo).mean()), 3), "share_at_or_below_95": round(float((y <= q95).mean()), 4),
            "pinball_95": round(float(base.pinball(y, q95, 0.95).mean()), 4)}


def decide(demand: np.ndarray, up_to: np.ndarray, leads: np.ndarray) -> dict[str, float]:
    """One item over the scored days: weekly order-up-to, deliveries after that order's lead time, oldest first, unmet demand lost."""
    lots: list[list[float]] = [[math.ceil(up_to[0]), SHELF]]
    pending: list[tuple[int, float]] = []
    served = asked = expired = held = 0.0
    orders: list[float] = []
    for t, need in enumerate(demand):
        for arrival in [p for p in pending if p[0] <= t]:
            pending.remove(arrival)
            lots.append([arrival[1], t + SHELF])
        expired += sum(u for u, end in lots if end <= t)
        lots = [lot for lot in lots if lot[1] > t]
        left = need
        for lot in lots:
            take = min(lot[0], left)
            lot[0] -= take
            left -= take
        asked += need
        served += need - left
        lots = [lot for lot in lots if lot[0] > 0]
        stock = sum(u for u, _ in lots)
        held += stock
        if t % REVIEW == 0:
            orders.append(float(up_to[t]))
            order = math.ceil(max(up_to[t] - stock - sum(q for _, q in pending), 0))
            if order:
                pending.append((t + max(int(leads[t // REVIEW]), 1), float(order)))
    change = float(np.abs(np.diff(orders)).mean()) if len(orders) > 1 else 0.0
    return {"served": served, "demanded": asked, "expired": expired, "on_hand": held / len(demand), "target_change": change, "target": float(np.mean(orders))}


def pooled_decisions(parts: list[dict[str, float]]) -> dict:
    total = {k: sum(p[k] for p in parts) for k in parts[0]}
    n = len(parts)
    return {"fill_rate": round(total["served"] / max(total["demanded"], 1), 4), "units_on_hand_per_item": round(total["on_hand"] / n, 3),
            "expired_units": int(total["expired"]), "weekly_target_change_share": round(total["target_change"] / max(total["target"], 1e-9), 4)}


def evaluate(cases: list[tuple[dict, np.ndarray]], decisions: bool) -> dict:
    """Scores over (world, recorded matrix) pairs, one per seed."""
    origins = np.zeros(DAYS, bool)
    origins[TEST_FROM::7] = True
    out: dict = {}
    sim_parts: dict[str, list] = {m: [] for m in METHODS}
    for h in HORIZONS:
        rows: dict[str, list] = {m: [] for m in METHODS}
        for w, obs in cases:
            W = pd.DataFrame(obs, index=DATES)
            fs, ratio = forecasts(W, h), dispersion(W, h)
            mu, y = totals(w["mean"], h), totals(w["demand"], h)
            after = np.ones_like(mu, bool) if w["changed_from"] is None else np.arange(DAYS)[:, None] >= w["changed_from"][None, :]
            for m in METHODS:
                rows[m].append((fs[m][origins], ratio[origins], mu[origins], y[origins], after[origins]))
        block: dict = {}
        for m in METHODS:
            f, r, mu, y, after = (np.concatenate([row[i] for row in rows[m]], axis=1) for i in range(5))
            block[m] = {"all": score(f, r, mu, y, np.ones_like(after)), "after_change": score(f, r, mu, y, after) if cases[0][0]["changed_from"] is not None else None}
        out[str(h)] = block
    if decisions:
        cover = REVIEW + LEAD - 1
        for w, obs in cases:
            W = pd.DataFrame(obs, index=DATES)
            fs, ratio = forecasts(W, cover), dispersion(W, cover)
            for m in METHODS:
                up_to = np.nan_to_num(quantile(np.nan_to_num(fs[m]), ratio, DECIDE_LEVEL))
                for i in range(SERIES_PER_SEED):
                    sim_parts[m].append(decide(w["demand"][TEST_FROM:, i], up_to[TEST_FROM:, i], np.full(DAYS, LEAD)))
        out["decisions"] = {m: pooled_decisions(p) for m, p in sim_parts.items()}
    return out


def new_item_common_rows(h: int = 7) -> dict:
    """New items, scored only where every one of a few methods has a forecast: they start forecasting after different numbers of records."""
    methods = ("served_fallback", "ma182", "history_mean", "sba_a0.03", "sba_a0.1")
    origins = np.zeros(DAYS, bool)
    origins[TEST_FROM::7] = True
    means, made = [], {m: [] for m in methods}
    for seed in SEEDS:
        w = world(seed, "new_item")
        fs = forecasts(pd.DataFrame(w["observed"], index=DATES), h)
        means.append(totals(w["mean"], h)[origins])
        for m in methods:
            made[m].append(fs[m][origins])
    mu = np.concatenate(means, axis=1)
    f = {m: np.concatenate(v, axis=1) for m, v in made.items()}
    keep = np.isfinite(mu) & np.all([np.isfinite(x) for x in f.values()], axis=0)
    return {"horizon": h, "rows": int(keep.sum()),
            "relative_rmse_from_true_mean": {m: round(float(np.sqrt(((x[keep] - mu[keep]) ** 2).mean()) / mu[keep].mean()), 4) for m, x in f.items()}}


def mean_lead_cover() -> float:
    """Days of demand to cover when planning on the mean lead time: not rounded, so that the baseline is not under-planned."""
    return REVIEW + float(LEADS @ LEAD_P) - 1


def lead_time_case() -> dict:
    """Stable demand, variable lead time: order up to a quantile of demand over the mean cover, or over the mixture of possible covers."""
    plans: dict[str, list] = {"mean_lead": [], "lead_distribution": [], "longest_lead": []}
    for seed in SEEDS:
        w = world(seed, "stable")
        W = pd.DataFrame(w["demand"], index=DATES)
        leads = np.random.default_rng([seed, 5]).choice(LEADS, size=(SERIES_PER_SEED, DAYS), p=LEAD_P)
        per_day = W.expanding(min_periods=56).mean().to_numpy()
        ratios = {int(c): dispersion(W, int(c)) for c in {REVIEW + int(x) - 1 for x in LEADS} | {round(mean_lead_cover())}}
        mean_cover = mean_lead_cover()
        covers = [REVIEW + int(x) - 1 for x in LEADS]
        grid = np.arange(0, 201)
        mix = np.zeros((len(grid), DAYS, SERIES_PER_SEED))
        for cover, p in zip(covers, LEAD_P, strict=True):
            mean = np.clip(np.nan_to_num(per_day) * cover, 1e-9, None)
            ratio = ratios[cover]
            over = ratio > 1.001
            size = mean / np.where(over, ratio - 1, 1)
            for k in grid:
                mix[k] += p * np.where(over, stats.nbinom.cdf(k, size, size / (size + mean)), stats.poisson.cdf(k, mean))
        targets = {"mean_lead": quantile(np.nan_to_num(per_day) * mean_cover, ratios[round(mean_cover)], DECIDE_LEVEL), "lead_distribution": (mix < DECIDE_LEVEL).sum(axis=0).astype(float),
                   "longest_lead": quantile(np.nan_to_num(per_day) * max(covers), ratios[max(covers)], DECIDE_LEVEL)}
        for name, up_to in targets.items():
            for i in range(SERIES_PER_SEED):
                plans[name].append(decide(w["demand"][TEST_FROM:, i], np.nan_to_num(up_to)[TEST_FROM:, i], leads[i]))
    return {name: pooled_decisions(parts) for name, parts in plans.items()}


def study(scenarios: tuple[str, ...] = SCENARIOS, records: tuple[str, ...] = RECORDS) -> dict:
    result: dict = {"seeds": list(SEEDS), "series_per_seed": SERIES_PER_SEED, "scored_days": [TEST_FROM, DAYS - 1], "scenarios": {}, "records": {}}
    for scenario in scenarios:
        worlds = [world(seed, scenario) for seed in SEEDS]
        result["scenarios"][scenario] = evaluate([(w, w["observed"]) for w in worlds], decisions=True)
    stable = [world(seed, "stable") for seed in SEEDS]
    for kind in records:
        result["records"][kind] = evaluate([(w, recorded(w, seed, kind)) for w, seed in zip(stable, SEEDS, strict=True)], decisions=False)
    if records:
        result["censoring_diagnosis"] = censoring_diagnosis()
    if "new_item" in scenarios:
        result["new_item_common_rows"] = new_item_common_rows()
    result["variable_lead_time"] = lead_time_case()
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/results/demand_change_development.json")
    args = ap.parse_args()
    out = study()
    Path(args.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
