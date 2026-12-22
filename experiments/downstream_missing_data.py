"""Downstream inventory evaluation of the missing-data forecasting corrections (PR #72 NaN-aware forecasters, PR #73 calendar panel). Development evidence, synthetic data.

Question: when demand observations are imperfect, do the corrected forecasters lead to better replenishment outcomes than the implementations they replaced, if the
same simple forecast-driven ordering rule is driven by each? Forecast accuracy and inventory outcomes are reported separately: a lower forecast error does not
automatically mean a better inventory outcome, and the ordering rule here is a fixed, simple one, not the application's recommendation policy (which is unchanged
and not used here).

Design
* Worlds: synthetic datasets for the development seeds 9201-9203 (30-day-or-more history before each case, 84-day closed-loop replay from `reco_longitudinal`, with
  lot-level starting stock, realised supplier lead times and fills, disruption windows, and shelf-life write-offs: the same engine as the earlier evaluations).
* Observation scenarios (assumed, not estimated from any pharmacy; the rates are arbitrary stress levels): `complete`; `random10` (10 % of series-days unknown);
  `gaps14x3` (three 14-day unknown gaps per series); `dates10` (10 % of calendar dates with no record for any series); `censored_sales` (the series is dispensed units,
  so stock-out days are under-recorded; taken from the dataset's own sales, not from the replay's counterfactual stock).
* Paired comparison: for every scenario both implementations are given the identical observed panel. `old` = the forecasters as they were on main before #72/#73
  (copies kept in tests/test_forecast_complete_data_identity.py); in `dates10` the old pipeline received the panel without the unrecorded rows (what the application
  built before #73) and its forecast is carried forward over the unrecorded dates; `new` = current forecasters on the calendar panel with unknown = NaN.
* Ordering rule (identical for both): every 7 days, forecast rate f (units/day) at the decision date, sd = std of the last 28 known days; order up to
  f*(L+R) + 1.64*sd*sqrt(L+R) minus (on hand + units in transit), L = nominal supplier lead time, R = 7. No order when the forecast is NaN or fewer than 14 of
  the last 28 days are known (decision unavailable, counted).
* Information discipline: methods are causal (forecast at date t uses days <= t), so the forecast panel can be computed once; the replay never shows a policy future
  demand. True (uncorrupted) demand drives the replay; the forecast target is the true mean demand of the next 7 days.
* Conservation: every replay is checked: start stock + receipts - sold - expired = end stock, and sold + unmet = demand.
* Aggregation: cases of one series (location x medication x seed) are correlated, and series within a seed share a world, so the unit of resampling is the series
  cluster; 95 % intervals come from a cluster bootstrap (1000 resamples, fixed seed). These are intervals over simulated series, not over pharmacies.

Reading notes: complete and censored_sales contain no unknown values, so old and new are identical there by construction; sba/tsb in dates10 are identical by construction; dates10 measures #72 and #73 together;
the 95 % intervals are conditional on three worlds with one corruption draw each. See docs/downstream-missing-data-evaluation.md.

    python experiments/downstream_missing_data.py [--out docs/results/downstream_missing_data_development.json] [--seeds 9201 9202 9203]

Only development seeds. No validation, hold-out or fresh seeds, and no method or policy is selected or promoted from these results."""
import argparse
import importlib.util
import json
import math
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
warnings.filterwarnings("ignore")
from pharmacortex import forecast as fc  # noqa: E402
from pharmacortex import forecast_methods as fm  # noqa: E402
from pharmacortex.reco_longitudinal import simulate_closed_loop, summarize  # noqa: E402
from pharmacortex.reco_longitudinal_eval import build_case, lot_lifer, realizer  # noqa: E402
from pharmacortex.synth import generate  # noqa: E402

SEEDS = (9201, 9202, 9203)
H, REVIEW, Z, HORIZON = 7, 7, 1.64, 84
ALPHA = 0.1
N_CASE_DATES = 6
_spec = importlib.util.spec_from_file_location("legacy", ROOT / "tests" / "test_forecast_complete_data_identity.py")
legacy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(legacy)

METHODS = {
    "robust_ma28": (lambda W: legacy.old_robust_ma(W, H, 28), lambda W: fm.robust_ma(W, H, 28)),
    "ets_a0.1": (lambda W: legacy.old_ets_weekly(W, H, ALPHA), lambda W: fm.ets_weekly(W, H, ALPHA)),
    "sba_a0.1": (lambda W: legacy.old_croston(W, H, ALPHA, "sba"), lambda W: fm.croston(W, H, ALPHA, "sba")),
    "tsb_a0.1": (lambda W: legacy.old_croston(W, H, ALPHA, "tsb"), lambda W: fm.croston(W, H, ALPHA, "tsb")),
}
SCENARIOS = ("complete", "random10", "gaps14x3", "dates10", "censored_sales")


def observed_panels(ds, clean: pd.DataFrame, rng: np.random.Generator) -> dict[str, pd.DataFrame]:
    T, S = clean.shape
    a = clean.to_numpy(float)
    miss = rng.random((T, S)) < 0.10
    gap = np.zeros((T, S), bool)
    for s in range(S):
        for _ in range(3):
            st = int(rng.integers(30, T - 14)); gap[st:st + 14, s] = True
    dates = np.zeros(T, bool); dates[rng.choice(np.arange(30, T), size=int(0.10 * T), replace=False)] = True
    f = lambda m: pd.DataFrame(np.where(m, np.nan, a), index=clean.index, columns=clean.columns)  # noqa: E731
    sold = ds.demand.pivot_table(index="date", columns=["location_id", "med_id"], values="dispensed", aggfunc="sum").sort_index().reindex(clean.index)[clean.columns]
    return {"complete": clean, "random10": f(miss), "gaps14x3": f(gap), "dates10": f(np.repeat(dates[:, None], S, axis=1)), "censored_sales": sold.astype(float)}


def forecasts(scn: str, W: pd.DataFrame, method: str) -> tuple[np.ndarray, np.ndarray]:
    """(old, new) forecast panels (T x S) for one scenario and method, on the calendar of W."""
    old_fn, new_fn = METHODS[method]
    if scn == "dates10":
        kept = W.dropna(how="all")                                   # what the application's panel contained before #73: no row for an unrecorded date
        old = old_fn(kept).reindex(W.index).ffill()                  # the decision on an unrecorded date uses the last forecast that existed
    else:
        old = old_fn(W)
    return old.to_numpy(float), new_fn(W).to_numpy(float)


def run_case(case, col: int, Wobs: np.ndarray, F: np.ndarray, start: pd.Timestamp, fallback: bool = False) -> dict:
    stat = {"dec": 0, "avail": 0, "abs_err": 0.0, "err": 0.0, "target": 0.0}
    true_demand = np.array(case.demand, float)

    def decide(obs) -> int:
        pos = int((case.t0 - start).days) + obs.day
        stat["dec"] += 1
        f = F[pos, col]
        win = Wobs[max(pos - 27, 0):pos + 1, col]
        known = win[~np.isnan(win)]
        if len(known) < 14:
            return 0                                                  # too little known history: no recommendation
        scored = True
        if np.isnan(f):
            if not fallback:
                return 0                                              # no forecast: no recommendation (primary rule)
            f = float(known.mean())                                   # sensitivity rule: a buyer falls back to the mean of the known last 28 days
            scored = False                                            # a fallback level is not a forecast of the method: not scored, not counted as available
        else:
            stat["avail"] += 1
        if scored and obs.day + H <= len(true_demand):
            y = float(true_demand[obs.day:obs.day + H].mean())
            stat["abs_err"] += abs(f - y); stat["err"] += f - y; stat["target"] += y
        sd = float(known.std(ddof=1)) if len(known) > 1 else 0.0
        cover = case.lead_days + REVIEW
        position = obs.on_hand + sum(o.qty_ordered for o in obs.orders if o.received_day is None)
        return int(math.ceil(max(max(f, 0.0) * cover + Z * sd * math.sqrt(cover) - position, 0.0)))
    tr = simulate_closed_loop(case.on_hand0, case.open_orders, case.demand, decide, realizer(case), review_days=REVIEW, expected_lead=case.expected_lead,
                              start_lots=case.start_lots, lot_life=lot_lifer(case))
    received, sold, expired = sum(tr.received), sum(tr.sold), sum(tr.expired)
    assert tr.on_hand[-1] == case.on_hand0 + received - sold - expired, "inventory conservation violated"
    assert all(s + u == d for s, u, d in zip(tr.sold, tr.unmet, tr.demand, strict=True)), "sold + unmet != demand"
    out = summarize(tr)
    out.update(stat)
    out["expired_value"] = out["expired_units"] * case.unit_cost
    out["expired_repl_units"] = out["expired_units"] - float(sum(tr.expired_start))      # written off from stock that replenishment orders delivered (the rest is the shared starting stock)
    return out


def evaluate(seed: int, n_meds: int = 12, slow_movers: int = 4, n_case_dates: int = N_CASE_DATES, fallback: bool = False) -> list[dict]:
    ds = generate(seed=seed, n_meds=n_meds, days=730, slow_movers=slow_movers)
    clean = fc.wide_demand(ds.demand)
    start = clean.index[0]
    rng = np.random.default_rng(seed)
    panels = observed_panels(ds, clean, rng)
    cat = ds.catalog.set_index("med_id")
    rising_cut = float(cat.trend_per_year.quantile(0.75))
    lots_days = sorted(d for d in ds.lots.date.unique() if clean.index[150] <= d <= clean.index[-1] - pd.Timedelta(days=HORIZON + 1))
    t0s = [lots_days[i] for i in np.linspace(0, len(lots_days) - 1, n_case_dates).astype(int)]
    cases = []
    for t0 in t0s:
        for j, (loc, med) in enumerate(clean.columns):
            c = build_case(ds, loc, med, pd.Timestamp(t0), HORIZON)
            if c is not None and c.lots_known:
                cases.append((j, c))
    rows = []
    for scn in SCENARIOS:
        W = panels[scn]
        Wobs = W.to_numpy(float)
        for method in METHODS:
            Fold, Fnew = forecasts(scn, W, method)
            for impl, F in (("old", Fold), ("new", Fnew)):
                for j, c in cases:
                    r = run_case(c, j, Wobs, F, start, fallback)
                    rows.append({"seed": seed, "scenario": scn, "method": method, "impl": impl, "series": f"{seed}:{c.loc}:{c.med}", "t0": str(c.t0.date()),
                                 "fallback": fallback, "med_class": c.med_class, "shelf_life_days": c.shelf_life_days, "lead_sd": c.lead_sd, "lead_mean": c.lead_mean,
                                 "disrupted_share": len(c.disrupted_days) / (HORIZON + 1), "rising": bool(cat.loc[c.med, "trend_per_year"] >= rising_cut), **r})
    return rows


SLICES = {
    "all": lambda d: np.ones(len(d), bool),
    "regular": lambda d: (d.med_class != "specialty").to_numpy(),
    "specialty": lambda d: (d.med_class == "specialty").to_numpy(),
    "short_shelf_life(<=90d)": lambda d: (d.shelf_life_days <= 90).to_numpy(),
    "variable_lead(sd>=1)": lambda d: (d.lead_sd >= 1.0).to_numpy(),
    "supplier_disruption": lambda d: (d.disrupted_share > 0).to_numpy(),
    "rising_trend(top quartile)": lambda d: d.rising.to_numpy(),
}
# ratio-of-sums measures: (numerator column, denominator column or None for a per-case mean)
MEASURES = {
    "fill_rate": lambda s: 1.0 - s["unmet"] / s["demand"] if s["demand"] else float("nan"),
    "unmet_units_per_case": lambda s: s["unmet"] / s["n"],
    "stockout_days_per_case": lambda s: s["stockout_days"] / s["n"],
    "mean_inventory_units": lambda s: s["mean_on_hand_sum"] / s["n"],
    "expired_units_per_case": lambda s: s["expired_units"] / s["n"],
    "expired_value_per_case": lambda s: s["expired_value"] / s["n"],
    "expired_from_replenishment_per_case": lambda s: s["expired_repl_units"] / s["n"],
    "orders_per_case": lambda s: s["n_orders"] / s["n"],
    "units_ordered_per_case": lambda s: s["units_ordered"] / s["n"],
    "decision_availability": lambda s: s["avail"] / s["dec"] if s["dec"] else float("nan"),
    "forecast_mae": lambda s: s["abs_err"] / s["avail_scored"] if s["avail_scored"] else float("nan"),
    "forecast_relative_bias": lambda s: s["err"] / s["target"] if s["target"] else float("nan"),
}


def cluster_sums(d: pd.DataFrame) -> pd.DataFrame:
    g = d.assign(mean_on_hand_sum=d.mean_on_hand, n=1, avail_scored=d.avail).groupby("series")[
        ["demand", "unmet", "stockout_days", "mean_on_hand_sum", "expired_units", "expired_repl_units", "expired_value", "n_orders", "units_ordered", "avail", "dec", "abs_err", "err", "target", "n", "avail_scored"]].sum()
    return g


def boot_diff(a: pd.DataFrame, b: pd.DataFrame, rng: np.random.Generator, n_boot: int = 1000) -> dict:
    """new minus old for every measure, over series clusters (rows aligned by series)."""
    idx = a.index.intersection(b.index)
    A, B = a.loc[idx].to_numpy(float), b.loc[idx].to_numpy(float)
    cols = list(a.columns)
    out = {}
    def tot(M, w):
        return dict(zip(cols, (w @ M), strict=True))
    w0 = np.ones(len(idx))
    ta, tb = tot(A, w0), tot(B, w0)
    draws = rng.integers(0, len(idx), size=(n_boot, len(idx)))
    counts = np.apply_along_axis(lambda r: np.bincount(r, minlength=len(idx)), 1, draws).astype(float)
    for name, fn in MEASURES.items():
        va, vb = fn(ta), fn(tb)
        diffs = np.array([fn(tot(B, w)) - fn(tot(A, w)) for w in counts])
        diffs = diffs[~np.isnan(diffs)]
        out[name] = {"old": round(va, 4), "new": round(vb, 4), "diff": round(vb - va, 4),
                     "ci95": [round(float(np.percentile(diffs, 2.5)), 4), round(float(np.percentile(diffs, 97.5)), 4)] if len(diffs) else None}
    out["n_series"] = len(idx); out["n_cases"] = int(ta["n"])
    return out


def summarise(rows: list[dict]) -> list[dict]:
    df = pd.DataFrame(rows)
    rng = np.random.default_rng(20261221)
    out = []
    for (scn, method), d in df.groupby(["scenario", "method"], sort=False):
        for sl, fn in SLICES.items():
            dd = d[fn(d)]
            if dd.empty or dd[dd.impl == "old"].empty:
                continue
            a, b = cluster_sums(dd[dd.impl == "old"]), cluster_sums(dd[dd.impl == "new"])
            out.append({"scenario": scn, "method": method, "slice": sl, **boot_diff(a, b, rng)})
    return out


def per_seed(rows: list[dict]) -> list[dict]:
    """new minus old for the whole-population slice, one line per seed: are the signs the same in every world?"""
    df = pd.DataFrame(rows)
    out = []
    for (seed, scn, method), d in df.groupby(["seed", "scenario", "method"], sort=False):
        a, b = cluster_sums(d[d.impl == "old"]).sum(), cluster_sums(d[d.impl == "new"]).sum()
        row = {"seed": int(seed), "scenario": scn, "method": method}
        for m in ("fill_rate", "mean_inventory_units", "expired_from_replenishment_per_case", "forecast_mae"):
            va, vb = MEASURES[m](a), MEASURES[m](b)
            row[m] = {"old": round(va, 4), "new": round(vb, 4), "diff": round(vb - va, 4)}
        out.append(row)
    return out


def versus_complete(summary: list[dict]) -> list[dict]:
    """How far each implementation's outcome is from its own complete-data outcome (same method, same slice): the corrected code should stay close to it."""
    base = {(r["method"], r["slice"]): r for r in summary if r["scenario"] == "complete"}
    out = []
    for r in summary:
        if r["scenario"] == "complete":
            continue
        b = base[(r["method"], r["slice"])]
        row = {"scenario": r["scenario"], "method": r["method"], "slice": r["slice"]}
        for m in ("fill_rate", "mean_inventory_units", "forecast_mae", "decision_availability"):
            row[m] = {"old_minus_complete": round(r[m]["old"] - b[m]["old"], 4), "new_minus_complete": round(r[m]["new"] - b[m]["new"], 4)}
        out.append(row)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/results/downstream_missing_data_development.json")
    ap.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    a = ap.parse_args()
    assert set(a.seeds) <= {9201, 9202, 9203}, "development seeds only"
    rows = [r for s in a.seeds for r in evaluate(s)]
    sens = [r for s in a.seeds for r in evaluate(s, fallback=True)]
    res = {"protocol": __doc__.split("\n\n")[0], "role": "development", "seeds": a.seeds, "horizon_days": HORIZON, "review_days": REVIEW, "service_z": Z, "case_dates_per_seed": N_CASE_DATES,
           "n_case_runs": len(rows), "summary": (summ := summarise(rows)), "versus_complete_data": versus_complete(summ), "per_seed": per_seed(rows),
           "sensitivity_known_mean_fallback": {"rule": "when the method gives no forecast but at least 14 of the last 28 days are known, order from the mean of the known days", "summary": [x for x in summarise(sens) if x["slice"] in ("all", "specialty")], "per_seed": per_seed(sens)}}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8")
    s = [r for r in res["summary"] if r["slice"] == "all"]
    for r in s:
        print(f"{r['scenario']:15s} {r['method']:12s} avail {r['decision_availability']['old']:.3f}->{r['decision_availability']['new']:.3f}  MAE {r['forecast_mae']['old']:.3f}->{r['forecast_mae']['new']:.3f}  "
              f"fill {r['fill_rate']['old']:.3f}->{r['fill_rate']['new']:.3f} [{r['fill_rate']['ci95'][0]:+.3f},{r['fill_rate']['ci95'][1]:+.3f}]  "
              f"expired/case {r['expired_units_per_case']['old']:.2f}->{r['expired_units_per_case']['new']:.2f}  inv {r['mean_inventory_units']['old']:.1f}->{r['mean_inventory_units']['new']:.1f}")
