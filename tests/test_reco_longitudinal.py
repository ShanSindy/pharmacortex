"""Pure-engine tests for the closed-loop replay (no database, no pandas). The engine is the evidence behind
docs/recommendation-evaluation.md, so its bookkeeping is pinned with small hand-checkable cases."""
import pytest

from pharmacortex.reco_longitudinal import Observation, OpenOrder, simulate_closed_loop, summarize

NEVER = lambda obs: 0          # noqa: E731
LEAD = lambda lead, fill=1.0: (lambda day: (lead, fill))   # noqa: E731


DEFAULT_REALIZE = LEAD(2)


def run(on_hand, demand, decide=NEVER, realize=DEFAULT_REALIZE, open_orders=(), review=7):
    return simulate_closed_loop(on_hand, open_orders, demand, decide, realize, review_days=review)


def test_stock_is_served_in_order_and_shortfall_is_lost_sales():
    tr = run(5, [2, 2, 2, 2])
    assert tr.sold == [2, 2, 1, 0] and tr.unmet == [0, 0, 1, 2] and tr.on_hand == [3, 1, 0, 0]


def test_arrival_before_demand_serves_that_days_demand():
    tr = run(0, [4, 4], open_orders=[OpenOrder(-3, 10, 1, arrive_day=1, qty_received=10)])
    assert tr.received == [10, 0] and tr.sold == [4, 4] and tr.unmet == [0, 0] and tr.on_hand == [6, 2]


def test_arrival_after_demand_leaves_earlier_days_unmet():
    tr = run(0, [4, 4, 4], open_orders=[OpenOrder(-3, 10, 2, arrive_day=3, qty_received=10)])
    assert tr.unmet == [4, 4, 0] and tr.sold == [0, 0, 4] and tr.on_hand == [0, 0, 6]


def test_outstanding_order_is_visible_to_the_policy_but_not_its_realized_arrival():
    seen = []
    run(1, [1] * 8, decide=lambda o: seen.append(o) or 0, open_orders=[OpenOrder(-2, 6, 3, arrive_day=5, qty_received=4)])
    assert [o.day for o in seen] == [0, 7]
    first, later = seen[0].orders[0], seen[1].orders[0]
    assert (first.qty_ordered, first.expected_day, first.received_day, first.qty_received) == (6, 3, None, None)   # in transit: arrival hidden
    assert (later.received_day, later.qty_received) == (5, 4)                                                    # now it has happened


def test_partial_fulfillment_receives_only_the_filled_quantity():
    tr = run(0, [0] * 5, decide=lambda o: 10 if o.day == 0 else 0, realize=LEAD(2, 0.6))
    assert tr.received == [0, 6, 0, 0, 0] and tr.on_hand == [0, 6, 6, 6, 6]
    assert summarize(tr)["units_ordered"] == 10 and summarize(tr)["units_received"] == 6


def test_zero_demand_never_stocks_out_and_fill_rate_is_one():
    tr = run(3, [0] * 5)
    s = summarize(tr)
    assert s["demand"] == 0 and s["fill_rate"] == 1.0 and s["stockout_days"] == 0 and s["mean_on_hand"] == 3


def test_stockout_days_and_longest_run():
    s = summarize(run(1, [1, 1, 1, 0, 1, 1]))      # served, then unmet on days 2,3, no demand on day 4, unmet on days 5,6
    assert s["stockout_days"] == 4 and s["longest_stockout_days"] == 2 and s["unmet"] == 4 and s["fill_rate"] == pytest.approx(0.2)


def test_repeated_decisions_happen_every_review_period_and_see_updated_stock():
    seen = []
    run(10, [1] * 15, decide=lambda o: seen.append((o.day, o.on_hand, len(o.on_hand_history))) or 0, review=5)
    assert seen == [(0, 10, 0), (5, 5, 5), (10, 0, 10)]


def test_orders_are_placed_at_the_end_of_the_decision_day_and_variable_lead_times_apply():
    leads = {0: 2, 3: 4}
    tr = run(0, [0] * 9, decide=lambda o: 5 if o.day in (0, 3) else 0, realize=lambda d: (leads[d], 1.0), review=3)
    assert tr.ordered[:4] == [5, 0, 0, 5] and tr.received == [0, 5, 0, 0, 0, 0, 5, 0, 0]   # day-0 order lands on day 2, the day-3 order (lead 4) on day 7


def _policy_that_orders_when_low(log):
    def decide(o: Observation) -> int:
        log.append(o)
        return 8 if o.on_hand < 4 else 0
    return decide


def test_stock_is_conserved_when_there_is_no_expiry():
    tr = run(7, [3, 0, 5, 2, 6, 1, 4, 4, 0, 3, 5, 2, 2, 2, 6], decide=_policy_that_orders_when_low([]), realize=LEAD(3, 0.75), review=2)
    assert 7 + sum(tr.received) == sum(tr.sold) + tr.on_hand[-1]
    assert all(s + u == d for s, u, d in zip(tr.sold, tr.unmet, tr.demand, strict=True)) and min(tr.on_hand) >= 0


def test_the_run_is_reproducible():
    args = dict(demand=[3, 0, 5, 2, 6, 1, 4, 4, 0, 3], realize=lambda d: (1 + d % 3, 0.8), review=2)
    a, b = run(6, decide=_policy_that_orders_when_low([]), **args), run(6, decide=_policy_that_orders_when_low([]), **args)
    assert a == b


def test_observations_do_not_depend_on_future_demand_or_in_transit_realizations():
    """Two worlds share days 1..6 and differ afterwards (demand, and the lead/fill of the day-6 order). Everything the policy was shown up to
    and including the day-6 decision must be identical; a policy that peeked at the future would see a difference."""
    past, future_a, future_b = [2, 4, 1, 3, 0, 5], [9, 9, 9, 9, 9, 9], [0, 0, 1, 0, 0, 0]
    open_orders = [OpenOrder(-1, 10, 2, arrive_day=4, qty_received=10)]
    log_a, log_b = [], []
    # realize() is only consulted for orders already placed: day 0 (shared) and day 6 (differs, but only the *arrival* differs)
    run(3, past + future_a, decide=_policy_that_orders_when_low(log_a), realize=lambda d: (2, 1.0) if d == 0 else (1, 1.0), open_orders=open_orders, review=3)
    run(3, past + future_b, decide=_policy_that_orders_when_low(log_b), realize=lambda d: (2, 1.0) if d == 0 else (5, 0.5), open_orders=open_orders, review=3)
    upto = [o for o in log_a if o.day <= 6]
    assert [o.day for o in upto] == [0, 3, 6] and upto == [o for o in log_b if o.day <= 6]
    # the day-9 observation does differ (the worlds diverged), so the check above is not vacuous
    assert [o for o in log_a if o.day == 9] != [o for o in log_b if o.day == 9]


def test_a_policy_cannot_reach_the_world_through_the_observation():
    fields = set(Observation.__dataclass_fields__)
    assert fields == {"day", "on_hand", "on_hand_history", "orders"}
    from pharmacortex.reco_longitudinal import OrderView
    assert set(OrderView.__dataclass_fields__) == {"placed_day", "qty_ordered", "expected_day", "received_day", "qty_received"}   # no arrival field for open orders


def test_non_positive_decisions_place_no_order_and_bad_realizations_are_rejected():
    tr = run(5, [1] * 4, decide=lambda o: -3)
    assert tr.ordered == [0, 0, 0, 0, 0]
    with pytest.raises(ValueError):
        run(0, [1], decide=lambda o: 1, realize=lambda d: (0, 1.0))
    with pytest.raises(ValueError):
        run(0, [1], decide=lambda o: 1, realize=lambda d: (2, 1.5))
    with pytest.raises(ValueError):
        run(0, [1], review=0)


# ---- expiry and waste (lots, first-expiring-first-out) --------------------------------------------------------------------------------

def run_lots(lots, demand, decide=NEVER, realize=DEFAULT_REALIZE, life=None, open_orders=(), review=7):
    return simulate_closed_loop(sum(q for q, _ in lots), open_orders, demand, decide, realize, review_days=review, start_lots=lots, lot_life=life)


def test_a_lot_that_expires_before_the_demand_is_written_off_and_the_demand_goes_unmet():
    tr = run_lots([(5, 2)], [0, 3, 3])            # expires on day 2: written off at the start of day 2, before that day's demand
    assert tr.expired == [0, 5, 0] and tr.sold == [0, 0, 0] and tr.unmet == [0, 3, 3]


def test_demand_served_before_expiry_is_not_wasted():
    tr = run_lots([(5, 3)], [4, 0, 0])
    assert tr.sold == [4, 0, 0] and tr.expired == [0, 0, 1] and tr.on_hand == [1, 1, 0]


def test_first_expiring_lot_is_used_first_across_multiple_lots():
    tr = run_lots([(4, 10), (3, 2)], [3, 2, 0])   # the 3 units expiring on day 2 are sold first; the later lot serves day 2
    assert tr.sold == [3, 2, 0] and tr.expired == [0, 0, 0] and tr.on_hand == [4, 2, 2]


def test_stock_is_conserved_with_expiry_partial_fills_and_replenishment():
    lots, demand = [(6, 3), (4, 9)], [2, 3, 1, 4, 0, 2, 5, 3, 1, 2, 4, 0]
    tr = run_lots(lots, demand, decide=lambda o: 7 if o.day in (0, 6) else 0, realize=LEAD(2, 0.7), life=lambda d: 4, review=3)
    assert 10 + sum(tr.received) == sum(tr.sold) + sum(tr.expired) + tr.on_hand[-1]
    assert sum(tr.expired) > 0 and all(s + u == d for s, u, d in zip(tr.sold, tr.unmet, tr.demand, strict=True))


def test_received_lots_expire_after_their_realized_shelf_life():
    tr = run_lots([(1, 50)], [0] * 8, decide=lambda o: 6 if o.day == 0 else 0, realize=LEAD(2), life=lambda placed: 3)    # arrives day 2, expires day 5
    assert tr.received[1] == 6 and tr.expired[4] == 6 and sum(tr.expired) == 6 and tr.on_hand[-1] == 1


def test_zero_demand_lets_everything_expire_and_waste_is_reported():
    tr = run_lots([(4, 2), (3, 4)], [0] * 5)
    s = summarize(tr)
    assert tr.expired == [0, 4, 0, 3, 0] and s["expired_units"] == 7 and s["ending_on_hand"] == 0 and s["fill_rate"] == 1.0


def test_expiry_runs_are_reproducible_and_validate_their_input():
    args = dict(lots=[(5, 4), (5, 9)], demand=[1, 2, 0, 3, 1, 0, 2, 1], decide=_policy_that_orders_when_low([]), realize=lambda d: (1 + d % 2, 0.9), life=lambda d: 3 + d % 2)
    assert run_lots(**args) == run_lots(**args)
    with pytest.raises(ValueError):
        simulate_closed_loop(5, (), [1], NEVER, DEFAULT_REALIZE, start_lots=[(3, 4)])                     # lots do not sum to on_hand0
    with pytest.raises(ValueError):
        simulate_closed_loop(3, (), [1], NEVER, DEFAULT_REALIZE, start_lots=[(3, 0)])                     # already expired at day 0


def test_without_lot_settings_nothing_expires():
    tr = run(5, [0] * 40)
    assert sum(tr.expired) == 0 and tr.on_hand[-1] == 5
