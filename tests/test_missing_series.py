"""One medication without demand or inventory records must not break the lists, and must never read as "not at risk"."""
import pytest

from pharmacortex.api import services
from pharmacortex.assistant import deterministic_summary
from pharmacortex.claims import unknown_expiry, verify
from pharmacortex.risk import Snapshot
from pharmacortex.risk_prob import stockout_probability
from pharmacortex.synth import generate
from pharmacortex.tools import ToolBox, ToolError

DS = generate(seed=5, n_meds=3, days=200, slow_movers=0)
GONE = ("LOC-A", "MED-001")


def without(table: str) -> Snapshot:
    df = getattr(DS, table)
    return Snapshot(type(DS)(**{**vars(DS), table: df[~((df.location_id == GONE[0]) & (df.med_id == GONE[1]))]}), DS.inventory.date.max())


@pytest.fixture(params=["demand", "inventory"])
def table(request, monkeypatch):
    snap = without(request.param)

    class State:
        stockout_prob = staticmethod(lambda loc, med: stockout_probability(snap, loc, med))

    State.snap = snap
    monkeypatch.setattr(services, "STATE", State)
    return request.param


def test_the_lists_leave_the_series_out_and_say_so(table):
    snap = services.STATE.snap
    assert snap.missing(*GONE) == [table] and snap.missing("LOC-A", "MED-002") == []
    assert GONE not in {(r["location_id"], r["med_id"]) for r in services.stockout_risks(limit=200)}
    assert services.unavailable_series("LOC-A") == [{"location_id": "LOC-A", "med_id": "MED-001", "missing": [table]}]
    assert services.unavailable_series("LOC-B") == []
    services.expiry_risks()
    services.anomalies()


def test_the_tools_and_the_fallback_list_count_the_series_as_unknown(table):
    box = ToolBox(services.STATE.snap)
    ranked = box.call("rank_stockout_probability", {"location_id": "LOC-A", "top_n": 10})
    assert ranked["series_unavailable"] == 1 and ranked["series_ranked"] == 2
    assert box.call("get_location_risk_flags", {"location_id": "LOC-A"})["series_unavailable"] == 1
    with pytest.raises(ToolError, match=f"no {table} records"):
        box.call("get_stockout_probability", {"location_id": "LOC-A", "med_id": "MED-001"})
    for question in ("Show stockout risks at LOC-A", "Show expiry risk at LOC-A", "Any anomalies at LOC-A?"):
        answer = deterministic_summary(services.STATE.snap, question)["answer"]
        assert "MED-001:" not in answer
        if table == "demand" or "stockout" in question:
            assert "1 item(s) unknown" in answer, question


def test_complete_data_gains_no_new_tool_fields():
    box = ToolBox(Snapshot(DS, DS.inventory.date.max()))
    assert all("series_unavailable" not in box.call(name, {"location_id": "LOC-A"}) for name in ("rank_stockout_probability", "get_location_risk_flags"))


def test_neither_inventory_nor_lots_is_unknown_not_a_crash():
    """Found in review: with demand but no inventory and no lots, the expiry paths still raised IndexError."""
    keep = lambda df: df[~((df.location_id == GONE[0]) & (df.med_id == GONE[1]))]  # noqa: E731
    snap = Snapshot(type(DS)(**{**vars(DS), "inventory": keep(DS.inventory), "lots": keep(DS.lots)}), DS.inventory.date.max())
    assert "unknown" in unknown_expiry(snap, *GONE)
    assert "MED-001:" not in deterministic_summary(snap, "Show expiry risk at LOC-A")["answer"]
    box = ToolBox(snap)
    box.call("get_expiry_risk", {"location_id": "LOC-A", "med_id": "MED-001"})
    source = box.results[-1]["source_id"]
    verified = verify({"status": "answered", "claims": [{"type": "fact", "source_id": source, "metric": "expiring_units_30d", "value": 0, "unit": "units", "location_id": "LOC-A", "med_id": "MED-001"}]}, box)
    assert not verified["ok"]
