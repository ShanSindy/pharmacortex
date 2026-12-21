"""Outcome replay of the advisory replenishment recommendation on synthetic data (evaluation only; nothing here places an order).

For each (as_of, location, medication) the policy sees only what `Snapshot` allows (data up to as_of), proposes one order, and the
order is replayed against the demand that actually followed in the simulation. Compared with two baselines: no order, and a
mean-demand cover rule without safety stock. Simplifications (also in docs/recommendation-evaluation.md): the new order arrives after the
supplier's nominal lead time, open orders arrive on their true dates, one order per case, no expiry or partial fills, one 21-day horizon."""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import pandas as pd

from .recommend import REVIEW_DAYS, recommend
from .risk import Snapshot
from .synth import Dataset

HORIZON = 21


def simulate(on_hand: float, arrivals: dict[int, float], demand: Sequence[float]) -> dict[str, float]:
    """Day by day: arrivals are added at the start of the day, then demand is served from stock. Arrivals after the horizon are ignored."""
    stock, unmet = float(on_hand), 0.0
    for day, d in enumerate(demand, start=1):
        stock += arrivals.get(day, 0.0)
        sold = min(stock, d)
        stock -= sold
        unmet += d - sold
    return {"demand": float(sum(demand)), "unmet": unmet, "ending_stock": stock}


def _no_order(snap: Snapshot, loc: str, med: str, lead_days: int) -> int:
    return 0


def _naive_cover(snap: Snapshot, loc: str, med: str, lead_days: int) -> int:
    """Order up to mean demand over lead time + review period, ignoring variability and shelf life."""
    position = snap.on_hand(loc, med) + sum(p["qty_ordered"] for p in snap.pipeline(loc, med))
    return int(math.ceil(max(0.0, snap.forecast_daily(loc, med) * (lead_days + REVIEW_DAYS) - position)))


def _recommended(snap: Snapshot, loc: str, med: str, lead_days: int) -> int:
    return int(recommend(snap, loc, med)["advised_qty"])


def _recommended_review_aware(snap: Snapshot, loc: str, med: str, lead_days: int) -> int:
    return int(recommend(snap, loc, med, trigger="review_aware")["advised_qty"])


POLICIES: dict[str, Callable[[Snapshot, str, str, int], int]] = {"no_order": _no_order, "naive_cover": _naive_cover, "recommended": _recommended}
CANDIDATES: dict[str, Callable[[Snapshot, str, str, int], int]] = {"review_aware": _recommended_review_aware}   # opt-in variants, never part of the default comparison
Z_SWEEP = (0.0, 0.84, 1.28, 2.05)       # safety-stock multipliers around the default 1.64 (about 50%, 80%, 90%, 98% cycle service level)


def _z_variant(trigger: str, z: float) -> Callable[[Snapshot, str, str, int], int]:
    return lambda snap, loc, med, lead_days: int(recommend(snap, loc, med, trigger=trigger, service_z=z)["advised_qty"])


for _trigger in ("lead_only", "review_aware"):          # configurations for the service-versus-inventory trade-off study (evaluation only)
    for _z in Z_SWEEP:
        CANDIDATES[f"{_trigger}_z{_z}"] = _z_variant(_trigger, _z)


def _open_arrivals(ds: Dataset, as_of: pd.Timestamp, loc: str, med: str) -> dict[int, float]:
    """Orders placed by as_of that arrive later: they arrive on their true receipt dates (the simulated world, not known to the policy)."""
    po = ds.purchase_orders
    po = po[(po.location_id == loc) & (po.med_id == med) & (po.order_date <= as_of) & po.receipt_date.notna() & (po.receipt_date > as_of)]
    out: dict[int, float] = {}
    for r in po.itertuples():
        day = int((r.receipt_date - as_of).days)
        out[day] = out.get(day, 0.0) + float(r.qty_received)
    return out


def replay_case(ds: Dataset, snap: Snapshot, loc: str, med: str, horizon: int = HORIZON) -> dict[str, dict[str, float]] | None:
    d = ds.demand
    future = d[(d.location_id == loc) & (d.med_id == med) & (d.date > snap.as_of) & (d.date <= snap.as_of + pd.Timedelta(days=horizon))].sort_values("date")
    if len(future) < horizon:
        return None                                   # not enough simulated future to judge this case
    sup = ds.catalog.set_index("med_id").loc[med, "supplier_id"]
    lead_days = max(1, round(float(ds.suppliers.set_index("supplier_id").loc[sup, "lead_mean"])))
    on_hand, open_arrivals = snap.on_hand(loc, med), _open_arrivals(ds, snap.as_of, loc, med)
    mean_daily = max(float(future.demanded.mean()), 1e-9)
    out = {}
    for name, policy in POLICIES.items():
        qty = policy(snap, loc, med, lead_days)       # decided from the snapshot only
        arrivals = dict(open_arrivals)
        if qty > 0:
            arrivals[lead_days] = arrivals.get(lead_days, 0.0) + qty
        r = simulate(on_hand, arrivals, future.demanded.tolist())
        out[name] = {**r, "ordered": float(qty), "ending_cover_days": r["ending_stock"] / mean_daily}
    return out


def evaluate(ds: Dataset, as_ofs: Sequence[pd.Timestamp], horizon: int = HORIZON) -> dict:
    """Aggregate over every (as_of, location, medication) with a full horizon. Deterministic for a given dataset."""
    acc = {n: {"demand": 0.0, "unmet": 0.0, "ordered": 0.0, "cover": 0.0, "stockouts": 0, "orders": 0} for n in POLICIES}
    n = 0
    for as_of in as_ofs:
        snap = Snapshot(ds, as_of)
        for loc in ds.locations.location_id:
            for med in ds.catalog.med_id:
                case = replay_case(ds, snap, loc, med, horizon)
                if case is None:
                    continue
                n += 1
                for name, r in case.items():
                    a = acc[name]
                    a["demand"] += r["demand"]; a["unmet"] += r["unmet"]; a["ordered"] += r["ordered"]; a["cover"] += r["ending_cover_days"]
                    a["stockouts"] += r["unmet"] > 0; a["orders"] += r["ordered"] > 0
    pol = {name: {"fill_rate": 1.0 - a["unmet"] / a["demand"] if a["demand"] else 1.0, "stockout_case_rate": a["stockouts"] / n if n else 0.0,
                  "order_case_rate": a["orders"] / n if n else 0.0, "mean_units_ordered": a["ordered"] / n if n else 0.0,
                  "mean_ending_cover_days": a["cover"] / n if n else 0.0} for name, a in acc.items()}
    return {"n_cases": n, "horizon_days": horizon, "policies": pol}
