"""Stockout detection: existing cover rule vs Monte-Carlo probability. Thresholds chosen on VALIDATION snapshots
(pooled over seeds); test reported once. Outcome = any recorded stockout day in (as_of, as_of+7]. Output: docs/results/stockout_benchmark.json"""
import json
import sys
import warnings

import numpy as np
import pandas as pd

sys.path.insert(0, "src")
warnings.filterwarnings("ignore")
from pharmacortex.risk import HORIZON_DAYS, Snapshot  # noqa: E402
from pharmacortex.risk_prob import stockout_probability  # noqa: E402
from pharmacortex.synth import generate, split_dates  # noqa: E402

SEEDS = [2026, 11, 12]
BUFFERS = [0.0, 1.0, 2.0, 3.0]
rows = []
a, b = split_dates()
last = pd.Timestamp("2025-01-01") + pd.Timedelta(days=729 - HORIZON_DAYS)
for seed in SEEDS:
    ds = generate(seed=seed, n_meds=30, days=730, slow_movers=6)
    so = ds.stockouts.groupby(["location_id", "med_id"]).date.apply(list).to_dict()
    cls = ds.catalog.set_index("med_id")["class"]
    for as_of in pd.date_range(a + pd.Timedelta(days=28), last, freq="7D"):
        split = "val" if as_of < b - pd.Timedelta(days=HORIZON_DAYS) else ("test" if as_of >= b else "gap")
        if split == "gap":
            continue
        snaps = {buf: Snapshot(ds, as_of, {"so_buffer_days": buf}) for buf in BUFFERS}
        for loc in ds.locations.location_id:
            for med in ds.catalog.med_id:
                y = any(as_of < d <= as_of + pd.Timedelta(days=HORIZON_DAYS) for d in so.get((loc, med), []))
                pr = stockout_probability(snaps[0.0], loc, med)
                pr0 = stockout_probability(snaps[0.0], loc, med, reorder=False, robust=False)
                row = {"seed": seed, "split": split, "date": as_of, "loc": loc, "med": med, "cls": cls[med], "y": y, "p": pr["p_stockout"], "p_v1": pr0["p_stockout"]}
                for buf in BUFFERS:
                    row[f"rule{buf}"] = bool(snaps[buf].stockout_risk(loc, med)["at_risk"])
                rows.append(row)
    print("seed", seed, "rows", len(rows), flush=True)
D = pd.DataFrame(rows)


def prf(y, f, beta=1.0):
    tp = int((y & f).sum()); fp = int((~y & f).sum()); fn = int((y & ~f).sum())
    p = tp / max(tp + fp, 1); r = tp / max(tp + fn, 1)
    fb = (1 + beta**2) * p * r / max(beta**2 * p + r, 1e-9)
    return {"precision": round(p, 3), "recall": round(r, 3), "F1": round(prf_f(p, r, 1), 3), "F2": round(prf_f(p, r, 2), 3), "tp": tp, "fp": fp, "fn": fn}, fb


def prf_f(p, r, beta): return (1 + beta**2) * p * r / max(beta**2 * p + r, 1e-9)


val, test = D[D.split == "val"], D[D.split == "test"]
res: dict = {"seeds": SEEDS, "val_rows": len(val), "test_rows": len(test), "base_rate_val": round(float(val.y.mean()), 4), "base_rate_test": round(float(test.y.mean()), 4)}
bufsel = max(BUFFERS, key=lambda k: prf(val.y, val[f"rule{k}"], 2)[1])
res["rule"] = {"buffer_chosen_on_val": bufsel, "val": prf(val.y, val[f"rule{bufsel}"])[0], "test": prf(test.y, test[f"rule{bufsel}"])[0],
               "test_default_buffer0": prf(test.y, test["rule0.0"])[0]}
ths = [round(t, 2) for t in np.arange(0.05, 0.96, 0.05)]
thsel = max(ths, key=lambda t: prf(val.y, val.p >= t, 2)[1])
res["probabilistic"] = {"threshold_chosen_on_val_F2": thsel, "val": prf(val.y, val.p >= thsel)[0], "test": prf(test.y, test.p >= thsel)[0]}
thf1 = max(ths, key=lambda t: prf(val.y, val.p >= t, 1)[1])
res["probabilistic_F1_threshold"] = {"threshold": thf1, "test": prf(test.y, test.p >= thf1)[0]}
res["brier_test"] = {"probabilistic": round(float(((test.p - test.y) ** 2).mean()), 4), "constant_base_rate": round(float(((val.y.mean() - test.y) ** 2).mean()), 4)}
bins = pd.cut(test.p, [0, 0.05, 0.1, 0.2, 0.4, 0.6, 0.8, 1.0001], include_lowest=True)
res["calibration_test"] = [{"bin": str(k), "n": int(len(g)), "mean_pred": round(float(g.p.mean()), 3), "observed": round(float(g.y.mean()), 3)} for k, g in test.groupby(bins, observed=True)]
res["by_class_test"] = {c: {"base_rate": round(float(g.y.mean()), 3), "rule": prf(g.y, g[f"rule{bufsel}"])[0], "prob": prf(g.y, g.p >= thsel)[0]} for c, g in test.groupby("cls")}
weeks_test = test.date.nunique() * len(SEEDS)
res["alerts_per_location_week_test"] = {"rule": round(float(test[f"rule{bufsel}"].sum() / (weeks_test * 3)), 2), "prob": round(float((test.p >= thsel).sum() / (weeks_test * 3)), 2)}
thv1 = max(ths, key=lambda t: prf(val.y, val.p_v1 >= t, 2)[1])
res["probabilistic_v1_no_reorder_no_robust"] = {"threshold": thv1, "test": prf(test.y, test.p_v1 >= thv1)[0], "brier_test": round(float(((test.p_v1 - test.y) ** 2).mean()), 4)}
bins1 = pd.cut(test.p, [0, 0.05, 0.1, 0.2, 0.4, 0.6, 0.8, 1.0001], include_lowest=True)
res["val_brier"] = {"probabilistic": round(float(((val.p - val.y) ** 2).mean()), 4), "v1": round(float(((val.p_v1 - val.y) ** 2).mean()), 4), "constant": round(float(((val.y.mean() - val.y) ** 2).mean()), 4)}
json.dump(res, open("docs/results/stockout_benchmark.json", "w"), indent=1)
print(json.dumps({k: res[k] for k in ("base_rate_val", "base_rate_test", "rule", "probabilistic", "probabilistic_F1_threshold", "brier_test", "alerts_per_location_week_test")}, indent=1))
