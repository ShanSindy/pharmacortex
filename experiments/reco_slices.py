"""Service-versus-inventory trade-off by scenario slice, from a per-case results file (experiments/reco_longitudinal.py output).

    python experiments/reco_slices.py docs/results/reco_longitudinal_expiry_extended_review_aware.json [--out report.json]

Slices (analysis labels only; a policy never sees them): demand type (the generator's bursty 'specialty' class vs the other classes), supplier lead time
(nominal lead <= 3 days vs longer: the generator's four suppliers split at their median), starting cover (days of cover at the start, below vs above the median of
the cases in the file). For each slice and policy: pooled fill rate, stockout days per 100, mean units on hand, expired units per case (with expiry), and the
non-dominated set over fill (higher), units on hand (lower) and, with expiry, expired units (lower). Point estimates; no financial weighting and no acceptable
service or waste level is assumed. Supplier reliability (disruption windows) is not recorded per case and is not sliced."""
import argparse
import json
from pathlib import Path

from pharmacortex import reco_stats

BURSTY_CLASS = "specialty"
SHORT_LEAD_DAYS = 3.0
LEAD_CV_SPLIT = 0.35        # splits the generator's four suppliers (cv 0.25, 0.33, 0.33 | 0.42 at the nominal means, so the higher group is one supplier): an analysis choice, not a standard


def slices(rows: list[dict]) -> dict[str, list[dict]]:
    covers = sorted(r["start_cover_days"] for r in rows)
    median_cover = covers[len(covers) // 2] if covers else 0.0
    shares = sorted(r["disrupted_share"] for r in rows if "disrupted_share" in r)
    median_share = shares[len(shares) // 2] if shares else 0.0
    return {
        "all": rows,
        "demand: stable classes": [r for r in rows if r["med_class"] != BURSTY_CLASS],
        "demand: bursty (specialty)": [r for r in rows if r["med_class"] == BURSTY_CLASS],
        "supplier lead: short (<=3 d)": [r for r in rows if r["lead_mean"] <= SHORT_LEAD_DAYS],
        "supplier lead: long (>3 d)": [r for r in rows if r["lead_mean"] > SHORT_LEAD_DAYS],
        "supplier reliability: no disruption window in the replay": [r for r in rows if r.get("disrupted_share") == 0],
        "supplier reliability: disrupted for part of the replay": [r for r in rows if r.get("disrupted_share", 0) > 0],
        f"supplier disruption exposure: lower (<= median {median_share:.3f} of replay days)": [r for r in rows if "disrupted_share" in r and r["disrupted_share"] <= median_share],
        f"supplier disruption exposure: higher (> median {median_share:.3f})": [r for r in rows if "disrupted_share" in r and r["disrupted_share"] > median_share],
        "supplier lead variability: lower (sd/mean <= 0.35)": [r for r in rows if "lead_sd" in r and r["lead_sd"] / r["lead_mean"] <= LEAD_CV_SPLIT],
        "supplier lead variability: higher (sd/mean > 0.35)": [r for r in rows if "lead_sd" in r and r["lead_sd"] / r["lead_mean"] > LEAD_CV_SPLIT],
        f"start cover: low (<= median {median_cover:.1f} d)": [r for r in rows if r["start_cover_days"] <= median_cover],
        f"start cover: high (> median {median_cover:.1f} d)": [r for r in rows if r["start_cover_days"] > median_cover],
    }


def summarize(rows: list[dict], horizon: int, expiry: bool) -> dict[str, dict[str, float]]:
    out = {}
    for name in rows[0]["policies"]:
        ps = [r["policies"][name] for r in rows]
        n, demand = len(ps), sum(p["demand"] for p in ps)
        out[name] = {"fill_rate": 1.0 - sum(p["unmet"] for p in ps) / demand if demand else 1.0,
                     "stockout_days_per_100": 100.0 * sum(p["stockout_days"] for p in ps) / (n * horizon),
                     "mean_units_on_hand": sum(p["mean_on_hand"] for p in ps) / n,
                     "unmet_units_per_case": sum(p["unmet"] for p in ps) / n, "ending_units_on_hand": sum(p.get("ending_on_hand", 0.0) for p in ps) / n,
                     "orders_per_case": sum(p.get("n_orders", 0.0) for p in ps) / n, "units_ordered_per_case": sum(p.get("units_ordered", 0.0) for p in ps) / n,
                     "units_received_per_unit_ordered": (sum(p.get("units_received", 0.0) for p in ps) / sum(p.get("units_ordered", 0.0) for p in ps)) if sum(p.get("units_ordered", 0.0) for p in ps) else 1.0}
        if expiry:
            out[name]["expired_units_per_case"] = sum(p["expired_units"] for p in ps) / n
    return out


def report(results: dict) -> dict:
    rows, expiry, horizon = results["cases"], bool(results.get("expiry")), int(results["horizon_days"])
    direction = {"fill_rate": True, "mean_units_on_hand": False, **({"expired_units_per_case": False} if expiry else {})}
    out = {}
    for label, subset in slices(rows).items():
        if not subset:
            out[label] = {"n_cases": 0, "note": "no cases of this kind in the results file (older files lack the reliability labels; bursty items exist only when the run used --slow-movers)", "policies": {}, "non_dominated": []}
            continue
        pooled = summarize(subset, horizon, expiry)
        out[label] = {"n_cases": len(subset), "policies": pooled, "non_dominated": reco_stats.non_dominated({n: {m: p[m] for m in direction} for n, p in pooled.items()}, direction)}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    data = json.loads(Path(args.results).read_text())
    rep = report(data)
    print(f"{args.results}: role={data.get('role')} scenario={data.get('scenario', 'standard')} horizon={data['horizon_days']} expiry={data.get('expiry')}")
    for label, s in rep.items():
        print(f"\n[{label}] n={s['n_cases']}  non-dominated: {', '.join(s['non_dominated'])}")
        if not s["n_cases"]:
            print("  " + s["note"])
            continue
        cols = list(next(iter(s["policies"].values())))
        print(f"  {'policy':22s} " + " ".join(f"{c:>22s}" for c in cols))
        for n, p in s["policies"].items():
            print(f"  {n:22s} " + " ".join(f"{p[c]:22.3f}" for c in cols) + ("   *" if n in s["non_dominated"] else ""))
    if args.out:
        Path(args.out).write_text(json.dumps(rep, indent=1) + "\n")
