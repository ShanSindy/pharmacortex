"""Probabilistic stockout risk by seeded Monte Carlo. Deterministic given (snapshot, loc, med): the RNG is derived from
those, never from wall-clock or LLM output. Uses only data available at `snap.as_of`.

Model: demand per day ~ negative binomial around the trailing forecast (dispersion from trailing variance);
each open purchase order arrives at expected_date + delay and delivers qty * fill, where delay and fill are resampled
from the supplier's RECENT received orders (captures disruption windows) blended with its history; overdue orders arrive
after an extra delay conditional on already being late. No new orders are assumed placed inside the horizon (conservative
and documented). FEFO/expiry is handled elsewhere; this function is about availability."""
from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd

from .risk import HORIZON_DAYS, Snapshot

RECENT_DAYS = 45


def _rng(snap: Snapshot, loc: str, med: str, salt: int = 0) -> np.random.Generator:
    h = hashlib.sha256(f"{snap.as_of.date()}|{loc}|{med}|{salt}".encode()).digest()
    return np.random.default_rng(int.from_bytes(h[:8], "little"))


def supplier_history(snap: Snapshot, supplier: str) -> dict:
    """Delay (days, received - expected) and fill ratio samples from received orders; `recent` = last RECENT_DAYS by receipt."""
    po = snap._po
    done = po[(po.supplier_id == supplier) & po.receipt_date.notna()]
    if done.empty:
        return {"delay": np.array([0.0]), "fill": np.array([1.0]), "lead": np.array([3.0]), "recent_n": 0}
    delay = (done.receipt_date - done.expected_date).dt.days.to_numpy(float)
    fill = (done.qty_received / done.qty_ordered.clip(lower=1)).to_numpy(float)
    recent = (done.receipt_date >= snap.as_of - pd.Timedelta(days=RECENT_DAYS)).to_numpy()
    if recent.sum() >= 3:  # emphasise recent behaviour: recent samples counted 3x
        delay = np.concatenate([delay, np.repeat(delay[recent], 2)]); fill = np.concatenate([fill, np.repeat(fill[recent], 2)])
    lead = (done.receipt_date - done.order_date).dt.days.to_numpy(float).clip(min=1)
    if recent.sum() >= 3:
        lead = np.concatenate([lead, np.repeat(lead[recent], 2)])
    return {"delay": delay, "fill": fill, "lead": lead, "recent_n": int(recent.sum())}


def infer_reorder_policy(snap: Snapshot, loc: str, med: str, min_orders: int = 4) -> tuple[float, float] | None:
    """Estimate the (reorder point s, order-up-to S) from this series' past orders: inventory position just before each order
    (on hand at order date + earlier orders still outstanding) and position after it. Uses only data <= as_of."""
    po = snap._po[(snap._po.location_id == loc) & (snap._po.med_id == med)].sort_values("order_date")
    if len(po) < min_orders:
        return None
    inv = snap._inv_hist[(snap._inv_hist.location_id == loc) & (snap._inv_hist.med_id == med)].set_index("date").on_hand
    before, after = [], []
    for r in po.itertuples():
        if r.order_date not in inv.index:
            continue
        earlier = po[(po.order_date < r.order_date) & (po.receipt_date.isna() | (po.receipt_date > r.order_date))]
        out_q = float((earlier.qty_received.where(earlier.receipt_date.notna(), earlier.qty_ordered)).sum())
        pos = float(inv.loc[r.order_date]) + out_q
        before.append(pos); after.append(pos + float(r.qty_ordered))
    if len(before) < min_orders:
        return None
    return float(np.quantile(before, 0.9)), float(np.median(after))


def stockout_probability(snap: Snapshot, loc: str, med: str, horizon: int = HORIZON_DAYS, n_sims: int = 400, reorder: bool = True,
                         robust: bool = True) -> dict:
    rng = _rng(snap, loc, med)
    s = snap._series[(loc, med)]
    recent = s.iloc[-28:]
    if robust:  # clip isolated spikes (3x+ the trailing median) so they do not inflate level or variance
        cap = float(recent.median()) * 2.5 + 8
        recent = recent.clip(upper=cap)
    f = float(recent.mean())
    var = float(recent.var(ddof=1)) if len(recent) > 1 else f
    on_hand = snap.on_hand(loc, med)
    sup = snap._catalog.loc[med, "supplier_id"]
    hist = supplier_history(snap, sup)
    pend = snap.pipeline(loc, med)
    if f <= 0:
        return {"p_stockout": 0.0, "forecast_daily": 0.0, "dispersion": None, "n_sims": 0, "on_hand": on_hand, "pending_orders": len(pend)}
    # negative-binomial parameters (fall back to Poisson when var <= mean)
    if var > f * 1.05:
        r = f * f / (var - f); p = r / (r + f)
        draw = lambda size: rng.negative_binomial(r, p, size=size)  # noqa: E731
    else:
        draw = lambda size: rng.poisson(f, size=size)  # noqa: E731
    demand: np.ndarray = np.asarray(draw((n_sims, horizon)))                                # day 1..horizon
    stock = np.full(n_sims, float(on_hand))
    arrivals = np.zeros((n_sims, horizon + 1))                       # index = day offset (0 means already late arrivals land day 1)
    for po in pend:
        exp_off = (pd.Timestamp(po["expected_date"]) - snap.as_of).days
        fill = np.clip(rng.choice(hist["fill"], size=n_sims), 0, 1)
        if exp_off < 0:  # already late by `late` days: condition the delay on exceeding it; else assume a short extra wait
            late = -exp_off
            tail = hist["delay"][hist["delay"] > late]
            delay = rng.choice(tail, size=n_sims) if len(tail) >= 3 else late + rng.geometric(0.4, size=n_sims)
        else:
            delay = rng.choice(hist["delay"], size=n_sims)
        arr = np.maximum(1, np.round(exp_off + delay)).astype(int)
        qty = po["qty_ordered"] * fill
        ok = arr <= horizon
        arrivals[np.nonzero(ok)[0], arr[ok]] += qty[ok]
    out = np.zeros(n_sims, dtype=bool)
    policy = infer_reorder_policy(snap, loc, med) if reorder else None
    outstanding = np.zeros(n_sims)
    for po in pend:
        outstanding += po["qty_ordered"] * 1.0
    extra = np.zeros((n_sims, horizon + 1))                          # arrivals of orders placed inside the simulation
    for d in range(1, horizon + 1):
        stock = stock + arrivals[:, d] + extra[:, d]
        outstanding = np.maximum(outstanding - arrivals[:, d] - extra[:, d], 0)
        out |= demand[:, d - 1] > stock
        stock = np.maximum(stock - demand[:, d - 1], 0)
        if policy is not None:                                       # (s, S) review at end of day, as the series' history shows
            position = stock + outstanding
            trig = position <= policy[0]
            if trig.any():
                lead = np.maximum(1, np.round(rng.choice(hist["lead"], size=n_sims))).astype(int)
                fill = np.clip(rng.choice(hist["fill"], size=n_sims), 0, 1)
                qty = np.where(trig, (policy[1] - position) * fill, 0.0)
                outstanding += np.where(trig, policy[1] - position, 0.0) * 1.0
                land = d + lead
                ok = trig & (land <= horizon)
                extra[np.nonzero(ok)[0], land[ok]] += qty[ok]
    return {"p_stockout": float(out.mean()), "forecast_daily": round(f, 3), "dispersion": round(var / f, 2), "n_sims": n_sims,
            "on_hand": on_hand, "pending_orders": len(pend), "recent_supplier_orders": hist["recent_n"], "policy": None if policy is None else [round(policy[0], 1), round(policy[1], 1)],
            "source_id": f"riskprob:{loc}:{med}:{snap.as_of.date()}"}
