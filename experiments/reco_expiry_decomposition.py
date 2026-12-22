"""Where does the waste come from? Decomposes expired units in the extended closed-loop replay (development seeds only) for the default policy, naive cover,
review-aware z=0 and the review-aware candidate, on a catalog that includes intermittent 'specialty' items.

    python experiments/reco_expiry_decomposition.py [--slow-movers 6] [--role development] [--out FILE]

Per case and policy it separates expiry of the STARTING stock from expiry of stock that REPLENISHMENT ORDERS brought in, checks inventory conservation
(start + received = sold + expired + ending), and records per-decision diagnostics from `recommend.compute` (forecast, safety stock, trigger) against the
demand that actually followed. Counterfactual: 'excess over demand within life' is, for each received order, max(0, units - demand that arrived while that
lot was still alive), summed over orders. It ignores other stock and FEFO, so it is a diagnostic ceiling on avoidable replenishment waste, not a measure of it.
The sealed hold-out is refused here. Synthetic data only."""
import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from pharmacortex import reco_gate
from pharmacortex import reco_longitudinal_eval as L
from pharmacortex.reco_eval import CANDIDATES, POLICIES
from pharmacortex.reco_longitudinal import simulate_closed_loop
from pharmacortex.recommend import compute
from pharmacortex.synth import generate

SEEDS = {"development": (9201, 9202, 9203), "validation": (9301, 9302, 9303)}
START = pd.Timestamp("2025-01-01")
START_DAY, HORIZON = 307, 365
CONFIG = {"recommended": ("lead_only", None), "review_aware_z0.0": ("review_aware", 0.0), "review_aware": ("review_aware", None)}      # name -> (trigger, service_z)
NAMES = ("no_order", "naive_cover", "recommended", "review_aware_z0.0", "review_aware")


def policy_fn(name):
    return {**POLICIES, **CANDIDATES}[name]


def run(ds, case, name):
    bridge = L._Bridge(ds, case)
    fn = policy_fn(name)
    real, life = L.realizer(case), L.lot_lifer(case)
    log, orders = [], []
    demand = case.demand

    def decide(obs):
        snap = bridge.snapshot(obs)
        q = int(fn(snap, case.loc, case.med, case.lead_days))
        if name in CONFIG:
            c = compute(snap, case.loc, case.med, None, *CONFIG[name])
            h = max(1, int(math.ceil(c["horizon_days"])))
            future = sum(demand[obs.day:obs.day + h])
            log.append({"day": obs.day, "forecast": c["forecast_daily"], "horizon": h, "expected": c["expected_demand"], "actual": future, "safety": c["safety_stock"],
                        "position": c["position"], "by_risk": c["triggered_by_risk"], "by_point": c["triggered_by_reorder_point"], "capped": c["capped"], "qty": q, "var": c["variance"]})
        return q

    def realize(day):
        lead, fill = real(day)
        orders.append((day, lead, fill))
        return lead, fill

    tr = simulate_closed_loop(case.on_hand0, case.open_orders, demand, decide, realize, review_days=L.REVIEW_DAYS, expected_lead=case.expected_lead,
                              start_lots=case.start_lots, lot_life=life)
    placed = [(d, q) for d, q in enumerate(tr.ordered) if q > 0]
    excess = 0
    received_units = 0
    for (day, lead, fill), (_, q) in zip(orders, placed, strict=True):
        got = int(q * fill)
        arrive = day + int(lead)
        received_units += got if arrive <= HORIZON else 0
        end = arrive + max(1, int(life(day)))
        excess += max(0, got - sum(demand[arrive:end])) if arrive <= HORIZON else 0
    sold, exp, exp_start, ending = sum(tr.sold), sum(tr.expired), sum(tr.expired_start), tr.on_hand[-1]
    received = sum(tr.received)
    open_recv = sum(o.qty_received for o in case.open_orders if o.arrive_day <= HORIZON)          # arrivals of orders already open at t0 are in tr.received too
    return {"demand": sum(demand), "sold": sold, "unmet": sum(tr.unmet), "expired": exp, "expired_start": exp_start, "expired_repl": exp - exp_start, "received": received,
            "start": case.on_hand0, "ending": ending, "conservation_residual": case.on_hand0 + received - sold - exp - ending, "orders": len(placed), "units_ordered": sum(q for _, q in placed),
            "excess_over_demand_in_life": excess, "mean_on_hand": float(np.mean(tr.on_hand)), "open_order_units": open_recv, "log": log}


def summarize(rows, name, pick):
    ps = [r["p"][name] for r in rows if pick(r)]
    if not ps:
        return None
    n = len(ps)
    s = lambda k: sum(p[k] for p in ps)   # noqa: E731
    logs = [d for p in ps for d in p["log"]]
    out = {"cases": n, "demand_per_case": s("demand") / n, "fill": 1 - s("unmet") / s("demand") if s("demand") else 1.0, "mean_on_hand": s("mean_on_hand") / n, "start_units": s("start") / n,
           "expired": s("expired") / n, "expired_start": s("expired_start") / n, "expired_replenishment": s("expired_repl") / n, "received": s("received") / n,
           "replenishment_waste_rate": s("expired_repl") / max(1, s("received")), "orders": s("orders") / n, "units_ordered": s("units_ordered") / n,
           "excess_over_demand_in_life_ceiling": s("excess_over_demand_in_life") / n, "conservation_max_abs_residual": max(abs(p["conservation_residual"]) for p in ps),
           "cases_with_any_expiry": sum(p["expired"] > 0 for p in ps), "cases_with_replenishment_expiry": sum(p["expired_repl"] > 0 for p in ps)}
    if logs:
        fc = sum(d["forecast"] * d["horizon"] for d in logs); ac = sum(d["actual"] for d in logs)
        ordering = [d for d in logs if d["qty"] > 0]
        out.update({"decisions": len(logs), "orders_placed": len(ordering), "forecast_vs_actual_demand_ratio": fc / ac if ac else None,
                    "order_decisions_forecast_vs_actual_ratio": (sum(d["forecast"] * d["horizon"] for d in ordering) / max(1, sum(d["actual"] for d in ordering))) if ordering else None,
                    "mean_safety_stock_at_orders": float(np.mean([d["safety"] for d in ordering])) if ordering else None,
                    "mean_order_qty": float(np.mean([d["qty"] for d in ordering])) if ordering else None,
                    "share_orders_by_risk_only": float(np.mean([d["by_risk"] and not d["by_point"] for d in ordering])) if ordering else None,
                    "share_orders_capped_by_shelf_life": float(np.mean([d["capped"] for d in ordering])) if ordering else None,
                    "mean_actual_demand_over_horizon_at_orders": float(np.mean([d["actual"] for d in ordering])) if ordering else None})
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--slow-movers", type=int, default=6)
    ap.add_argument("--role", choices=sorted(SEEDS), default="development")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    rows = []
    for seed in SEEDS[a.role]:
        ds = generate(seed=seed, slow_movers=a.slow_movers)
        for loc in ds.locations.location_id:
            for med in ds.catalog.med_id:
                case = L.build_case(ds, loc, med, START + pd.Timedelta(days=START_DAY), HORIZON)
                if case is None or not case.lots_known:
                    continue
                rows.append({"seed": seed, "loc": loc, "med": med, "med_class": case.med_class, "shelf": case.shelf_life_days, "start_cover_days": case.start_cover_days,
                             "p": {n: run(ds, case, n) for n in NAMES}})
    slices = {"all": lambda r: True, "specialty": lambda r: r["med_class"] == "specialty", "other": lambda r: r["med_class"] != "specialty"}
    res = {"eval_version": reco_gate.EVAL_VERSION, "role": a.role, "seeds": SEEDS[a.role], "slow_movers": a.slow_movers, "start_day": START_DAY, "horizon_days": HORIZON, "n_cases": len(rows),
           "slices": {sn: {n: summarize(rows, n, f) for n in NAMES} for sn, f in slices.items()},
           "cases": [{k: r[k] for k in ("seed", "loc", "med", "med_class", "shelf", "start_cover_days")} | {"policies": {n: {k: v for k, v in p.items() if k != "log"} for n, p in r["p"].items()}} for r in rows]}
    out = Path(a.out or f"docs/results/reco_expiry_decomposition_{a.role}_slow{a.slow_movers}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=1, default=float) + "\n")
    for sn, d in res["slices"].items():
        print(f"\n== {sn} ==")
        for n, v in d.items():
            if v:
                print(f"{n:18s} n={v['cases']:3d} fill={v['fill']:.3f} onhand={v['mean_on_hand']:6.1f} exp={v['expired']:6.2f} (start {v['expired_start']:5.2f} / repl {v['expired_replenishment']:5.2f}) recv={v['received']:6.1f} "
                      f"repl-waste={v['replenishment_waste_rate']:.3f} orders={v['orders']:5.1f} ceiling={v['excess_over_demand_in_life_ceiling']:6.2f} resid={v['conservation_max_abs_residual']}")
