"""Replay the replenishment recommendation against simulated outcomes (src/pharmacortex/reco_eval.py).

    python experiments/reco_replay.py [--out docs/results/reco_replay.json]

Seeds and as_of days are fixed here; the recommendation is not tuned on these results. Synthetic data only."""
import argparse
import json
from pathlib import Path

import pandas as pd

from pharmacortex import reco_eval
from pharmacortex.synth import generate

SEEDS = (9101, 9102, 9103)          # not used by any other evaluation in this repository
AS_OF_DAYS = (400, 460, 520, 580, 640)
START = pd.Timestamp("2025-01-01")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/results/reco_replay.json")
    out = Path(ap.parse_args().out)
    runs = {}
    for seed in SEEDS:
        ds = generate(seed=seed)
        runs[str(seed)] = reco_eval.evaluate(ds, [START + pd.Timedelta(days=d) for d in AS_OF_DAYS])
    total = {name: {k: sum(r["policies"][name][k] * r["n_cases"] for r in runs.values()) / sum(r["n_cases"] for r in runs.values())
                    for k in next(iter(runs.values()))["policies"][name]} for name in reco_eval.POLICIES}
    result = {"seeds": SEEDS, "as_of_days": AS_OF_DAYS, "horizon_days": reco_eval.HORIZON, "n_cases": sum(r["n_cases"] for r in runs.values()),
              "pooled_policies": total, "per_seed": runs}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(f"{'policy':14s} {'fill':>7s} {'stockout cases':>15s} {'orders':>8s} {'units/case':>11s} {'end cover d':>12s}   (n={result['n_cases']})")
    for name, p in total.items():
        print(f"{name:14s} {p['fill_rate']:7.3f} {p['stockout_case_rate']:15.3f} {p['order_case_rate']:8.3f} {p['mean_units_ordered']:11.1f} {p['mean_ending_cover_days']:12.1f}")
