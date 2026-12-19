"""Closed-loop replay of the replenishment policies (src/pharmacortex/reco_longitudinal_eval.py).

    python experiments/reco_longitudinal.py [--out docs/results/reco_longitudinal.json]

DEVELOPMENT scenarios only: seeds 9201-9203, replay starts at days 419 and 538, 84-day horizon, review every 7 days. No policy was tuned on
these results. Per-case rows are written so that a paired, cluster-aware comparison can be computed from them. Synthetic data only."""
import argparse
import json
from pathlib import Path

import pandas as pd

from pharmacortex import reco_longitudinal_eval as L
from pharmacortex.reco_eval import POLICIES
from pharmacortex.synth import generate

SEEDS = (9201, 9202, 9203)
START_DAYS = (419, 538)   # lot snapshots exist on days with index % 7 == 6 (needed by the expiry extension)
START = pd.Timestamp("2025-01-01")
KEYS = ("demand", "unmet", "stockout_days", "longest_stockout_days", "mean_on_hand", "ending_on_hand", "units_ordered", "n_orders", "units_received")


def pooled(rows: list[dict], horizon: int) -> dict[str, dict[str, float]]:
    out = {}
    for name in POLICIES:
        ps = [r["policies"][name] for r in rows]
        n, demand = len(ps), sum(p["demand"] for p in ps)
        out[name] = {"fill_rate": 1.0 - sum(p["unmet"] for p in ps) / demand if demand else 1.0,
                     "cases_with_stockout": sum(p["stockout_days"] > 0 for p in ps) / n,
                     "stockout_days_per_100": 100.0 * sum(p["stockout_days"] for p in ps) / (n * horizon),
                     "mean_longest_stockout_days": sum(p["longest_stockout_days"] for p in ps) / n,
                     "mean_on_hand_units": sum(p["mean_on_hand"] for p in ps) / n,
                     "orders_per_case": sum(p["n_orders"] for p in ps) / n, "units_ordered_per_case": sum(p["units_ordered"] for p in ps) / n}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/results/reco_longitudinal.json")
    out = Path(ap.parse_args().out)
    rows: list[dict] = []
    for seed in SEEDS:
        rows += L.evaluate(generate(seed=seed), [START + pd.Timedelta(days=d) for d in START_DAYS])
    compact = [{**{k: r[k] for k in ("seed", "t0", "loc", "med", "case_start_on_hand")},
                "policies": {n: {k: round(p[k], 3) for k in KEYS} for n, p in r["policies"].items()}} for r in rows]
    result = {"role": "development", "seeds": SEEDS, "start_days": START_DAYS, "horizon_days": L.HORIZON_DAYS, "review_days": L.REVIEW_DAYS,
              "n_cases": len(rows), "pooled": pooled(rows, L.HORIZON_DAYS),
              "per_seed": {str(s): pooled([r for r in rows if r["seed"] == s], L.HORIZON_DAYS) for s in SEEDS}, "cases": compact}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1) + "\n")
    print(f"{'policy':13s} {'fill':>6s} {'cases w/ SO':>12s} {'SO days/100':>12s} {'longest SO':>11s} {'on-hand':>8s} {'orders':>7s} {'units':>7s}   (n={len(rows)})")
    for n, p in result["pooled"].items():
        print(f"{n:13s} {p['fill_rate']:6.3f} {p['cases_with_stockout']:12.3f} {p['stockout_days_per_100']:12.2f} {p['mean_longest_stockout_days']:11.2f} "
              f"{p['mean_on_hand_units']:8.1f} {p['orders_per_case']:7.2f} {p['units_ordered_per_case']:7.1f}")
