"""Tune risk thresholds on VALIDATION snapshots only, then report test once."""
import itertools
import json
import sys

sys.path.insert(0, "src")
import pandas as pd

from pharmacortex.risk import evaluate_risk
from pharmacortex.synth import generate, split_dates

d = generate(); a, b = split_dates()
snaps = [pd.Timestamp(x) for x in sorted(d.lots.date.unique())]
val = [x for x in snaps if a + pd.Timedelta(days=56) <= x <= b - pd.Timedelta(days=30)][::2]
test = [x for x in snaps if b <= x <= pd.Timestamp("2026-11-30")][::2]
f1 = lambda m: 2 * m["precision"] * m["recall"] / max(m["precision"] + m["recall"], 1e-9)  # noqa: E731
res = []
for buf, z in itertools.product([0.0, 1.0, 2.0, 3.0], [4.5, 6.0, 8.0]):
    r = evaluate_risk(d, val, {"so_buffer_days": buf, "z": z}, with_iforest=False)
    res.append((buf, z, f1(r["stockout_7d"]), f1(r["anomaly_robust_mad"])))
best_buf = max(res, key=lambda x: x[2])[0]; best_z = max(res, key=lambda x: x[3])[1]
print("validation grid (buffer, z, stockoutF1, anomalyF1):"); [print("  ", tuple(round(v, 3) for v in r)) for r in res]
chosen = {"so_buffer_days": best_buf, "z": best_z}
out = {"chosen_on_validation": chosen, "validation_snapshots": len(val), "test_snapshots": len(test),
       "validation": evaluate_risk(d, val, chosen), "test": evaluate_risk(d, test, chosen)}
json.dump(out, open("docs/results/risk_eval.json", "w"), indent=2, default=float)
for k in ("validation", "test"):
    print(k); [print("  ", n, {kk: (round(vv, 3) if isinstance(vv, float) else vv) for kk, vv in v.items()}) for n, v in out[k].items()]
