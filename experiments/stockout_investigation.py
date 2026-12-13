"""Stockout alert precision investigation (development data only; test windows are never touched).

Development seeds, weekly snapshots from day 120 to the end of validation. Per 8-week block: base rate, precision/recall at the
production threshold (0.15), ROC AUC, average precision and calibration (mean predicted vs observed). Question: does the low test
precision come from a weaker ranking or from a lower base rate with a fixed threshold? Also checks isotonic recalibration fitted on
earlier blocks (rolling). Output: docs/results/stockout_investigation.json"""
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import average_precision_score, roc_auc_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
warnings.filterwarnings("ignore")
from pharmacortex.risk import HORIZON_DAYS, Snapshot  # noqa: E402
from pharmacortex.risk_prob import stockout_probability  # noqa: E402
from pharmacortex.synth import START, generate, split_dates  # noqa: E402

SEEDS = [2026, 11]
TH = 0.15


def main() -> None:
    _, val_end = split_dates()
    rows = []
    for seed in SEEDS:
        ds = generate(seed=seed, n_meds=30, days=730, slow_movers=6)
        so = ds.stockouts.groupby(["location_id", "med_id"]).date.apply(list).to_dict()
        for as_of in pd.date_range(START + pd.Timedelta(days=120), val_end - pd.Timedelta(days=HORIZON_DAYS + 1), freq="14D"):
            snap = Snapshot(ds, as_of)
            for loc in ds.locations.location_id:
                for med in ds.catalog.med_id:
                    y = any(as_of < d <= as_of + pd.Timedelta(days=HORIZON_DAYS) for d in so.get((loc, med), []))
                    rows.append({"seed": seed, "date": as_of, "y": y, "p": stockout_probability(snap, loc, med)["p_stockout"]})
        print("seed", seed, len(rows), flush=True)
    D = pd.DataFrame(rows)
    D["block"] = ((D.date - D.date.min()).dt.days // 56).astype(int)
    blocks, iso_brier = [], []
    for b, g in D.groupby("block"):
        f = g.p >= TH; tp = int((g.y & f).sum()); fp = int((~g.y & f).sum()); fn = int((g.y & ~f).sum())
        row = {"block": int(b), "start": str(g.date.min().date()), "n": int(len(g)), "base_rate": round(float(g.y.mean()), 4),
               "precision": round(tp / max(tp + fp, 1), 3), "recall": round(tp / max(tp + fn, 1), 3),
               "roc_auc": round(float(roc_auc_score(g.y, g.p)), 3) if g.y.nunique() > 1 else None,
               "avg_precision": round(float(average_precision_score(g.y, g.p)), 3) if g.y.any() else None,
               "mean_p": round(float(g.p.mean()), 4), "brier": round(float(((g.p - g.y) ** 2).mean()), 4)}
        prev = D[D.block < b]
        if len(prev) > 2000 and prev.y.any():
            iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(prev.p, prev.y)
            q = iso.predict(g.p)
            row["brier_isotonic"] = round(float(((q - g.y) ** 2).mean()), 4)
            iso_brier.append((row["brier"], row["brier_isotonic"], len(g)))
        blocks.append(row)
    B = pd.DataFrame(blocks).dropna(subset=["roc_auc"])
    out = {"seeds": SEEDS, "threshold": TH, "note": "development data only (train + validation periods)", "blocks": blocks,
           "corr_precision_vs_base_rate": round(float(np.corrcoef(B.precision, B.base_rate)[0, 1]), 3),
           "roc_auc_range": [float(B.roc_auc.min()), float(B.roc_auc.max())], "base_rate_range": [float(B.base_rate.min()), float(B.base_rate.max())]}
    if iso_brier:
        w = np.array([n for *_, n in iso_brier])
        out["brier_raw_vs_isotonic_rolling"] = [round(float(np.average([a for a, _, _ in iso_brier], weights=w)), 4), round(float(np.average([b for _, b, _ in iso_brier], weights=w)), 4)]
    Path("docs/results/stockout_investigation.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps({k: v for k, v in out.items() if k != "blocks"}, indent=1))
    print(pd.DataFrame(blocks).to_string(index=False))


if __name__ == "__main__":
    main()
