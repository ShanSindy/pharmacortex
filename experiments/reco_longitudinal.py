"""Closed-loop replay of the replenishment policies (src/pharmacortex/reco_longitudinal_eval.py).

    python experiments/reco_longitudinal.py [--role development|validation|holdout] [--out FILE]
    python experiments/reco_longitudinal.py --expiry [--role ...]    # lots expire; adds waste measures

Scenario roles (see docs/recommendation-evaluation.md): `development` seeds 9201-9203 (already examined; used to find problems), `validation` seeds
9301-9303 (used to choose between candidate policies), `holdout` seeds 9401-9403 (sealed: run once, only for a frozen policy, never to tune; needs
--final-holdout and refuses to overwrite an earlier hold-out file). `--scenario standard` (default) starts at days 419 and 538 with an 84-day horizon; `extended`
starts at day 307 for 365 days; `sweep` starts at day 419 for 84 days (configuration sweeps). Review every 7 days.
Per-case rows are written so that a paired, cluster-aware comparison can be computed from them. Synthetic data only."""
import argparse
import json
from pathlib import Path

import pandas as pd

from pharmacortex import reco_gate
from pharmacortex import reco_longitudinal_eval as L
from pharmacortex.reco_eval import CANDIDATES
from pharmacortex.synth import generate

ROLES = {"development": (9201, 9202, 9203), "validation": (9301, 9302, 9303), "holdout": (9401, 9402, 9403)}
SCENARIOS = {   # lot snapshots exist on days with index % 7 == 6 (needed by the expiry extension); the dataset has 730 days
    "standard": {"start_days": (419, 538), "horizon": 84},
    "sweep": {"start_days": (419,), "horizon": 84},            # one start per pair: half the cost of "standard", used for configuration sweeps
    "extended": {"start_days": (307,), "horizon": 365},   # about 52 weekly decisions per case; months of history before the start act as warm-up
}
START = pd.Timestamp("2025-01-01")
KEYS = ("demand", "unmet", "stockout_days", "longest_stockout_days", "mean_on_hand", "ending_on_hand", "units_ordered", "n_orders", "units_received")
EXPIRY_KEYS = ("expired_units", "expired_value", "mean_on_hand_value", "ending_cover_days", "turnover")


def concentration(values: list[float], top: float = 0.1) -> float:
    """Share of the total held by the largest `top` fraction of cases (0.1 = what the top decile of cases accounts for). 0 if nothing is held."""
    total = sum(values)
    k = max(1, round(len(values) * top))
    return sum(sorted(values, reverse=True)[:k]) / total if total > 0 else 0.0


def pooled(rows: list[dict], horizon: int, expiry: bool = False) -> dict[str, dict[str, float]]:
    out = {}
    for name in rows[0]["policies"]:
        ps = [r["policies"][name] for r in rows]
        n, demand = len(ps), sum(p["demand"] for p in ps)
        out[name] = {"fill_rate": 1.0 - sum(p["unmet"] for p in ps) / demand if demand else 1.0,
                     "cases_with_stockout": sum(p["stockout_days"] > 0 for p in ps) / n,
                     "stockout_days_per_100": 100.0 * sum(p["stockout_days"] for p in ps) / (n * horizon),
                     "mean_longest_stockout_days": sum(p["longest_stockout_days"] for p in ps) / n,
                     "mean_on_hand_units": sum(p["mean_on_hand"] for p in ps) / n,
                     "orders_per_case": sum(p["n_orders"] for p in ps) / n, "units_ordered_per_case": sum(p["units_ordered"] for p in ps) / n}
        if expiry:
            start = sum(r["case_start_on_hand"] for r in rows)
            out[name].update({"expired_units_per_case": sum(p["expired_units"] for p in ps) / n,
                              "expired_share_of_units_available": sum(p["expired_units"] for p in ps) / (start + sum(p["units_received"] for p in ps)),
                              "expired_value_per_case": sum(p["expired_value"] for p in ps) / n, "mean_on_hand_value_per_case": sum(p["mean_on_hand_value"] for p in ps) / n,
                              "mean_ending_cover_days": sum(p["ending_cover_days"] for p in ps) / n, "mean_turnover": sum(p["turnover"] for p in ps) / n,
                              "top_decile_share_of_inventory_value": concentration([p["mean_on_hand_value"] for p in ps])})
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--slow-movers", type=int, default=0, help="append N intermittent/lumpy 'specialty' items to the catalog (synth.generate slow_movers)")
    ap.add_argument("--expiry", action="store_true", help="replay with lot expiry (synthetic shelf-life assumption) and report waste measures")
    ap.add_argument("--role", choices=sorted(ROLES), default="development")
    ap.add_argument("--scenario", choices=sorted(SCENARIOS), default="standard", help="standard: 84-day replay; extended: 365-day replay with many replenishment cycles")
    ap.add_argument("--candidate", action="append", default=[], choices=sorted(CANDIDATES), help="also evaluate an opt-in candidate policy (not part of the default comparison)")
    ap.add_argument("--final-holdout", action="store_true", help="required for --role holdout: a frozen policy is being evaluated once")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    SEEDS = ROLES[args.role]
    START_DAYS, HORIZON = SCENARIOS[args.scenario]["start_days"], SCENARIOS[args.scenario]["horizon"]
    tag = "_" + "_".join(args.candidate) if args.candidate else ""
    out = Path(args.out or ("docs/results/reco_longitudinal" + ("_expiry" if args.expiry else "") + ("" if args.scenario == "standard" else f"_{args.scenario}") + (f"_slow{args.slow_movers}" if args.slow_movers else "") + ("" if args.role == "development" else f"_{args.role}") + tag + ".json"))
    if args.role == "holdout":
        if not args.final_holdout:
            raise SystemExit("the hold-out seeds are sealed: pass --final-holdout only when evaluating a frozen policy, once")
        if out.exists():
            raise SystemExit(f"{out} already exists: the hold-out is run once and its result is never overwritten")
    rows: list[dict] = []
    for seed in SEEDS:
        rows += L.evaluate(generate(seed=seed, slow_movers=args.slow_movers), [START + pd.Timedelta(days=d) for d in START_DAYS], horizon=HORIZON, expiry=args.expiry, candidates=args.candidate)
    compact = [{**{k: r[k] for k in ("seed", "t0", "loc", "med", "supplier", "med_class", "lead_mean", "lead_sd", "disrupted_share", "start_cover_days", "case_start_on_hand")},
                "policies": {n: {k: round(p[k], 3) for k in KEYS + (EXPIRY_KEYS if args.expiry else ())} for n, p in r["policies"].items()}} for r in rows]
    result = {"eval_version": reco_gate.EVAL_VERSION, "role": args.role, "expiry": args.expiry, "seeds": SEEDS, "start_days": START_DAYS, "scenario": args.scenario, "slow_movers": args.slow_movers, "horizon_days": HORIZON, "review_days": L.REVIEW_DAYS,
              "n_cases": len(rows), "pooled": pooled(rows, HORIZON, args.expiry),
              "per_seed": {str(s): pooled([r for r in rows if r["seed"] == s], HORIZON, args.expiry) for s in SEEDS}, "cases": compact}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=1) + "\n")
    print(f"{'policy':13s} {'fill':>6s} {'cases w/ SO':>12s} {'SO days/100':>12s} {'longest SO':>11s} {'on-hand':>8s} {'orders':>7s} {'units':>7s}   (n={len(rows)})")
    for n, p in result["pooled"].items():
        print(f"{n:13s} {p['fill_rate']:6.3f} {p['cases_with_stockout']:12.3f} {p['stockout_days_per_100']:12.2f} {p['mean_longest_stockout_days']:11.2f} "
              f"{p['mean_on_hand_units']:8.1f} {p['orders_per_case']:7.2f} {p['units_ordered_per_case']:7.1f}")
    if args.expiry:
        print(f"\n{'policy':13s} {'expired/case':>12s} {'expired %':>10s} {'exp value':>10s} {'avg stock value':>16s} {'end cover d':>12s} {'turnover':>9s} {'top10% share':>13s}")
        for n, p in result["pooled"].items():
            print(f"{n:13s} {p['expired_units_per_case']:12.2f} {100 * p['expired_share_of_units_available']:10.2f} {p['expired_value_per_case']:10.1f} "
                  f"{p['mean_on_hand_value_per_case']:16.1f} {p['mean_ending_cover_days']:12.1f} {p['mean_turnover']:9.2f} {p['top_decile_share_of_inventory_value']:13.3f}")
