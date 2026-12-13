"""Interval under-coverage investigation (development data only).

Rolling protocol on the development seeds, using only days before the test window: for each 110-day evaluation block, interval
quantiles are calibrated on earlier data and coverage is measured on the block. The test windows of these seeds are never read
(rows with split == 'test' are dropped before anything else). Variants:
  A  recent: standardized residuals (y-p)/sqrt(p) from the preceding 110 days only (what validation-window calibration does)
  B  all-history: same scale, all preceding days (covers every season seen so far)
  C  all-history, relative scale (y-p)/max(p,1) (multiplicative errors)
  D  all-history, sqrt scale, per class AND per season half (rising/peak vs falling/off, by day of year)
Output: docs/results/interval_investigation.json"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from pharmacortex.forecast_eval import prepare  # noqa: E402
from pharmacortex.synth import generate  # noqa: E402

SEEDS = [2026, 11, 12, 13, 14]
METHOD = "robust_ma28"
H, LO, HI = 7, 0.1, 0.9


def season(d: pd.Series) -> np.ndarray:   # winter-peaked generator: "high" half = Oct-Mar
    return np.where(d.dt.month.isin([10, 11, 12, 1, 2, 3]), "high", "low")


def main() -> None:
    frames = []
    for s in SEEDS:
        ds = generate(seed=s, n_meds=30, days=730, slow_movers=6)
        F, _ = prepare(ds, s, H)
        F = F[F.split != "test"].dropna(subset=["y", METHOD]).copy()   # test windows are never used
        F["p"] = F[METHOD]; F["day"] = (F.date - F.date.min()).dt.days; F["season"] = season(F.date)
        frames.append(F)
    A = pd.concat(frames, ignore_index=True)
    sq = np.sqrt(np.maximum(A.p, 0.5)); rel = np.maximum(A.p, 1.0)
    A["z_sq"] = (A.y - A.p) / sq; A["z_rel"] = (A.y - A.p) / rel
    blocks = [(240, 350), (350, 460), (460, 570), (570, 620)]
    out = {"seeds": SEEDS, "method": METHOD, "horizon": H, "nominal": HI - LO, "blocks": [], "note": "test windows excluded; development data only"}
    rows = []
    for b0, b1 in blocks:
        E = A[(A.day >= b0) & (A.day < b1)]
        for cls, g in E.groupby("cls"):
            hist = A[(A.day < b0 - H) & (A.cls == cls)]
            recent = hist[hist.day >= b0 - H - 110]
            res = {}
            for name, C, col in (("A_recent_sqrt", recent, "z_sq"), ("B_all_sqrt", hist, "z_sq"), ("C_all_relative", hist, "z_rel")):
                lo, hi = np.quantile(C[col], LO), np.quantile(C[col], HI)
                scale = np.sqrt(np.maximum(g.p, 0.5)) if col == "z_sq" else np.maximum(g.p, 1.0)
                L, U = np.maximum(g.p + lo * scale, 0), g.p + hi * scale
                res[name] = (float(((g.y >= L) & (g.y <= U)).mean()), float((U - L).mean()))
            cov, wid = [], []
            for sea, gs in g.groupby("season"):
                hs = hist[hist.season == sea]
                if len(hs) < 200:
                    hs = hist
                lo, hi = np.quantile(hs.z_sq, LO), np.quantile(hs.z_sq, HI)
                sc = np.sqrt(np.maximum(gs.p, 0.5)); L, U = np.maximum(gs.p + lo * sc, 0), gs.p + hi * sc
                cov.append(((gs.y >= L) & (gs.y <= U)).sum()); wid.append((U - L).sum())
            res["D_all_sqrt_by_season"] = (float(sum(cov) / len(g)), float(sum(wid) / len(g)))
            for k, (c, w) in res.items():
                rows.append({"block": f"{b0}-{b1}", "cls": cls, "variant": k, "coverage": c, "width": w, "n": len(g)})
    R = pd.DataFrame(rows)
    wavg = lambda d, col: float(np.average(d[col], weights=d.n))  # noqa: E731
    out["by_variant"] = {v: {"coverage": round(wavg(g, "coverage"), 3), "width": round(wavg(g, "width"), 2),
                             "worst_class_block": round(float(g.coverage.min()), 3)} for v, g in R.groupby("variant")}
    out["respiratory"] = {v: {"coverage": round(wavg(g, "coverage"), 3), "width": round(wavg(g, "width"), 2), "by_block": {r.block: round(r.coverage, 3) for r in g.itertuples()}}
                          for v, g in R[R.cls == "respiratory"].groupby("variant")}
    out["by_class"] = {v: {c: round(wavg(gc, "coverage"), 3) for c, gc in g.groupby("cls")} for v, g in R.groupby("variant")}
    Path("docs/results/interval_investigation.json").write_text(json.dumps(out, indent=1))
    print(json.dumps({k: out[k] for k in ("by_variant", "respiratory", "by_class")}, indent=1))


if __name__ == "__main__":
    main()
