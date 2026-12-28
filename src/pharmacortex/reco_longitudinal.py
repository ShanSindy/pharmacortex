"""Closed-loop (longitudinal) replay of replenishment policies on synthetic data. Evaluation only: nothing here places an order.

A policy is asked for an order quantity every `review_days` days (including day 0) for `horizon` days. Between decisions the simulated
world serves realized demand from stock, delivers earlier orders after their *realized* supplier lead time and fill, and records unmet
demand as lost sales (the same convention as `synth.generate`).

Information discipline: the policy is only given an `Observation` (history up to the decision day, its own orders and the receipts that
have already happened). Future demand, and the lead time and fill of orders still in transit, are never part of it; `tests/test_reco_longitudinal.py`
checks this by running two worlds that agree on the past and differ in the future. Lead time and fill for an order placed on day d come from
`realize(d)`, which does not depend on the policy, so every policy faces the same supply behaviour (paired comparison).

This module is the pure engine (no pandas, no Snapshot). `reco_eval.py` / `experiments/reco_longitudinal.py` connect it to the recommender.
All quantities are synthetic; results say nothing about real pharmacy performance."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field


@dataclass(frozen=True)
class OrderView:
    """What a buyer knows about an order: what was ordered and when it was expected; receipt facts only once they have happened."""
    placed_day: int
    qty_ordered: int
    expected_day: int
    received_day: int | None = None
    qty_received: int | None = None


@dataclass(frozen=True)
class Observation:
    day: int                                    # decision day, 0 = start of the replay
    on_hand: int
    on_hand_history: tuple[int, ...]            # end-of-day stock for days 1..day (empty on day 0)
    orders: tuple[OrderView, ...]               # every order known so far, including those open at the start


@dataclass(frozen=True)
class OpenOrder:
    """An order already placed at the start of the replay (the shared starting condition for every policy)."""
    placed_day: int                             # <= 0
    qty_ordered: int
    expected_day: int
    arrive_day: int                             # realized arrival (> 0; known to the world only)
    qty_received: int                           # realized quantity


@dataclass
class _Order:
    placed_day: int
    qty_ordered: int
    expected_day: int
    arrive_day: int
    qty_received: int
    received: bool = False


@dataclass
class Trace:
    """Per-day results for days 1..horizon, plus `ordered[d]` = quantity ordered at the end of day d (index 0 is the day-0 decision)."""
    demand: list[int] = field(default_factory=list)
    sold: list[int] = field(default_factory=list)
    unmet: list[int] = field(default_factory=list)
    on_hand: list[int] = field(default_factory=list)       # end of day
    received: list[int] = field(default_factory=list)      # arrivals at the start of the day
    ordered: list[int] = field(default_factory=list)
    expired: list[int] = field(default_factory=list)       # units written off at the start of the day because the lot expired
    expired_start: list[int] = field(default_factory=list)  # the part of `expired` that came from the starting stock (the rest came from replenishment orders)


def simulate_closed_loop(on_hand0: int, open_orders: Sequence[OpenOrder], demand: Sequence[float], decide: Callable[[Observation], int],
                         realize: Callable[[int], tuple[int, float]], review_days: int = 7, expected_lead: int = 3,
                         start_lots: Sequence[tuple[int, int]] | None = None, lot_life: Callable[[int], int] | None = None) -> Trace:
    """Run the replay for len(demand) days. Day order: arrivals are added, demand is served from stock (lost sales), end-of-day stock is
    recorded, then, on a review day, the policy decides. `decide` returns a quantity (<= 0: no order). `realize(day)` returns
    (lead_days >= 1, fill fraction in [0, 1]) for an order placed on that day; the order arrives `lead_days` later with int(qty * fill) units.
    `expected_lead` is the nominal lead time recorded as the order's expected date. Demand is truncated to whole units.

    Expiry (optional, synthetic assumption): `start_lots` is a list of (quantity, expiry_day) summing to `on_hand0`, and `lot_life(placed_day)` is the
    remaining shelf life in days of the lot delivered by the order placed that day. Each day: arrivals form new lots, lots with expiry_day <= day are
    written off (`Trace.expired`), then demand is served first-expiring-first-out. Without them nothing expires."""
    if review_days < 1:
        raise ValueError("review_days must be >= 1")
    horizon = len(demand)
    orders = [_Order(o.placed_day, o.qty_ordered, o.expected_day, o.arrive_day, o.qty_received) for o in open_orders]
    never = 10 ** 9
    lots: list[list[int]] = [[int(q), int(e), 0] for q, e in start_lots] if start_lots is not None else [[int(on_hand0), never, 0]]      # [qty, expiry day, 0 = starting stock / 1 = replenishment]
    if start_lots is not None and sum(q for q, _ in start_lots) != on_hand0:
        raise ValueError("start_lots must sum to on_hand0")
    if any(lot[1] <= 0 for lot in lots):
        raise ValueError("start lots must expire after day 0")
    tr = Trace()

    def decide_and_place(day: int) -> None:
        views = tuple(OrderView(o.placed_day, o.qty_ordered, o.expected_day, o.arrive_day if o.received else None, o.qty_received if o.received else None)
                      for o in orders)
        qty = max(int(decide(Observation(day, sum(lot[0] for lot in lots), tuple(tr.on_hand), views))), 0)
        if qty > 0:
            lead, fill = realize(day)
            if lead < 1 or not 0.0 <= fill <= 1.0:
                raise ValueError(f"realize({day}) returned an invalid lead/fill: {(lead, fill)}")
            orders.append(_Order(day, qty, day + expected_lead, day + int(lead), int(qty * fill)))
        tr.ordered.append(qty)

    decide_and_place(0)
    for day in range(1, horizon + 1):
        arrived = 0
        for o in orders:
            if not o.received and o.arrive_day <= day:
                o.received = True; arrived += o.qty_received
                if o.qty_received > 0:
                    lots.append([o.qty_received, never if lot_life is None else o.arrive_day + max(1, int(lot_life(o.placed_day))), 1])
        expired = sum(lot[0] for lot in lots if lot[1] <= day)
        expired_start = sum(lot[0] for lot in lots if lot[1] <= day and lot[2] == 0)
        lots[:] = [lot for lot in lots if lot[1] > day]
        lots.sort(key=lambda lot: lot[1])
        d = int(demand[day - 1])
        sold = 0
        for lot in lots:
            take = min(lot[0], d - sold); lot[0] -= take; sold += take
            if sold >= d:
                break
        lots[:] = [lot for lot in lots if lot[0] > 0]
        tr.demand.append(d); tr.sold.append(sold); tr.unmet.append(d - sold); tr.on_hand.append(sum(lot[0] for lot in lots)); tr.received.append(arrived)
        tr.expired.append(expired); tr.expired_start.append(expired_start)
        if day < horizon and day % review_days == 0:
            decide_and_place(day)
        else:
            tr.ordered.append(0)
    return tr


def summarize(tr: Trace) -> dict[str, float]:
    """Per-case outcome measures. `fill_rate` is None-free: 1.0 when there was no demand."""
    demand, unmet = sum(tr.demand), sum(tr.unmet)
    run = longest = 0
    for u in tr.unmet:
        run = run + 1 if u > 0 else 0
        longest = max(longest, run)
    n = len(tr.demand)
    return {"demand": float(demand), "unmet": float(unmet), "fill_rate": 1.0 - unmet / demand if demand else 1.0,
            "stockout_days": float(sum(1 for u in tr.unmet if u > 0)), "longest_stockout_days": float(longest),
            "mean_on_hand": sum(tr.on_hand) / n if n else 0.0, "ending_on_hand": float(tr.on_hand[-1]) if n else 0.0,
            "units_ordered": float(sum(tr.ordered)), "n_orders": float(sum(1 for q in tr.ordered if q > 0)),
            "units_received": float(sum(tr.received)), "expired_units": float(sum(tr.expired))}
