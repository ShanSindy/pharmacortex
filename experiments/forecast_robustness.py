"""Forecast robustness to imperfect observations (development evidence, synthetic data).

Question: how do the forecasters behave when the observed demand series is not the clean demanded series: random missing days, longer gaps, and demand censored
by stock-outs? Missing observations are NaN (unknown), never zero; the same missing days are also filled with zero to show what treating unknown as zero costs.
All methods are causal (the forecast at day t uses days <= t) and use fixed parameters chosen before this run (nothing is tuned here); the target is the true mean
demanded over the next h days from the clean series, so a forecast is never scored against the corrupted series it was built from.

    python experiments/forecast_robustness.py [--out docs/results/forecast_robustness_development.json]

Seeds 9201-9203 are the project's development seeds. No validation, hold-out or fresh seeds are used, and no method is selected or promoted from these results."""
import argparse
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
warnings.filterwarnings("ignore")
from pharmacortex import forecast as fc  # noqa: E402
from pharmacortex import forecast_methods as fm  # noqa: E402
from pharmacortex.synth import generate  # noqa: E402

SEEDS = (9201, 9202, 9203)
H = 7
ORIGIN_STEP = 7
FIRST_ORIGIN = 120
ALPHA = 0.1


def ets_nanaware(W: pd.DataFrame, h: int, alpha: float = ALPHA) -> pd.DataFrame:
    """ets_weekly with the update skipped on unknown days (the level is carried, not poisoned or pulled to zero). Originally experiment-local; production now has the same behaviour (PR #72) and the equality is tested."""
    T, S = W.shape
    arr = W.to_numpy(float)
    fac = fm._weekday_factors(W).to_numpy().reshape(T, fm.WEEK, S)
    dow = W.index.day_of_week.to_numpy()
    level = np.full(S, np.nan)
    lv = np.full((T, S), np.nan)
    for t in range(T):
        f = fac[t, dow[t], :]
        x = arr[t] / np.where(f > 0.05, f, 1.0)
        upd = np.where(np.isnan(level), x, alpha * x + (1 - alpha) * level)
        level = np.where(np.isnan(x), level, upd)
        lv[t] = level
    return pd.DataFrame(lv * fm._future_mult(W, h), index=W.index, columns=W.columns)


def tsb_nanaware(W: pd.DataFrame, h: int, alpha: float = ALPHA) -> pd.DataFrame:
    """TSB with the update skipped on unknown days."""
    T, S = W.shape
    arr = W.to_numpy(float)
    z = np.full(S, np.nan); p = np.full(S, np.nan)
    out = np.full((T, S), np.nan)
    for t in range(T):
        d = arr[t]; known = ~np.isnan(d); nz = known & (d > 0)
        prob = (d > 0).astype(float)
        p = np.where(known, np.where(np.isnan(p), np.maximum(prob, 0.05), p + alpha * (prob - p)), p)
        z = np.where(nz, np.where(np.isnan(z), d, z + alpha * (d - z)), z)
        out[t] = p * np.nan_to_num(z, nan=0.0)
    return pd.DataFrame(out, index=W.index, columns=W.columns)


METHODS = {
    "ma28": lambda W: fm.moving_average(W, H, 28),
    "robust_ma28": lambda W: fm.robust_ma(W, H, 28),
    "ets_a0.1": lambda W: fm.ets_weekly(W, H, ALPHA),
    "ets_a0.1_nanaware": lambda W: ets_nanaware(W, H),
    "sba_a0.1": lambda W: fm.croston(W, H, ALPHA, "sba"),
    "tsb_a0.1": lambda W: fm.croston(W, H, ALPHA, "tsb"),
    "tsb_a0.1_nanaware": lambda W: tsb_nanaware(W, H),
}


def scenarios(clean: pd.DataFrame, observed: pd.DataFrame, rng: np.random.Generator) -> dict[str, pd.DataFrame]:
    T, S = clean.shape
    a = clean.to_numpy(float)
    miss = rng.random((T, S)) < 0.10                                       # 10% of days unknown, independently
    gap = np.zeros((T, S), bool)
    for s in range(S):
        for _ in range(3):                                                 # three 14-day gaps per series
            st = int(rng.integers(30, T - 14)); gap[st:st + 14, s] = True
    cens = rng.random((T, S)) < 0.10                                       # stress: on 10% of days only half the demand was seen
    f = lambda m, v: pd.DataFrame(np.where(m, v, a), index=clean.index, columns=clean.columns)  # noqa: E731
    return {"clean": clean, "censored_observed": observed, "censored_stress": pd.DataFrame(np.where(cens, np.floor(a * 0.5), a), index=clean.index, columns=clean.columns),
            "missing10_unknown": f(miss, np.nan), "missing10_as_zero": f(miss, 0.0), "gaps14x3_unknown": f(gap, np.nan), "gaps14x3_as_zero": f(gap, 0.0)}


def target(clean: pd.DataFrame, h: int) -> pd.DataFrame:
    """Mean of the clean demand over days t+1..t+h (aligned at t); never part of any method's input."""
    return clean[::-1].rolling(h, min_periods=h).mean()[::-1].shift(-1)


def evaluate(seed: int) -> list[dict]:
    ds = generate(seed=seed, n_meds=30, days=730, slow_movers=6)
    clean = fc.wide_demand(ds.demand)
    obs = ds.demand.pivot_table(index="date", columns=["location_id", "med_id"], values="dispensed", aggfunc="sum").sort_index()
    cls = ds.catalog.set_index("med_id")["class"]
    group = np.array(["specialty" if cls[m] == "specialty" else "regular" for _, m in clean.columns])
    y = target(clean, H)
    origins = clean.index[FIRST_ORIGIN:-H][::ORIGIN_STEP]
    rng = np.random.default_rng(seed)
    rows = []
    for sc, W in scenarios(clean, obs, rng).items():
        for name, fn in METHODS.items():
            F = fn(W).loc[origins].to_numpy(float); Y = y.loc[origins].to_numpy(float)
            for g in ("regular", "specialty"):
                m = (group == g)[None, :] & np.ones_like(F, bool)
                avail = ~np.isnan(F) & m
                n_all = int(m.sum()); n = int(avail.sum())
                e = (F - Y)[avail]
                rows.append({"seed": seed, "scenario": sc, "method": name, "group": g, "n_forecasts": n_all, "available": n,
                             "mae": float(np.abs(e).mean()) if n else None, "mean_error": float(e.mean()) if n else None,
                             "mean_target": float(Y[avail].mean()) if n else None,
                             "sum_abs_error": float(np.abs(e).sum()), "sum_target": float(Y[avail].sum()), "sum_error": float(e.sum()),
                             "under_share": float((e < 0).mean()) if n else None})
    return rows


def summarise(rows: list[dict]) -> list[dict]:
    df = pd.DataFrame(rows)
    out = []
    for (sc, m, g), d in df.groupby(["scenario", "method", "group"], sort=False):
        n_all, n = int(d.n_forecasts.sum()), int(d.available.sum())
        per_seed = [r.mean_error / r.mean_target for r in d.itertuples() if r.available and r.mean_target]
        out.append({"scenario": sc, "method": m, "group": g, "availability": round(n / n_all, 4),
                    "mae_units_per_day": round(d.sum_abs_error.sum() / n, 4) if n else None,
                    "relative_bias": round(d.sum_error.sum() / d.sum_target.sum(), 4) if n else None,
                    "wape": round(d.sum_abs_error.sum() / d.sum_target.sum(), 4) if n else None,
                    "under_forecast_share": round(float((d.under_share * d.available).sum() / n), 4) if n else None,
                    "relative_bias_by_seed": [round(x, 4) for x in per_seed]})
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="docs/results/forecast_robustness_development.json"); a = ap.parse_args()
    rows = [r for s in SEEDS for r in evaluate(s)]
    res = {"protocol": __doc__.split("\n\n")[0], "seeds": list(SEEDS), "horizon_days": H, "origin_step_days": ORIGIN_STEP, "first_origin_day": FIRST_ORIGIN, "alpha": ALPHA,
           "role": "development", "summary": summarise(rows)}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True); Path(a.out).write_text(json.dumps(res, indent=1) + "\n")
    s = pd.DataFrame(res["summary"])
    for g in ("regular", "specialty"):
        print(f"== {g}: availability / MAE / relative bias")
        for sc in s.scenario.unique():
            d = s[(s.scenario == sc) & (s.group == g)]
            print(f"{sc:20s} " + " | ".join(f"{r.method}: {r.availability:.2f}/{r.mae_units_per_day}/{r.relative_bias}" for r in d.itertuples()))
