"""Multi-seed, multi-horizon rolling-origin forecasting benchmark (synthetic data).
Protocol: hyper-parameters (smoothing alphas) are chosen on VALIDATION pooled over seeds; the GBM uses fixed
hyper-parameters fitted on training origins only (targets end before the validation boundary). The TEST window is
evaluated once per configuration and never used for selection. Output: docs/results/forecast_benchmark.json"""
import json
import sys
import warnings

import numpy as np
import pandas as pd

sys.path.insert(0, "src")
warnings.filterwarnings("ignore")
from pharmacortex import forecast as fc  # noqa: E402
from pharmacortex import forecast_methods as fm  # noqa: E402
from pharmacortex.synth import generate, split_dates  # noqa: E402

SEEDS = [2026, 11, 12, 13, 14]
HORIZONS = [1, 7, 14]
ALPHAS = [0.03, 0.06, 0.1, 0.2]
TRAIN_END, VAL_END = split_dates()


def stack(F: pd.DataFrame, name: str) -> pd.Series:
    return F.stack(["location_id", "med_id"], future_stack=True).rename(name)


def prepare(seed: int, h: int):
    ds = generate(seed=seed, n_meds=30, days=730, slow_movers=6)
    W = fc.wide_demand(ds.demand)
    origins = W.index[56:-h][::3]
    base = fc.build_frame(W, origins, h)
    cls = ds.catalog.set_index("med_id")["class"]
    base["cls"] = base["med_id"].map(cls)
    zero_share = (W == 0).mean(); zs = zero_share.rename("zero_share").reset_index()
    base = base.merge(zs, on=["location_id", "med_id"], how="left")
    base["seed"] = seed
    methods: dict[str, pd.DataFrame] = {"naive_7d": W.rolling(7, min_periods=7).mean(), "ma28": fm.moving_average(W, h, 28),
                                       "ma56": fm.moving_average(W, h, 56), "robust_ma28": fm.robust_ma(W, h, 28), "snaive_364": fm.seasonal_naive(W, h, 364)}
    for a in ALPHAS:
        methods[f"ets_a{a}"] = fm.ets_weekly(W, h, a)
        for v in ("croston", "sba", "tsb"):
            methods[f"{v}_a{a}"] = fm.croston(W, h, a, v)
    key = ["date", "location_id", "med_id"]
    cols = {}
    for n, M in methods.items():
        s = M.loc[origins].stack(["location_id", "med_id"], future_stack=True).rename(n).reset_index()
        cols[n] = base[key].merge(s, on=key, how="left")[n].to_numpy()
    base = pd.concat([base, pd.DataFrame(cols, index=base.index)], axis=1)
    return base, list(methods)


def wape(y, p): return float(np.abs(p - y).sum() / max(y.sum(), 1e-9))
def mae(y, p): return float(np.abs(p - y).mean())
def bias(y, p): return float((p - y).sum() / max(y.sum(), 1e-9))


result: dict = {"seeds": SEEDS, "horizons": HORIZONS, "protocol": __doc__, "horizon": {}}
for h in HORIZONS:
    frames = []
    for seed in SEEDS:
        F, names = prepare(seed, h)
        F["split"] = np.where(F["date"] + pd.Timedelta(days=h) < TRAIN_END, "train",
                      np.where((F["date"] >= TRAIN_END) & (F["date"] + pd.Timedelta(days=h) < VAL_END), "val",
                      np.where(F["date"] >= VAL_END, "test", "gap")))
        # GBM: fixed hyper-parameters, fitted on this seed's training origins only
        tr = F[F.split == "train"]
        g = fc.fit_gbm(tr, seed)
        F["gbm"] = np.clip(g.predict(F[fc.FEATURES].fillna(-1)), 0, None)
        frames.append(F)
    A = pd.concat(frames, ignore_index=True)
    A = A.dropna(subset=["y"] + ["ma28", "naive_7d"])
    val = A[A.split == "val"]; test = A[A.split == "test"]
    cand = names + ["gbm"]
    val_w = {n: wape(val.y, val[n].fillna(val["ma28"])) for n in cand}
    fam = {}  # best alpha per family chosen on validation
    for n in cand:
        f = n.split("_a")[0]; fam.setdefault(f, []).append(n)
    chosen = {f: min(ns, key=lambda n: val_w[n]) for f, ns in fam.items()}
    sel = min(chosen.values(), key=lambda n: val_w[n])
    out = {"chosen_per_family": chosen, "selected_on_validation": sel, "val_wape": {n: round(val_w[n], 4) for n in chosen.values()}, "test": {}, "by_class": {}, "by_seed": {}, "intervals": {}}
    # class-aware routing: per demand class, the method with the best VALIDATION WAPE; evaluated on test once
    route = {c: min(chosen.values(), key=lambda n: wape(g.y, g[n].fillna(g["ma28"]))) for c, g in val.groupby("cls")}
    rp = pd.Series(np.nan, index=test.index)
    for c, n in route.items():
        m = test["cls"] == c; rp[m] = test.loc[m, n].fillna(test.loc[m, "ma28"])
    test = test.assign(routed=rp.fillna(test["ma28"]))
    out["routing"] = {"route": route, "test_WAPE": round(wape(test.y, test.routed), 4), "test_MAE": round(mae(test.y, test.routed), 4), "test_bias": round(bias(test.y, test.routed), 4)}
    for n in chosen.values():
        p = test[n].fillna(test["ma28"]); out["test"][n] = {"WAPE": round(wape(test.y, p), 4), "MAE": round(mae(test.y, p), 4), "bias": round(bias(test.y, p), 4), "n": int(len(test))}
    for c, gdf in test.groupby("cls"):
        out["by_class"][c] = {n: round(wape(gdf.y, gdf[n].fillna(gdf["ma28"])), 4) for n in chosen.values()}
        out["by_class"][c]["n"] = int(len(gdf))
    for sd, gdf in test.groupby("seed"):
        out["by_seed"][str(sd)] = {n: round(wape(gdf.y, gdf[n].fillna(gdf["ma28"])), 4) for n in chosen.values()}
    # prediction intervals: standardised residuals from VALIDATION, coverage measured on TEST
    for n in (sel, "gbm", "ma28"):
        pv = val[n].fillna(val["ma28"]); pt = test[n].fillna(test["ma28"])
        z = ((val.y - pv) / np.sqrt(np.maximum(pv, 0.5))).to_numpy()
        lo, hi = np.quantile(z, [0.1, 0.9])
        L = np.maximum(pt + lo * np.sqrt(np.maximum(pt, 0.5)), 0); U = pt + hi * np.sqrt(np.maximum(pt, 0.5))
        out["intervals"][n] = {"nominal": 0.8, "coverage_test": round(float(((test.y >= L) & (test.y <= U)).mean()), 3),
                               "mean_width": round(float((U - L).mean()), 3)}
        covered = (test.y >= L) & (test.y <= U)
        cov_by = {c: round(float(v), 3) for c, v in covered.groupby(test["cls"]).mean().items()}
        out["intervals"][n]["coverage_by_class"] = cov_by
    result["horizon"][str(h)] = out
    print(h, "selected", sel, {k: v["WAPE"] for k, v in out["test"].items()}, flush=True)
json.dump(result, open("docs/results/forecast_benchmark.json", "w"), indent=1)
