"""A typed question and the guided lookup about the same thing must not disagree: the same figure, or neither gives one."""
import pandas as pd
import pytest

from pharmacortex import assistant, direct, insights, intent
from pharmacortex.assistant_metrics import classify
from pharmacortex.claims import lots_short_of_stock
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate
from pharmacortex.tools import ToolBox


def _snapshots():
    ds = generate(seed=5, n_meds=6, days=300, slow_movers=2)
    day = pd.Timestamp("2025-01-01") + pd.Timedelta(days=250)
    snap = Snapshot(ds, day)
    demand = ds.demand[~((ds.demand.location_id == "LOC-A") & (ds.demand.med_id == "MED-002") & (ds.demand.date > day - pd.Timedelta(days=12)))]
    lots = ds.lots[~((ds.lots.location_id == "LOC-A") & (ds.lots.med_id == "MED-003"))]
    inv = ds.inventory[~((ds.inventory.location_id == "LOC-A") & (ds.inventory.med_id == "MED-004"))]
    gappy = Snapshot(type(ds)(**{**vars(ds), "demand": demand, "lots": lots, "inventory": inv}), day)
    return {"complete": snap, "gappy": gappy}


SNAPSHOTS = _snapshots()


def typed(snap, question, **kw):
    out = direct.answer(intent.parse(question), ToolBox(snap), question, **kw)
    return {(c["entity"]["med_id"], c["metric"]): c["value"] for c in out["claims"]}


def guided(snap, category, loc):
    result = insights.query(snap, category, location_id=loc)
    return result, {row["med_id"]: row for table in result["tables"] for row in table["rows"]}


def forecast_of(loc, med):
    return {"forecast": 4.25, "interval_80": [3.0, 6.0], "method": "served", "source_id": f"forecast:{loc}:{med}", "as_of": "2025-09-08", "computed": True}


@pytest.mark.parametrize("name", sorted(SNAPSHOTS))
def test_days_of_cover_and_stock_agree(name):
    snap = SNAPSHOTS[name]
    for loc in ("LOC-A", "LOC-C"):
        _, rows = guided(snap, "inventory", loc)
        for med in snap._catalog.index:
            question = f"How much {med} is on hand at {loc}?"
            stock = direct.answer(intent.parse(question), ToolBox(snap), question)
            assert (stock["status"] == "answered") == (med in rows), (name, loc, med)
            assert med not in rows or f": {rows[med]['on_hand']} units on hand" in stock["answer"], (name, loc, med)
            cover = typed(snap, f"days of cover for {med} at {loc}").get((med, "days_of_cover"))
            shown = rows.get(med, {}).get("days_of_cover")
            assert (cover is None) == (shown is None), (name, loc, med, cover, shown)
            assert cover is None or cover == pytest.approx(shown, abs=0.05), (name, loc, med)


@pytest.mark.parametrize("name", sorted(SNAPSHOTS))
def test_stockout_probability_and_expiry_agree(name):
    snap = SNAPSHOTS[name]
    for loc in ("LOC-A", "LOC-C"):
        _, chance = guided(snap, "stockout", loc)
        expiry = insights.query(snap, "expiry", location_id=loc)
        unknown = {u["id"] for u in expiry["completeness"]["unknown"]}
        units = {r["med_id"]: r["expiring_units"] for r in expiry["tables"][0]["rows"]}
        for med in snap._catalog.index:
            got = typed(snap, f"stockout probability for {med} at {loc}").get((med, "stockout_probability"))
            assert (got is None) == (med not in chance), (name, loc, med, got)
            expiring = typed(snap, f"expiry risk for {med} at {loc}").get((med, "expiring_units_30d"))
            assert (expiring is None) == (med in unknown), (name, loc, med, expiring)
            assert expiring is None or med not in units or expiring == units[med], (name, loc, med)


@pytest.mark.parametrize("name", sorted(SNAPSHOTS))
def test_a_typed_forecast_is_the_served_forecast_the_guided_lookup_shows(name):
    snap = SNAPSHOTS[name]
    shown = insights.query(snap, "forecast", location_id="LOC-A", forecast=forecast_of)
    unknown = {u["id"] for u in shown["completeness"]["unknown"]}
    for med in snap._catalog.index:
        question = f"demand forecast for {med} at LOC-A"
        out = direct.answer(intent.parse(question), ToolBox(snap), question, forecast=forecast_of)
        if med in unknown:
            assert out["status"] == "cannot_answer" and out["claims"] == [], (name, med)
        else:
            assert out["status"] == "answered" and "4.25 units per day" in out["answer"] and "3.0 to 6.0" in out["answer"], (name, med, out["answer"])
            assert out["sources"] == [f"forecast:LOC-A:{med}"]


def test_the_endpoint_gives_the_served_forecast(client, tokens):
    h = tokens["vera"]
    served = client.get("/forecast/LOC-A/MED-001", headers=h).json()
    out = client.post("/assistant/ask", json={"question": "demand forecast for MED-001 at LOC-A"}, headers=h).json()
    assert out["status"] == "answered" and f"forecast {served['forecast']} units per day" in out["answer"] and out["sources"] == [served["source_id"]]


def said(snap, question, **kw):
    return assistant.ask(question, snap, llm_enabled=False, structured=True, **kw)


@pytest.mark.parametrize("name", sorted(SNAPSHOTS))
def test_rankings_open_orders_and_current_readiness_are_the_guided_ones(name):
    snap = SNAPSHOTS[name]
    for loc in ("LOC-A", "LOC-C"):
        guide = insights.query(snap, "stockout", location_id=loc)
        out = said(snap, f"which medications are most likely to run out at {loc}")["answer"]
        first = [r["med_id"] for r in guide["tables"][0]["rows"][:5]]
        assert [line.split(":")[0] for line in out.splitlines()[1:1 + len(first)]] == first
        for unknown in guide["completeness"]["unknown"]:
            assert f"{unknown['id']}: {unknown['reason']}" in out, (name, loc, unknown)
        _, ready = guided(snap, "readiness", loc)
        orders = insights.query(snap, "purchase_orders", location_id=loc)["tables"][0]["rows"]
        for med in snap._catalog.index:
            assert f"current data is {ready[med]['state']}" in said(snap, f"data readiness for {med} at {loc}")["answer"], (name, loc, med)
            mine = [r for r in orders if r["med_id"] == med]
            text = said(snap, f"open orders for {med} at {loc}")["answer"]
            assert f"{len(mine)} purchase orders with no receipt recorded, {sum(r['qty'] for r in mine)} units" in text, (name, loc, med)


def test_an_expiry_figure_over_stock_with_missing_lot_records_always_says_so():
    base = SNAPSHOTS["complete"]
    lots = base.ds.lots.copy()
    lots["qty"] //= 2
    snap = Snapshot(type(base.ds)(**{**vars(base.ds), "lots": lots}), base.as_of)
    disclosed = 0
    for loc in ("LOC-A", "LOC-B", "LOC-C"):
        for med in snap._catalog.index:
            out = said(snap, f"expiry risk for {med} at {loc}")
            if out["status"] == "answered" and lots_short_of_stock(snap, loc, med):
                assert "has no lot record" in out["answer"], (loc, med, out["answer"])
                disclosed += 1
    assert disclosed, "the case under test did not occur"


@pytest.mark.parametrize("question", ["What is the recommended quantity of MED-001?", "What quantity is recommended for MED-001?", "advised quantity for MED-001",
                                      "What quantity is advised for MED-001 at LOC-A?"])
def test_a_quantity_question_that_could_be_about_dosing_is_not_read_as_an_order(question):
    assert intent.parse(question, "LOC-A") is None


def test_a_chosen_location_that_does_not_apply_is_said_not_dropped():
    out = said(SNAPSHOTS["complete"], "What is the lead time for SUP-2?", location="LOC-A")
    assert "a location chosen beside the question does not apply" in out["answer"]


def test_in_the_application_the_model_never_answers_what_a_guided_lookup_answers():
    def never(*a):
        raise AssertionError("the model must not be called")
    out = assistant.ask("demand forecast for MED-001 at LOC-A", SNAPSHOTS["complete"], runner=never, llm_enabled=True, structured=True, forecast=forecast_of)
    assert "forecast 4.25 units per day" in out["answer"] and out["fallback_reason"] == assistant.GUIDED_REASON


def test_a_question_too_long_to_read_whole_is_not_read_in_part():
    question = "How much MED-001 is on hand at LOC-A?" + " " * 480 + "and also should I double it for a child"
    out = said(SNAPSHOTS["complete"], question)
    assert out.get("status") != "answered" or out.get("guard") == "clinical"


def test_a_ranking_with_nothing_to_rank_still_says_what_to_check_first():
    base = SNAPSHOTS["complete"]
    demand = base.ds.demand[~((base.ds.demand.location_id == "LOC-A") & (base.ds.demand.date > base.as_of - pd.Timedelta(days=12)))]
    snap = Snapshot(type(base.ds)(**{**vars(base.ds), "demand": demand}), base.as_of)
    guide = insights.query(snap, "stockout", location_id="LOC-A")
    out = said(snap, "which medications are most likely to run out at LOC-A")
    assert out["status"] == "cannot_answer" and not guide["tables"][0]["rows"]
    for line in (s for s in guide["summary"] if s.startswith("Check first")):
        assert line in out["answer"]
    assert any(s.startswith("Check first") for s in guide["summary"])


def test_with_the_model_on_expiry_is_still_answered_by_the_application():
    def never(*a):
        raise AssertionError("the model must not be called")
    out = assistant.ask("expiry risk for MED-001 at LOC-A", SNAPSHOTS["complete"], runner=never, llm_enabled=True, structured=True, forecast=forecast_of)
    assert out["fallback_reason"] == assistant.GUIDED_REASON


def test_an_over_long_list_question_is_not_answered_from_its_first_part():
    out = said(SNAPSHOTS["complete"], "Which items are at risk of running out at LOC-A?" + " " * 480 + "excluding MED-005 and only for the next 2 days")
    assert out["status"] == "cannot_answer" and out["claims"] == [] and "MED-" not in out["answer"]


@pytest.mark.parametrize("reason, outcome", [(assistant.GUIDED_REASON, "answered_from_records"), (assistant.UNSUPPORTED_FORM_REASON, "unsupported_form"),
                                             ("the question does not say which item or location", "needs_clarification"), (assistant.LLM_DISABLED_REASON, "disabled")])
def test_the_applications_own_answers_are_not_counted_as_errors(reason, outcome):
    assert classify({"fallback_reason": reason}) == outcome
