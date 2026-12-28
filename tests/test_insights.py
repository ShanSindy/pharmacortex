"""Guided queries: counts carry denominators, unknown is never zero, partial is never total, and nothing is narrowed or widened silently."""
import pandas as pd
import pytest

from pharmacortex import claims, insights
from pharmacortex.risk import Snapshot
from pharmacortex.synth import generate

DS = generate(seed=5, n_meds=4, days=200, slow_movers=0)
LAST = DS.inventory.date.max()
LOC, GONE = "LOC-A", "MED-001"


def dataset(**tables):
    return type(DS)(**{**vars(DS), **tables})


def without(*names: str) -> Snapshot:
    keep = lambda df: df[~((df.location_id == LOC) & (df.med_id == GONE))]  # noqa: E731
    return Snapshot(dataset(**{n: keep(getattr(DS, n)) for n in names}), LAST)


def ask(snap: Snapshot, category: str, **kw):
    if "location_id" in insights.CATEGORIES[category]["filters"]:
        kw.setdefault("location_id", LOC)
    kw.setdefault("forecast", lambda loc, med: {"forecast": 1.0, "interval_80": [0.0, 2.0], "method": "m", "as_of": str(snap.as_of.date()), "source_id": f"forecast:{loc}:{med}"})
    if category == "tasks":
        kw.setdefault("tasks", [])                      # read and empty; a query whose tasks were not read is refused
    return insights.query(snap, category, **kw)


@pytest.mark.parametrize("category", list(insights.CATEGORIES))
def test_every_category_answers_on_complete_data(category):
    out = ask(Snapshot(DS, LAST), category)
    assert out["summary"] and out["as_of"] == str(LAST.date())
    assert all(set(r) == {c["key"] for c in t["columns"]} for t in out["tables"] for r in t["rows"])


@pytest.mark.parametrize("category", ["inventory", "stockout", "expiry", "forecast"])
@pytest.mark.parametrize("tables", [("demand",), ("inventory",), ("demand", "inventory", "lots")])
def test_missing_records_are_named_not_dropped(category, tables):
    if category == "forecast" and tables == ("inventory",):
        pytest.skip("a forecast needs demand only")
    out = ask(without(*tables), category)
    c = out["completeness"]
    if category == "inventory" and tables == ("demand",):          # stock is known; only the cover is withheld
        assert c["complete"] and next(r for r in out["tables"][0]["rows"] if r["med_id"] == GONE)["days_of_cover"] is None
        return
    assert not c["complete"] and c["assessed"] == c["total"] - c["unassessed"] and GONE in {u["id"] for u in c["unknown"]}


def test_a_partial_count_is_never_worded_as_the_total():
    text = ask(without("demand"), "expiry")["summary"][0]
    assert "of the 3 medications that could be assessed" in text and "not the total" in text and "not nil" in text


def test_nothing_assessable_is_unknown_not_zero():
    snap = Snapshot(dataset(lots=DS.lots.iloc[0:0]), LAST)
    out = ask(snap, "expiry")
    assert out["completeness"]["assessed"] == 0 and "is unknown" in out["summary"][0] and not out["tables"][0]["rows"]


def test_an_old_lot_snapshot_leaves_expired_lots_unknown_but_still_listed():
    lots = DS.lots[DS.lots.date == DS.lots.date.max()].copy()
    lots["date"] = LAST - pd.Timedelta(days=3)
    mine = (lots.location_id == LOC) & (lots.med_id == GONE)
    lots.loc[mine, "expiry"] = LAST - pd.Timedelta(days=1)
    out = ask(Snapshot(dataset(lots=lots), LAST), "expiry")
    assert GONE in {u["id"] for u in out["completeness"]["unknown"]}
    assert GONE not in {r["med_id"] for r in out["tables"][0]["rows"]}
    assert any(r["med_id"] == GONE and r["state"] == "date has passed" for r in out["tables"][1]["rows"])
    assert "3 days before the data date" in out["limitations"][0]


def test_zero_demand_gives_no_probability_or_cover():
    demand = DS.demand.copy()
    demand.loc[(demand.location_id == LOC) & (demand.med_id == GONE), ["demanded", "dispensed"]] = 0
    snap = Snapshot(dataset(demand=demand), LAST)
    assert GONE in {u["id"] for u in ask(snap, "stockout")["completeness"]["unknown"]}
    assert next(r for r in ask(snap, "inventory")["tables"][0]["rows"] if r["med_id"] == GONE)["days_of_cover"] is None


def test_supplier_counts_add_up_and_small_samples_give_no_percentiles():
    out = ask(Snapshot(DS, LAST), "supplier", days=180)
    fulfil, leads = out["tables"]
    assert all(r["due"] == r["on_time"] + r["late"] + r["not_received"] for r in fulfil["rows"])
    few = ask(Snapshot(dataset(purchase_orders=DS.purchase_orders.head(2)), LAST), "supplier", days=180)["tables"][1]["rows"]
    assert all(r["median"] is None and r["longest"] is None for r in few)


def test_waste_without_records_is_not_stated_as_none_wasted():
    out = ask(Snapshot(dataset(waste=DS.waste.iloc[0:0]), LAST), "waste")
    assert "not proof" in out["summary"][0]


def test_a_window_longer_than_the_records_says_so():
    short = generate(seed=5, n_meds=2, days=120, slow_movers=0)
    out = insights.query(Snapshot(short, short.inventory.date.max()), "waste", location_id=LOC, days=180)
    assert any("later than the start" in x for x in out["limitations"])


def test_recommendations_are_filtered_by_location_status_and_window():
    day = str(LAST.date())
    base = {"location_id": LOC, "med_id": GONE, "advised_qty": 5, "as_of": day, "readiness": "ready"}
    rows = [{**base, "id": 1, "status": "pending"}, {**base, "id": 2, "status": "accepted"}, {**base, "id": 3, "status": "rejected", "as_of": "2000-01-01"},
            {**base, "id": 4, "status": "pending", "location_id": "LOC-B"}]
    snap = Snapshot(DS, LAST)
    assert [r["id"] for r in ask(snap, "recommendations", recommendations=rows)["tables"][0]["rows"]] == [1]
    assert [r["id"] for r in ask(snap, "review_history", recommendations=rows)["tables"][0]["rows"]] == [2]


@pytest.mark.parametrize("category, kw, message", [
    ("nope", {}, "unknown category"), ("inventory", {"location_id": None}, "choose a location"), ("inventory", {"location_id": "LOC-Z"}, "unknown location"),
    ("inventory", {"location_id": LOC, "med_id": "MED-999"}, "unknown medication"), ("supplier", {"supplier_id": "SUP-99"}, "unknown supplier"),
    ("supplier", {"med_id": GONE}, "does not apply"), ("inventory", {"location_id": LOC, "supplier_id": "SUP-1"}, "does not apply")])
def test_bad_or_inapplicable_filters_are_refused(category, kw, message):
    with pytest.raises(insights.QueryError, match=message):
        insights.query(Snapshot(DS, LAST), category, **kw)


@pytest.mark.parametrize("tables", [("demand",), ("inventory",)])
def test_readiness_calls_missing_records_not_ready_not_unknown(tables):
    out = ask(without(*tables), "readiness")
    assert out["completeness"]["complete"]
    assert next(r for r in out["tables"][0]["rows"] if r["med_id"] == GONE)["state"] == "not ready"


@pytest.mark.parametrize("forecast, reason", [({"computed": False}, "could not produce"), ({"as_of": "2000-01-01"}, "different date")])
def test_a_forecast_that_was_not_computed_or_rests_on_other_dates_is_unknown(forecast, reason):
    snap = Snapshot(DS, LAST)
    base = {"forecast": 0.0, "interval_80": [0.0, 1.0], "method": "m", "as_of": str(LAST.date()), "source_id": "s"}
    out = ask(snap, "forecast", forecast=lambda loc, med: {**base, **forecast})
    assert out["completeness"]["assessed"] == 0 and not out["tables"][0]["rows"] and reason in out["completeness"]["unknown"][0]["reason"]


def test_a_guided_forecast_gives_the_same_reason_as_the_forecast_page():
    f = {"computed": False, "reason": "only 5 days of demand records", "forecast": None, "interval_80": None, "method": "m", "as_of": str(LAST.date()), "source_id": "s"}
    out = ask(Snapshot(DS, LAST), "forecast", forecast=lambda loc, med: f)
    assert out["completeness"]["unknown"][0]["reason"] == "only 5 days of demand records"


def test_an_old_lot_snapshot_supports_no_expiry_count():
    lots = DS.lots[DS.lots.date == DS.lots.date.max()].assign(date=LAST - pd.Timedelta(days=60), expiry=LAST + pd.Timedelta(days=300))
    out = ask(Snapshot(dataset(lots=lots), LAST), "expiry")
    assert out["completeness"]["assessed"] == 0 and "is unknown" in out["summary"][0]


def test_lots_that_do_not_cover_the_stock_are_unknown():
    lots = DS.lots[DS.lots.date == DS.lots.date.max()].assign(qty=1)
    snap = Snapshot(dataset(lots=lots), LAST)
    assert any("lot record" in u["reason"] for u in ask(snap, "expiry")["completeness"]["unknown"])
    assert not ask(snap, "completeness")["completeness"]["complete"]


@pytest.mark.parametrize("category, kw", [("waste", {"med_id": GONE}), ("purchase_orders", {"med_id": GONE}), ("expiry", {"med_id": GONE}), ("supplier", {"supplier_id": "SUP-1"})])
def test_a_narrowed_answer_names_what_it_was_narrowed_to(category, kw):
    assert all(s.startswith(f"{next(iter(kw.values()))} only: ") for s in ask(Snapshot(DS, LAST), category, **kw)["summary"])


# ---- over the API ------------------------------------------------------------------------------------------------------------------------------------
def test_the_api_needs_a_signed_in_user(client):
    assert client.get("/assistant/query", params={"category": "inventory", "location_id": "LOC-A"}).status_code == 401
    assert client.get("/assistant/categories").status_code == 401


def test_every_category_answers_over_the_api_and_bad_requests_are_422(client, tokens):
    listed = client.get("/assistant/categories", headers=tokens["vera"]).json()["items"]
    assert [c["category"] for c in listed] == list(insights.CATEGORIES)
    for c in listed:
        params = {"category": c["category"], **({"location_id": "LOC-A"} if "location_id" in c["filters"] else {})}
        r = client.get("/assistant/query", headers=tokens["vera"], params=params)
        if c["category"] == "tasks":                    # membership of the location's task team is required (test_task_lookup.py)
            assert r.status_code == 403, r.text
            continue
        assert r.status_code == 200, (c["category"], r.text)
        assert r.json()["summary"]
    assert client.get("/assistant/query", headers=tokens["vera"], params={"category": "inventory"}).status_code == 422
    assert client.get("/assistant/query", headers=tokens["vera"], params={"category": "waste", "location_id": "LOC-A", "days": 9999}).status_code == 422
    for bad in ({"location_id": "x"}, {"location_id": "LOC-A", "med_id": "MED-1"}):
        assert client.get("/assistant/query", headers=tokens["vera"], params={"category": "recommendations", **bad}).status_code == 422


def stocked(units: int) -> Snapshot:
    inv = DS.inventory.assign(on_hand=DS.inventory.on_hand.where(~((DS.inventory.location_id == LOC) & (DS.inventory.med_id == GONE)), units))
    return Snapshot(dataset(inventory=inv), LAST)


@pytest.mark.parametrize("units, listed, not_listed", [(0, "Low", "More than"), (100_000, "More than", "Low")])
def test_low_and_high_cover_are_listed(units, listed, not_listed):
    tables = ask(stocked(units), "cover", med_id=GONE)["tables"]
    rows = lambda start: [r["med_id"] for t in tables if t["title"].startswith(start) for r in t["rows"]]  # noqa: E731
    assert rows(listed) == [GONE] and rows(not_listed) == []


def test_the_cover_threshold_is_chosen_by_the_caller_and_named():
    days = next(r for r in ask(Snapshot(DS, LAST), "inventory")["tables"][0]["rows"] if r["med_id"] == GONE)["days_of_cover"]
    listed = lambda n: [t for t in ask(stocked(100_000), "cover", med_id=GONE, cover_days=n)["tables"] if t["title"] == f"More than {n} days of cover (threshold you chose)"][0]["rows"]  # noqa: E731
    assert days is not None and listed(14) and listed(60)[0]["expiry"]
    out = ask(Snapshot(DS, LAST), "cover", cover_days=365)
    assert out["cover_days"] == 365 and "excess" not in " ".join(out["summary"]).lower() and not [t for t in out["tables"] if t["title"].startswith("More than")][0]["rows"]
    with pytest.raises(insights.QueryError, match="does not apply"):
        ask(Snapshot(DS, LAST), "inventory", cover_days=30)


def test_an_item_below_the_lead_time_still_counts_above_a_lower_threshold():
    daily = Snapshot(DS, LAST).forecast_daily(LOC, GONE)
    tables = ask(stocked(int(daily * 2) + 1), "cover", med_id=GONE, cover_days=1)["tables"]
    rows = lambda start: [r["med_id"] for t in tables if t["title"].startswith(start) for r in t["rows"]]  # noqa: E731
    assert rows("Low") == [GONE] and rows("More than") == [GONE]


def test_cover_that_cannot_be_judged_is_not_counted_as_fine():
    out = ask(without("demand"), "cover")
    assert GONE in {u["id"] for u in out["completeness"]["unknown"]} and all("not the total" in s for s in out["summary"])


def test_waste_periods_are_whole_and_add_up_to_the_window():
    out = ask(Snapshot(DS, LAST), "waste", days=90)
    periods = out["tables"][1]["rows"]
    assert len(periods) == 3 and sum(p["units"] for p in periods) == sum(r["units"] for r in out["tables"][0]["rows"])
    assert all((pd.Timestamp(p["to"]) - pd.Timestamp(p["from"])).days == 29 for p in periods)


def test_periods_before_the_records_begin_are_not_shown_as_zero():
    assert len(ask(Snapshot(DS, LAST), "waste", days=365)["tables"][1]["rows"]) == len(DS.demand.date.unique()) // 30


# ---- found in independent review ----------------------------------------------------------------------------------------------------------------------
def demand_without(last_days_missing: int = 0, zero_days: int = 0) -> pd.DataFrame:
    d = DS.demand
    ago = (LAST - d.date).dt.days
    mine = (d.location_id == LOC) & (d.med_id == GONE)
    d = d.assign(demanded=d.demanded.where(~(mine & (ago < zero_days)), 0))
    return d[~(mine & (ago < last_days_missing))]


def test_unused_stock_is_not_reported_as_having_no_excess():
    inv = DS.inventory.assign(on_hand=DS.inventory.on_hand.where(~((DS.inventory.location_id == LOC) & (DS.inventory.med_id == GONE)), 5000))
    out = ask(Snapshot(dataset(demand=demand_without(zero_days=28), inventory=inv), LAST), "cover", med_id=GONE)
    assert not out["completeness"]["complete"] and all("All 1 could be assessed" not in s for s in out["summary"])


def test_recorded_zero_stock_is_shown_even_when_demand_is_patchy():
    inv = DS.inventory.assign(on_hand=DS.inventory.on_hand.where(~((DS.inventory.location_id == LOC) & (DS.inventory.med_id == GONE)), 0))
    snap = Snapshot(dataset(demand=demand_without(last_days_missing=6), inventory=inv), LAST)
    cover = ask(snap, "cover")
    assert [r["med_id"] for t in cover["tables"] if t["title"].startswith("No stock") for r in t["rows"]] == [GONE]
    assert any(s.startswith("Check first") and GONE in s for s in ask(snap, "stockout")["summary"])


def test_an_expiry_risk_without_a_figure_is_named_to_check_first():
    lots = DS.lots[DS.lots.date == DS.lots.date.max()]
    soon = lots[(lots.location_id == LOC) & (lots.med_id == GONE)].head(1).assign(qty=5000, expiry=LAST + pd.Timedelta(days=2))
    lots = pd.concat([lots[~((lots.location_id == LOC) & (lots.med_id == GONE))], soon])
    out = ask(Snapshot(dataset(demand=demand_without(last_days_missing=6), lots=lots), LAST), "expiry")
    assert any(s.startswith("Check first") and GONE in s for s in out["summary"])


def test_scope_and_warnings_are_said_in_the_summary():
    snap = Snapshot(DS, LAST)
    assert "all locations" in ask(snap, "supplier")["summary"][0]
    stale = Snapshot(dataset(demand=demand_without(last_days_missing=10)), LAST)
    assert any("with warnings" in s for s in ask(stale, "readiness", med_id=GONE)["summary"])


def at(snap_date, **tables) -> Snapshot:
    return Snapshot(dataset(**tables), snap_date)


@pytest.mark.parametrize("back", [0, 1, 2, 4, 6])
def test_completeness_never_calls_an_item_gap_free_that_another_answer_refuses(back):
    lots = DS.lots[DS.lots.date == DS.lots.date.max()]
    lots = lots.assign(date=LAST - pd.Timedelta(days=back))
    lots.loc[(lots.location_id == LOC) & (lots.med_id == GONE), "expiry"] = LAST - pd.Timedelta(days=1)
    snap = at(LAST, lots=lots)
    rows = ask(snap, "completeness")["tables"][0]["rows"]
    for med in snap._catalog.index:
        refused = claims.unknown_expiry(snap, LOC, med)
        assert not refused or next(r for r in rows if r["med_id"] == med)["gaps"] != "none found", (med, refused)


def test_expiry_counts_the_same_items_as_the_risk_list():
    lots = DS.lots[DS.lots.date == DS.lots.date.max()].copy()
    lots.loc[(lots.location_id == LOC) & (lots.med_id == GONE), "expiry"] = LAST + pd.Timedelta(days=2)
    inventory = DS.inventory.copy()
    mine = (inventory.location_id == LOC) & (inventory.med_id == GONE) & (inventory.date == LAST)
    inventory.loc[mine, "on_hand"] += 5000
    lots.loc[(lots.location_id == LOC) & (lots.med_id == GONE), "qty"] = 2000
    snap = at(LAST, lots=lots, inventory=inventory)
    assert claims.expiry_gap(snap, LOC, GONE) is None and snap.expiry_risk(LOC, GONE)["at_risk"]
    out = ask(snap, "expiry", med_id=GONE)
    assert out["completeness"]["assessed"] == 1 and "no lot record" in out["tables"][0]["rows"][0]["flag"]


def test_a_forecast_refusal_gives_the_gate_s_reason_on_stale_data():
    snap = at(LAST, demand=demand_without(last_days_missing=9))
    out = ask(snap, "forecast", med_id=GONE)
    assert out["completeness"]["unknown"][0]["reason"] == claims.demand_gap(snap, LOC, GONE)[1]


def test_a_forecast_one_day_behind_the_inventory_is_still_shown():
    day = str((LAST - pd.Timedelta(days=1)).date())
    f = lambda loc, med: {"forecast": 1.0, "interval_80": [0.0, 2.0], "method": "m", "as_of": day, "source_id": "s"}  # noqa: E731
    assert ask(Snapshot(DS, LAST), "forecast", forecast=f)["completeness"]["complete"]


def test_a_forecast_dated_after_the_inventory_data_is_not_shown():
    f = lambda loc, med: {"forecast": 1.0, "interval_80": [0.0, 2.0], "method": "m", "as_of": str((LAST + pd.Timedelta(days=30)).date()), "source_id": "s"}  # noqa: E731
    assert ask(Snapshot(DS, LAST), "forecast", forecast=f)["completeness"]["assessed"] == 0


def test_low_cover_that_cannot_be_judged_is_named_to_check_first():
    inventory = DS.inventory.copy()
    inventory.loc[(inventory.location_id == LOC) & (inventory.med_id == GONE) & (inventory.date == LAST), "on_hand"] = 1
    snap = at(LAST, inventory=inventory, demand=demand_without(last_days_missing=9))
    out = ask(snap, "cover")
    assert any("Check first" in line and GONE in line for line in out["summary"])
