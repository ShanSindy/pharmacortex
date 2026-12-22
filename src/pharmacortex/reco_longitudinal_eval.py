"""Connects the closed-loop engine (`reco_longitudinal`) to the synthetic `Dataset` and to the replenishment policies in `reco_eval`.

Every policy of a case starts from the same state at day t0: the same stock, the same orders already in transit (with their true arrival,
known to the world only) and the same history. The policy sees a `Snapshot` built *only* from that history plus the Observation of the
replay so far; realized demand after the decision day is never put into the frames it reads. Supplier lead time and fill for a new
order come from the world's own generative process (`synth.generate`: normal lead time, 3x lead and 60 % fill during a disruption
window) with randomness keyed to (seed, location, medication, t0, decision day), so it is the same for every policy."""
from __future__ import annotations

import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .reco_eval import CANDIDATES, POLICIES
from .reco_longitudinal import Observation, OpenOrder, simulate_closed_loop, summarize
from .risk import Snapshot
from .synth import Dataset

HORIZON_DAYS = 84
REVIEW_DAYS = 7


@dataclass(frozen=True)
class Case:
    loc: str
    med: str
    t0: pd.Timestamp
    on_hand0: int
    open_orders: tuple[OpenOrder, ...]
    demand: tuple[int, ...]
    lead_days: int                  # nominal supplier lead time (rounded), as used by the baselines
    expected_lead: int
    supplier: str
    lead_mean: float
    lead_sd: float
    disrupted_days: frozenset[int]  # replay days (relative to t0) on which the supplier is in a disruption window
    seed: int
    start_lots: tuple[tuple[int, int], ...] = ()   # (quantity, expiry day relative to t0) from the dataset's lot snapshot at t0
    lots_known: bool = False                       # True when the snapshot at t0 matches the stock (an empty snapshot with zero stock is consistent)
    shelf_life_days: int = 0
    med_class: str = ""                            # catalog class (analysis slice only; a policy never sees it)
    start_cover_days: float = 0.0                  # on_hand0 / trailing 28-day mean demand at t0 (analysis slice only)
    unit_cost: float = 0.0                         # synthetic unit cost from the catalog (used only to value units, never by a policy)


def build_case(ds: Dataset, loc: str, med: str, t0: pd.Timestamp, horizon: int = HORIZON_DAYS) -> Case | None:
    t0 = pd.Timestamp(t0)
    d = ds.demand
    fut = d[(d.location_id == loc) & (d.med_id == med) & (d.date > t0) & (d.date <= t0 + pd.Timedelta(days=horizon))].sort_values("date")
    if len(fut) < horizon:
        return None
    inv = ds.inventory[(ds.inventory.location_id == loc) & (ds.inventory.med_id == med) & (ds.inventory.date == t0)]
    if inv.empty:
        return None
    cat = ds.catalog.set_index("med_id").loc[med]
    sup = ds.suppliers.set_index("supplier_id").loc[cat.supplier_id]
    po = ds.purchase_orders
    po = po[(po.location_id == loc) & (po.med_id == med) & (po.order_date <= t0) & ((po.receipt_date > t0) | po.receipt_date.isna())]
    far = horizon + 10_000                                 # an order the dataset never received: never arrives inside the replay
    opens = tuple(OpenOrder(int((r.order_date - t0).days), int(r.qty_ordered), int((r.expected_date - t0).days),
                            int((r.receipt_date - t0).days) if pd.notna(r.receipt_date) else far, int(r.qty_received) if pd.notna(r.receipt_date) else 0)
                  for r in po.itertuples())
    windows = ds.truth["disruptions"]
    windows = windows[windows.supplier_id == cat.supplier_id]
    disrupted = frozenset(day for day in range(horizon + 1) if ((windows.start <= t0 + pd.Timedelta(days=day)) & (windows.end >= t0 + pd.Timedelta(days=day))).any())
    on_hand0 = int(inv.on_hand.iloc[0])
    hist = d[(d.location_id == loc) & (d.med_id == med) & (d.date <= t0)].sort_values("date").demanded.iloc[-28:]
    trailing = float(hist.mean()) if len(hist) else 0.0
    lots = ds.lots[(ds.lots.location_id == loc) & (ds.lots.med_id == med) & (ds.lots.date == t0)]
    start_lots = tuple((int(r.qty), int((r.expiry - t0).days)) for r in lots.itertuples())
    lots_known = sum(q for q, _ in start_lots) == on_hand0 and all(e > 0 for _, e in start_lots)
    if not lots_known:
        start_lots = ()                                   # t0 is not a lot-snapshot day (or the snapshot disagrees with stock): no expiry replay
    return Case(loc, med, t0, on_hand0, opens, tuple(int(x) for x in fut.demanded), max(1, round(float(sup.lead_mean))),
                int(round(float(sup.lead_mean))), str(cat.supplier_id), float(sup.lead_mean), float(sup.lead_sd), disrupted, int(ds.truth["seed"]),
                start_lots, lots_known, int(cat.shelf_life_days), str(cat["class"]), round(on_hand0 / trailing, 1) if trailing > 0 else 999.0, float(cat.unit_cost))


def realizer(case: Case) -> Callable[[int], tuple[int, float]]:
    """(lead days, fill fraction) of an order placed on replay day `day`; independent of which policy placed it."""
    def realize(day: int) -> tuple[int, float]:
        rng = np.random.default_rng([case.seed, zlib.crc32(case.loc.encode()), zlib.crc32(case.med.encode()), int(case.t0.value // 86_400_000_000_000), day])
        f = 3.0 if day in case.disrupted_days else 1.0
        return max(1, int(round(rng.normal(case.lead_mean * f, case.lead_sd * f)))), (0.6 if day in case.disrupted_days else 1.0)
    return realize


def lot_lifer(case: Case) -> Callable[[int], int]:
    """Remaining shelf life (days) of the lot delivered by the order placed on replay day `day`: the generator's 35-90 % of the catalog shelf life.
    A synthetic assumption, drawn independently of the policy (its own random stream)."""
    def life(day: int) -> int:
        rng = np.random.default_rng([case.seed, zlib.crc32(case.loc.encode()), zlib.crc32(case.med.encode()), int(case.t0.value // 86_400_000_000_000), day + 100_000, 1])   # orders open at the start have day <= 0
        return max(1, int(case.shelf_life_days * rng.uniform(0.35, 0.9)))
    return life


class _Bridge:
    """Builds the Snapshot a policy sees from the shared history and the Observation."""

    def __init__(self, ds: Dataset, case: Case):
        self.case, self.ds = case, ds
        t0, loc, med = case.t0, case.loc, case.med
        pair = lambda df: df[(df.location_id == loc) & (df.med_id == med)]   # noqa: E731
        self.demand = pair(ds.demand[ds.demand.date <= t0 + pd.Timedelta(days=len(case.demand) + 1)])
        self.inventory = pair(ds.inventory[ds.inventory.date <= t0])
        self.lots = pair(ds.lots[ds.lots.date <= t0])
        self.po = ds.purchase_orders[(ds.purchase_orders.supplier_id == case.supplier) & (ds.purchase_orders.order_date <= t0)]
        self.n_open = len(case.open_orders)

    def snapshot(self, obs: Observation) -> Snapshot:
        c, t0 = self.case, self.case.t0
        as_of = t0 + pd.Timedelta(days=obs.day)
        inv = pd.concat([self.inventory, pd.DataFrame({"date": [t0 + pd.Timedelta(days=i + 1) for i in range(len(obs.on_hand_history))],
                                                       "location_id": c.loc, "med_id": c.med, "on_hand": list(obs.on_hand_history)})], ignore_index=True)
        new = [{"po_id": f"SIM-{i:04d}", "location_id": c.loc, "med_id": c.med, "supplier_id": c.supplier, "order_date": t0 + pd.Timedelta(days=o.placed_day),
                "expected_date": t0 + pd.Timedelta(days=o.expected_day),
                "receipt_date": t0 + pd.Timedelta(days=o.received_day) if o.received_day is not None else pd.NaT,
                "qty_ordered": o.qty_ordered, "qty_received": o.qty_received or 0} for i, o in enumerate(obs.orders[self.n_open:])]
        po = pd.concat([self.po, pd.DataFrame(new, columns=self.po.columns)], ignore_index=True) if new else self.po
        empty = pd.DataFrame(columns=["date", "location_id", "med_id"])
        ds = Dataset(catalog=self.ds.catalog, locations=self.ds.locations, suppliers=self.ds.suppliers, demand=self.demand[self.demand.date <= as_of],
                     inventory=inv, lots=self.lots, purchase_orders=po, stockouts=empty, waste=empty, truth={})
        snap = Snapshot(ds, as_of)
        if snap.on_hand(c.loc, c.med) != obs.on_hand:
            raise AssertionError("snapshot stock does not match the replay state")
        return snap


def run_case(ds: Dataset, case: Case, policy: Callable, review_days: int = REVIEW_DAYS, expiry: bool = False) -> dict[str, float]:
    """Outcome of one policy on one case. With `expiry=True` the case needs lot-level starting stock (`case.lots_known`) and the replay writes off
    expired units; without it nothing expires (the earlier, simpler model)."""
    if expiry and not case.lots_known:
        raise ValueError("expiry replay needs lot-level starting stock; start on a lot-snapshot day")
    bridge = _Bridge(ds, case)
    decide = lambda obs: int(policy(bridge.snapshot(obs), case.loc, case.med, case.lead_days))   # noqa: E731
    tr = simulate_closed_loop(case.on_hand0, case.open_orders, case.demand, decide, realizer(case), review_days=review_days, expected_lead=case.expected_lead,
                              start_lots=case.start_lots if expiry else None, lot_life=lot_lifer(case) if expiry else None)
    out = summarize(tr)
    mean_demand = sum(case.demand) / len(case.demand)
    out["ending_cover_days"] = out["ending_on_hand"] / mean_demand if mean_demand > 0 else 0.0
    out["turnover"] = sum(tr.sold) / out["mean_on_hand"] if out["mean_on_hand"] > 0 else 0.0           # units sold per unit of average stock over the horizon
    out["expired_value"] = out["expired_units"] * case.unit_cost                                         # synthetic catalog cost
    out["mean_on_hand_value"] = out["mean_on_hand"] * case.unit_cost
    return out


def evaluate(ds: Dataset, t0s: Sequence[pd.Timestamp], horizon: int = HORIZON_DAYS, review_days: int = REVIEW_DAYS,
             pairs: Sequence[tuple[str, str]] | None = None, expiry: bool = False, candidates: Sequence[str] = ()) -> list[dict]:
    """One row per (t0, location, medication) with a full horizon, holding the outcome of every policy. Deterministic for a dataset."""
    pairs = list(pairs) if pairs is not None else [(loc, med) for loc in ds.locations.location_id for med in ds.catalog.med_id]
    rows = []
    for t0 in t0s:
        for loc, med in pairs:
            case = build_case(ds, loc, med, t0, horizon)
            if case is None or (expiry and not case.lots_known):
                continue
            rows.append({"seed": case.seed, "t0": str(case.t0.date()), "loc": loc, "med": med, "supplier": case.supplier, "med_class": case.med_class, "lead_mean": case.lead_mean, "lead_sd": case.lead_sd,
                         "disrupted_share": round(len(case.disrupted_days) / (len(case.demand) + 1), 4),
                         "start_cover_days": case.start_cover_days, "case_start_on_hand": case.on_hand0,
                         "policies": {name: run_case(ds, case, fn, review_days, expiry) for name, fn in {**POLICIES, **{c: CANDIDATES[c] for c in candidates}}.items()}})
    return rows
