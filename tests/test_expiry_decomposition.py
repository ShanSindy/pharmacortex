"""The replay separates expiry of starting stock from expiry of replenished stock, and conserves inventory."""
import random

from pharmacortex.reco_longitudinal import simulate_closed_loop


def _run(demand, start_lots, decide, life=5, lead=2, review=7):
    return simulate_closed_loop(sum(q for q, _ in start_lots), [], demand, decide, lambda day: (lead, 1.0), review_days=review, expected_lead=lead,
                                start_lots=start_lots, lot_life=lambda placed: life)


def test_starting_stock_expiry_is_attributed_to_the_start():
    tr = _run([0] * 10, [(30, 4)], lambda obs: 0)
    assert sum(tr.expired) == 30 and sum(tr.expired_start) == 30


def test_replenishment_expiry_is_attributed_to_orders():
    tr = _run([0] * 20, [(5, 100)], lambda obs: 20 if obs.day == 0 else 0, life=4, lead=2)       # arrives day 2, lives 4 days -> expires day 6
    assert sum(tr.expired) == 20 and sum(tr.expired_start) == 0 and tr.expired[5] == 20


def test_split_adds_up_and_inventory_is_conserved_on_random_cases():
    rnd = random.Random(7)
    for _ in range(200):
        n = rnd.randint(10, 60)
        demand = [rnd.choice([0, 0, 0, 1, 2, 9]) for _ in range(n)]
        lots = [(rnd.randint(1, 20), rnd.randint(1, 30)) for _ in range(rnd.randint(1, 3))]
        tr = _run(demand, lots, lambda obs: rnd.choice([0, 0, 5, 25]), life=rnd.randint(1, 15), lead=rnd.randint(1, 5))
        assert all(0 <= s <= e for s, e in zip(tr.expired_start, tr.expired, strict=True))
        start, received, sold, expired, ending = sum(q for q, _ in lots), sum(tr.received), sum(tr.sold), sum(tr.expired), tr.on_hand[-1]
        assert start + received == sold + expired + ending                     # nothing is created or lost
        assert sold + sum(tr.unmet) == sum(tr.demand)
