import pandas as pd
import pytest

from pharmacortex.risk import Snapshot
from pharmacortex.risk_prob import stockout_probability
from pharmacortex.synth import generate


@pytest.fixture(scope="module")
def ds():
    return generate(seed=5, n_meds=4, days=300, slow_movers=1)


def _snap(ds, day):
    return Snapshot(ds, pd.Timestamp("2025-01-01") + pd.Timedelta(days=day))


def test_probability_is_deterministic(ds):
    s = _snap(ds, 160)
    a = stockout_probability(s, "LOC-A", "MED-001"); b = stockout_probability(s, "LOC-A", "MED-001")
    assert a == b and 0.0 <= a["p_stockout"] <= 1.0


def test_plentiful_stock_is_safe_and_zero_stock_is_not(ds):
    s = _snap(ds, 160)
    s._inv = s._inv.assign(on_hand=10_000)
    assert stockout_probability(s, "LOC-A", "MED-001")["p_stockout"] < 0.01
    s2 = _snap(ds, 160)
    s2._inv = s2._inv.assign(on_hand=0); s2._po = s2._po.iloc[0:0]
    assert stockout_probability(s2, "LOC-A", "MED-001")["p_stockout"] > 0.95


def test_future_data_cannot_change_the_answer(ds):
    base = stockout_probability(_snap(ds, 160), "LOC-A", "MED-002")
    ds2 = generate(seed=5, n_meds=4, days=300, slow_movers=1)
    ds2.demand.loc[ds2.demand.date > pd.Timestamp("2025-01-01") + pd.Timedelta(days=160), "demanded"] = 9999
    ds2.purchase_orders.loc[ds2.purchase_orders.order_date > pd.Timestamp("2025-01-01") + pd.Timedelta(days=160), "qty_ordered"] = 1
    assert stockout_probability(_snap(ds2, 160), "LOC-A", "MED-002") == base


def test_zero_demand_item_has_zero_risk(ds):
    s = _snap(ds, 160)
    s._series[("LOC-A", "MED-001")] = s._series[("LOC-A", "MED-001")] * 0
    assert stockout_probability(s, "LOC-A", "MED-001")["p_stockout"] == 0.0


def test_reorder_policy_is_recovered_from_history_only(ds):
    from pharmacortex.risk_prob import infer_reorder_policy
    s = _snap(ds, 250)
    errs = []
    for (loc, med), (s_true, S_true) in list(ds.truth["policy"].items()):
        est = infer_reorder_policy(s, loc, med)
        if est is None:
            continue
        errs.append((abs(est[0] - s_true) / s_true, abs(est[1] - S_true) / S_true))
    assert len(errs) >= 10
    assert float(pd.Series([e[0] for e in errs]).median()) < 0.25
    assert float(pd.Series([e[1] for e in errs]).median()) < 0.25


def test_policy_needs_enough_orders(ds):
    from pharmacortex.risk_prob import infer_reorder_policy
    assert infer_reorder_policy(_snap(ds, 5), "LOC-A", "MED-001") is None


def test_reordering_lowers_risk_for_thin_stock(ds):
    from pharmacortex.risk_prob import stockout_probability as sp
    s = _snap(ds, 250)
    s._inv = s._inv.assign(on_hand=3)
    on = sp(s, "LOC-A", "MED-001", reorder=True)["p_stockout"]; off = sp(s, "LOC-A", "MED-001", reorder=False)["p_stockout"]
    assert on <= off


def test_a_medication_with_no_recent_demand_is_ranked_with_a_source_id(ds):
    from pharmacortex.tools import ToolBox
    demand = ds.demand.copy()
    demand.loc[demand.med_id == "MED-001", "demanded"] = 0
    snap = Snapshot(type(ds)(**{**vars(ds), "demand": demand}), demand.date.max())
    box = ToolBox(snap)
    assert box.call("get_stockout_probability", {"location_id": "LOC-A", "med_id": "MED-001"})["source_id"].startswith("riskprob:LOC-A:MED-001:")
    ranked = box.call("rank_stockout_probability", {"location_id": "LOC-A", "top_n": 10})["items"]
    assert any(r["med"] == "MED-001" and r["p_stockout"] == 0.0 for r in ranked)
