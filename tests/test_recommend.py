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
