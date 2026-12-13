"""Why does the gradient-boosted model not beat the 28-day moving average? Diagnostic on VALIDATION only
(plus the oracle floor, which uses generator truth and tunes nothing). Output: docs/results/forecast_diagnosis.json"""
import json
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, "src")
from pharmacortex import forecast as fc  # noqa: E402
from pharmacortex.synth import generate, split_dates  # noqa: E402

SEEDS = [2026, 11, 12]
out: dict = {}
for seed in SEEDS:
    ds = generate(seed=seed, n_meds=30, days=730, slow_movers=6)
    tr_end, va_end = split_dates()
    W = fc.wide_demand(ds.demand)
    origins = W.index[56:-fc.H][::3]
    F = fc.build_frame(W, origins)
    # oracle: true mean over t+1..t+H (irreducible-noise floor, includes anomalies as unforecastable noise)
    tm = pd.DataFrame({k: v for k, v in ds.truth["demand_mean"].items()}, index=W.index)
    tm.columns = pd.MultiIndex.from_tuples(tm.columns, names=["location_id", "med_id"])
    fut = tm[::-1].rolling(fc.H, min_periods=fc.H).mean()[::-1].shift(-1)
    o = fut.loc[origins].stack(["location_id", "med_id"], future_stack=True).rename("oracle").reset_index()
    F = F.merge(o, on=["date", "location_id", "med_id"], how="left")
    F["cls"] = F["med_id"].map(ds.catalog.set_index("med_id")["class"])
    tr = F[F["date"] + pd.Timedelta(days=fc.H) < tr_end]
    va = F[(F["date"] >= tr_end) & (F["date"] + pd.Timedelta(days=fc.H) < va_end)].dropna(subset=fc.FEATURES + ["y"])

    def wape(y, p): return float(np.abs(p - y).sum() / y.sum())
    res = {"oracle_true_mean": wape(va.y, va.oracle), "ma28": wape(va.y, va.r28), "ma56": wape(va.y, va.r56)}
    gbm = fc.fit_gbm(tr, 0); res["gbm_current"] = wape(va.y, np.clip(gbm.predict(va[fc.FEATURES]), 0, None))
    # H2: seasonal features cannot be learned from <1 year of history
    f2 = [f for f in fc.FEATURES if f not in ("doy_sin", "doy_cos")]
    old = fc.FEATURES; fc.FEATURES = f2; g2 = fc.fit_gbm(tr, 0); res["gbm_no_doy"] = wape(va.y, np.clip(g2.predict(va[f2]), 0, None)); fc.FEATURES = old
    # H3: ratio target (predict y / r28) removes level learning, keeps shape
    d = tr.dropna(subset=fc.FEATURES + ["y"]); d = d[d.r28 > 0.5]
    from sklearn.ensemble import HistGradientBoostingRegressor
    rg = HistGradientBoostingRegressor(loss="squared_error", max_iter=200, learning_rate=0.05, max_leaf_nodes=8, min_samples_leaf=200, random_state=0)
    Xr = d[["dow", "r7", "r14", "r56", "sd28", "last"]].div(d.r28, axis=0).assign(dow=d.dow, cv=d.sd28 / d.r28)
    rg.fit(Xr, d.y / d.r28)
    vv = va[va.r28 > 0.5]
    Xv = vv[["dow", "r7", "r14", "r56", "sd28", "last"]].div(vv.r28, axis=0).assign(dow=vv.dow, cv=vv.sd28 / vv.r28)
    pr = va.r28.copy(); pr.loc[vv.index] = vv.r28 * np.clip(rg.predict(Xv), 0.2, 3)
    res["gbm_ratio_target"] = wape(va.y, pr)
    res["by_class"] = {c: {"oracle": wape(g.y, g.oracle), "ma28": wape(g.y, g.r28), "gbm_current": wape(g.y, np.clip(gbm.predict(g[fc.FEATURES]), 0, None)), "n": int(len(g))}
                       for c, g in va.groupby("cls")}
    out[str(seed)] = res
    print(seed, {k: round(v, 3) for k, v in res.items() if k != "by_class"}, flush=True)
json.dump(out, open("docs/results/forecast_diagnosis.json", "w"), indent=1)
