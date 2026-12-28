"""Probabilistic stockout risk by seeded Monte Carlo. Deterministic given (snapshot, loc, med): the RNG is derived from
those, never from wall-clock or LLM output. Uses only data available at `snap.as_of`.

Model: demand per day ~ negative binomial around the trailing forecast (dispersion from trailing variance);
each open purchase order arrives at expected_date + delay and delivers qty * fill, where delay and fill are resampled
from the supplier's RECENT received orders (captures disruption windows) blended with its history; overdue orders arrive
after an extra delay conditional on already being late. No new orders are assumed placed inside the horizon (conservative
and documented). FEFO/expiry is handled elsewhere; this function is about availability."""
from __future__ import annotations

import copy
import hashlib
import threading
from collections import OrderedDict

import numpy as np
import pandas as pd

from .risk import HORIZON_DAYS, Snapshot

RECENT_DAYS = 45
MAX_VECTORISED_ORDERS = 2000      # the array version builds an n x n boolean matrix per series; beyond this the original scan is used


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


def _legacy_positions(po: pd.DataFrame, inv: pd.Series) -> tuple[list[float], list[float]]:
    """The original per-order pandas scan, kept as the exact reference and as the path for any data the vectorised version does not cover."""
    before, after = [], []
    for r in po.itertuples():
        if r.order_date not in inv.index:
            continue
        earlier = po[(po.order_date < r.order_date) & (po.receipt_date.isna() | (po.receipt_date > r.order_date))]
        out_q = float((earlier.qty_received.where(earlier.receipt_date.notna(), earlier.qty_ordered)).sum())
        pos = float(inv.loc[r.order_date]) + out_q
        before.append(pos); after.append(pos + float(r.qty_ordered))
    return before, after


def _vectorised_positions(po: pd.DataFrame, inv: pd.Series) -> tuple[list[float], list[float]] | None:
    """The same quantities with array operations: for every order, the units still outstanding from earlier orders (received quantity if received, else ordered).
    Exact equality with `_legacy_positions` holds because every quantity is an integer (sums of integer-valued floats are exact in any order); for anything else
    (non-integer quantities, a repeated inventory date, missing values) this returns None and the caller uses the legacy path, so the result never depends on the shortcut."""
    qo, qr = po.qty_ordered, po.qty_received
    if not (pd.api.types.is_integer_dtype(qo) and pd.api.types.is_integer_dtype(qr)) or not inv.index.is_unique:
        return None
    if qo.isna().any() or qr.isna().any() or inv.isna().any() or len(po) > MAX_VECTORISED_ORDERS:       # nullable integers with missing values, or an n x n matrix that would be large: the original scan
        return None
    od = po.order_date.to_numpy("datetime64[ns]")
    rd = po.receipt_date.to_numpy("datetime64[ns]")
    if np.isnat(od).any():
        return None
    contrib = np.where(np.isnat(rd), qo.to_numpy(float), qr.to_numpy(float))
    live = (od[None, :] < od[:, None]) & (np.isnat(rd)[None, :] | (rd[None, :] > od[:, None]))       # [i, j]: order j was earlier than order i and still outstanding at i
    out_q = (live * contrib[None, :]).sum(axis=1)
    on_hand = inv.reindex(po.order_date).to_numpy(float)
    keep = ~np.isnan(on_hand)
    pos = on_hand[keep] + out_q[keep]
    return pos.tolist(), (pos + qo.to_numpy(float)[keep]).tolist()


def infer_reorder_policy(snap: Snapshot, loc: str, med: str, min_orders: int = 4) -> tuple[float, float] | None:
    """Estimate the (reorder point s, order-up-to S) from this series' past orders: inventory position just before each order
    (on hand at order date + earlier orders still outstanding) and position after it. Uses only data <= as_of."""
    po = snap._po[(snap._po.location_id == loc) & (snap._po.med_id == med)].sort_values("order_date")
    if len(po) < min_orders:
        return None
    inv = snap._inv_hist[(snap._inv_hist.location_id == loc) & (snap._inv_hist.med_id == med)].set_index("date").on_hand
    fast = _vectorised_positions(po, inv)
    before, after = fast if fast is not None else _legacy_positions(po, inv)
    if len(before) < min_orders:
        return None
    return float(np.quantile(before, 0.9)), float(np.median(after))


def _compute_stockout_probability(snap: Snapshot, loc: str, med: str, horizon: int = HORIZON_DAYS, n_sims: int = 400, reorder: bool = True,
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
        return {"p_stockout": 0.0, "forecast_daily": 0.0, "dispersion": None, "n_sims": 0, "on_hand": on_hand, "pending_orders": len(pend),
                "source_id": f"riskprob:{loc}:{med}:{snap.as_of.date()}"}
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


# ---- per-snapshot memo -------------------------------------------------------------------------------------------------------------------------------------
CACHE_MAX_ENTRIES = 4096          # per snapshot; each entry is one small dict, so the bound is a few MB at most
CACHE_ENABLED = True


class _Memo:
    """Results of `_compute_stockout_probability` for one Snapshot object. The calculation is a pure function of (snapshot data, loc, med, horizon, n_sims, reorder,
    robust): its random generator is derived from (as_of, loc, med), never from time or global state, so an identical call gives an identical result. The memo lives on the
    snapshot, so it disappears with it (a refreshed snapshot starts empty; nothing is shared across snapshots or requests). Each entry also remembers the identity of the
    frames and mappings the calculation reads, and is ignored if any of them has been replaced on the snapshot since (tests and what-if code rebind them). Callers get
    a deep copy, so nobody can alter a stored result. Failed calculations are never stored.

    Limit: a change of a frame's *contents* in place (as opposed to replacing the frame on the snapshot) is not detected. The application builds a snapshot once and never
    mutates it (`tests/test_stockout_probability_memo.py::test_supported_read_paths_never_modify_a_snapshot` enforces that for every read path). Also not detected: replacing
    an item inside the `_series` dict other than the one a call uses, and monkeypatching `Snapshot.on_hand`/`pipeline` or module constants such as `RECENT_DAYS`.
    Copying: a memo is never copied or pickled with its snapshot (`__deepcopy__`/`__reduce__` give a copy a fresh, empty memo)."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.entries: OrderedDict[tuple, tuple[tuple, dict]] = OrderedDict()
        self.inflight: dict[tuple, tuple[tuple, threading.Event]] = {}
        self.hits = self.misses = self.evictions = 0

    def __deepcopy__(self, memo: dict) -> _Memo:
        return _Memo()

    def __reduce__(self) -> tuple:
        return (_Memo, ())


def _inputs(snap: Snapshot, loc: str, med: str) -> tuple:
    return (snap._inv, snap._inv_hist, snap._po, snap._series, snap._catalog, snap._series.get((loc, med)), snap.as_of)     # includes the series object actually used


def _same_inputs(a: tuple, b: tuple) -> bool:
    return all(x is y for x, y in zip(a[:-1], b[:-1], strict=True)) and a[-1] == b[-1]


def stockout_probability(snap: Snapshot, loc: str, med: str, horizon: int = HORIZON_DAYS, n_sims: int = 400, reorder: bool = True,
                         robust: bool = True) -> dict:
    """Memoised per snapshot; see `_Memo`. Concurrent identical requests share one computation (the first computes, the others wait and then read its result; if it
    fails they compute for themselves). `cache_info(snap)` reports hits, misses and size; `CACHE_ENABLED = False` bypasses the memo."""
    if not CACHE_ENABLED:
        return _compute_stockout_probability(snap, loc, med, horizon, n_sims, reorder, robust)
    memo: _Memo = snap.__dict__.setdefault("_riskprob_memo", _Memo())
    key = (loc, med, horizon, n_sims, reorder, robust)
    inputs = _inputs(snap, loc, med)
    while True:
        with memo.lock:
            got = memo.entries.get(key)
            if got is not None and _same_inputs(got[0], inputs):
                memo.entries.move_to_end(key); memo.hits += 1
                return copy.deepcopy(got[1])
            flight = memo.inflight.get(key)
            if flight is None or not _same_inputs(flight[0], inputs):
                done = threading.Event()
                memo.inflight[key] = (inputs, done); memo.misses += 1
                break                                                    # this caller computes
        flight[1].wait()                                                 # someone else is computing the same thing: wait, then re-check
    try:
        result = _compute_stockout_probability(snap, loc, med, horizon, n_sims, reorder, robust)
        with memo.lock:
            memo.entries[key] = (inputs, copy.deepcopy(result)); memo.entries.move_to_end(key)
            while len(memo.entries) > CACHE_MAX_ENTRIES:
                memo.entries.popitem(last=False); memo.evictions += 1
        return result
    finally:
        with memo.lock:
            if memo.inflight.get(key, (None, None))[1] is done:
                del memo.inflight[key]
        done.set()


def cache_info(snap: Snapshot) -> dict[str, int]:
    memo = snap.__dict__.get("_riskprob_memo")
    return {"hits": memo.hits, "misses": memo.misses, "evictions": memo.evictions, "entries": len(memo.entries)} if memo else {"hits": 0, "misses": 0, "evictions": 0, "entries": 0}
