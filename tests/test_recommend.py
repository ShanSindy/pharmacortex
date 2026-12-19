import pandas as pd
import pytest

from pharmacortex.recommend import recommend
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate


@pytest.fixture(scope="module")
def snap():
    ds = generate(seed=5, n_meds=4, days=300, slow_movers=1)
    return Snapshot(ds, pd.Timestamp("2025-01-01") + pd.Timedelta(days=250))


def test_plenty_of_stock_means_no_order(snap):
    snap._inv = snap._inv.assign(on_hand=100_000)
    r = recommend(snap, "LOC-A", "MED-001")
    assert r["advised_qty"] == 0 and r["advisory_only"] and r["requires_human_review"]


def test_empty_shelf_triggers_order_and_cap_by_shelf_life(snap):
    snap._inv = snap._inv.assign(on_hand=0)
    r = recommend(snap, "LOC-A", "MED-001")
    cap = r["inputs"]["forecast_daily"] * r["inputs"]["shelf_life_days"] * 0.5
    assert 0 < r["advised_qty"] <= cap + 1
    assert r["assumptions"] and r["source_id"].startswith("reco:LOC-A:MED-001:")


def test_deterministic(snap):
    assert recommend(snap, "LOC-B", "MED-002") == recommend(snap, "LOC-B", "MED-002")


# ---- opt-in review-aware reorder trigger ------------------------------------------------------------------------------------------------

def _advice_by_stock(snap, trigger, stocks):
    out = []
    for oh in stocks:
        snap._inv = snap._inv.assign(on_hand=oh)
        out.append(recommend(snap, "LOC-A", "MED-001", trigger=trigger))
    return out


def test_the_default_trigger_and_its_output_are_unchanged(snap):
    snap._inv = snap._inv.assign(on_hand=0)
    default, explicit = recommend(snap, "LOC-A", "MED-001"), recommend(snap, "LOC-A", "MED-001", trigger="lead_only")
    assert default == explicit and "trigger" not in default["inputs"] and "reorder_point" not in default["inputs"]   # frozen hold-outs hold quantities computed with this output


def test_review_aware_orders_inside_the_band_between_lead_time_cover_and_lead_plus_review_cover(snap):
    stocks = range(0, 400, 5)
    old, new = _advice_by_stock(snap, "lead_only", stocks), _advice_by_stock(snap, "review_aware", stocks)
    band = [(o, n) for o, n in zip(old, new, strict=True) if o["advised_qty"] == 0 and n["advised_qty"] > 0]
    assert band, "there is a stock range the default does not order in but the review-aware trigger does"
    o, n = band[0]
    i = n["inputs"]
    assert i["position"] < i["reorder_point"] and i["position"] >= i["forecast_daily"] * i["supplier_lead_p90_days"]
    assert any("reorder point" in r for r in n["reasons"]) and i["trigger"] == "review_aware"
    # it never orders where the default orders none AND stock is above the lead-plus-review cover; anywhere the default orders, so does it
    for o2, n2 in zip(old, new, strict=True):
        assert (o2["advised_qty"] > 0) <= (n2["advised_qty"] > 0)


def test_review_aware_keeps_every_safety_property(snap):
    for r in _advice_by_stock(snap, "review_aware", [0, 20, 60, 400, 100_000]):
        cap = r["inputs"]["forecast_daily"] * r["inputs"]["shelf_life_days"] * 0.5
        assert r["advisory_only"] and r["requires_human_review"] and r["assumptions"] and 0 <= r["advised_qty"] <= cap + 1
    assert _advice_by_stock(snap, "review_aware", [100_000])[0]["advised_qty"] == 0


def test_an_unknown_trigger_is_rejected(snap):
    with pytest.raises(ValueError):
        recommend(snap, "LOC-A", "MED-001", trigger="always")
