"""Paired, cluster-aware comparison report from a per-case replay results file (src/pharmacortex/reco_stats.py).

    python experiments/reco_compare.py docs/results/reco_longitudinal.json [--a recommended --b naive_cover] [--out report.json]

Prints, per metric and cluster definition, the estimate of (a - b), a 95% cluster-bootstrap interval and a verdict that is only
a_better / b_better / inconclusive / insufficient_evidence (a_lower / a_higher for trade-off quantities such as stock on hand and order count). It enforces nothing: there is no threshold here, and a clear difference on synthetic
data is not evidence about real pharmacy performance. Report the results file's role (development / validation / holdout) with any number quoted."""
import argparse
import json
from pathlib import Path

from pharmacortex import reco_stats

METRICS = ("fill_rate", "cases_with_stockout", "stockout_days", "mean_on_hand", "n_orders", "units_ordered")
EXPIRY_METRICS = ("expired_units",)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("results")
    ap.add_argument("--a", default="recommended")
    ap.add_argument("--b", default="naive_cover")
    ap.add_argument("--n-boot", type=int, default=4000)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    data = json.loads(Path(args.results).read_text())
    rows = data["cases"]
    clusters = [c for c in reco_stats.CLUSTERS if c != "supplier" or "supplier" in rows[0]]
    metrics = METRICS + (EXPIRY_METRICS if data.get("expiry") else ())
    report = [reco_stats.compare(rows, args.a, args.b, m, c, n_boot=args.n_boot) for m in metrics for c in clusters]
    print(f"{args.results}: role={data.get('role')} expiry={data.get('expiry')} cases={len(rows)}   ({args.a}) - ({args.b})")
    print(f"{'metric':22s} {'cluster':11s} {'k':>4s} {'estimate':>10s} {'95% interval':>24s}  verdict")
    for r in report:
        ci = f"[{r['ci'][0]:+.4f}, {r['ci'][1]:+.4f}]" if r["ci"] else "n/a"
        print(f"{r['metric']:22s} {r['cluster']:11s} {r['n_clusters']:4d} {r['estimate_a_minus_b']:+10.4f} {ci:>24s}  {r['verdict']}")
    if args.out:
        Path(args.out).write_text(json.dumps({"results_file": args.results, "role": data.get("role"), "comparisons": report}, indent=1) + "\n")
