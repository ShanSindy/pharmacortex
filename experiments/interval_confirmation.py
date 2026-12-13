"""One-time confirmation of the interval change on fresh seeds (8301-8305; never used before).

Pre-registered (before running): the router is trained exactly as in production (method selection on validation). Coverage of the
80% interval on each seed's untouched test window is reported for (A) validation-only calibration, the previous rule, and (B) the new
train+validation calibration, overall and per class, with mean widths. No parameter is changed after seeing these numbers.
Output: docs/results/interval_confirmation.json (refuses to overwrite)."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from pharmacortex import lifecycle  # noqa: E402
from pharmacortex.forecast_eval import prepare  # noqa: E402
from pharmacortex.synth import generate  # noqa: E402

SEEDS = [8301, 8302, 8303, 8304, 8305]
OUT = Path("docs/results/interval_confirmation.json")


def main() -> None:
    if OUT.exists():
        raise SystemExit("already run; results are final")
    dss = [generate(seed=s, n_meds=30, days=730, slow_movers=6) for s in SEEDS]
    cfg = lifecycle.train_router(dss, SEEDS)          # B: production rule
    A = pd.concat([prepare(ds, s, 7)[0] for ds, s in zip(dss, SEEDS, strict=True)], ignore_index=True).dropna(subset=["y", "ma28"])
    val, test = A[A.split == "val"], A[A.split == "test"]
    res = {"seeds": SEEDS, "routes": {c: r["method"] for c, r in cfg["routes"].items()}, "nominal": 0.8, "variants": {}}
    for name in ("A_validation_only", "B_train_plus_validation"):
        cov, wid, by = [], [], {}
        for c, g in test.groupby("cls"):
            r = cfg["routes"].get(str(c), cfg["fallback"])
            m = r["method"]
            if name.startswith("A"):
                gv = val[val.cls == c]
                z = lifecycle._z(gv.y, gv[m].fillna(gv["ma28"])); z = z[np.isfinite(z)]
                zl, zh = np.quantile(z, 0.1), np.quantile(z, 0.9)
            else:
                zl, zh = r["z_lo"], r["z_hi"]
            p = g[m].fillna(g["ma28"]); sc = np.sqrt(np.maximum(p, 0.5))
            L, U = np.maximum(p + zl * sc, 0), p + zh * sc
            inside = (g.y >= L) & (g.y <= U)
            by[str(c)] = {"coverage": round(float(inside.mean()), 3), "width": round(float((U - L).mean()), 2), "n": int(len(g))}
            cov.append(inside.sum()); wid.append((U - L).sum())
        res["variants"][name] = {"coverage": round(float(sum(cov) / len(test)), 3), "width": round(float(sum(wid) / len(test)), 2), "by_class": by}
    res["test_WAPE_routed"] = cfg["metrics"]["test_WAPE"]; res["test_WAPE_ma28"] = cfg["metrics"]["test_ma28_WAPE"]
    OUT.write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
