"""Guided, read-only operational queries: the caller picks a category and filters, the application picks the records and writes the answer. No free text is
interpreted and no language model is involved.

Every result says how many medications it covers and names those it does not, with the reason. A count over assessed medications is never presented as the
count for the location, and a figure that cannot be supported is absent, not zero. The evidence gates are the ones verified assistant claims use (`claims.py`).
Report only: nothing here changes a recommendation, a forecast, a threshold or any stored record."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pandas as pd

from .claims import (
    demand_gap,
    expiry_gap,
    lots_short_of_stock,
    probability_text,
    unknown_expiry,
    unsupported_probability,
    unsupported_stock_figure,
)
from .reco_readiness import assess
from .risk import EXPIRY_DAYS, HORIZON_DAYS, Snapshot
from .risk_prob import stockout_probability

CATEGORIES: dict[str, dict[str, Any]] = {
    "inventory": {"label": "Current inventory and cover", "filters": ["location_id", "med_id"]},
    "cover": {"label": "Low stock and days of cover", "filters": ["location_id", "med_id", "cover_days"]},
    "stockout": {"label": "Stockout exposure (next 7 days)", "filters": ["location_id", "med_id"]},
    "expiry": {"label": "Expiry exposure (next 30 days)", "filters": ["location_id", "med_id"]},
    "waste": {"label": "Recorded expiry waste", "filters": ["location_id", "med_id", "days"]},
    "purchase_orders": {"label": "Open purchase orders", "filters": ["location_id", "med_id"]},
    "supplier": {"label": "Supplier fulfilment and lead times", "filters": ["supplier_id", "days"]},
    "forecast": {"label": "Forecast availability", "filters": ["location_id", "med_id"]},
    "readiness": {"label": "Recommendation readiness (current data)", "filters": ["location_id", "med_id"]},
    "recommendations": {"label": "Pending recommendations", "filters": ["location_id", "med_id"]},
    "review_history": {"label": "Past review decisions", "filters": ["location_id", "med_id", "days"]},
    "completeness": {"label": "Data completeness", "filters": ["location_id", "med_id"]},
    "tasks": {"label": "Unfinished operational tasks", "filters": ["location_id", "med_id"]},
}


class QueryError(ValueError):
    """The request is incomplete or names something that is not in the data; the message is safe to show."""


Unknown = list[dict[str, str]]


def _col(key: str, label: str, numeric: bool = False) -> dict[str, Any]:
    return {"key": key, "label": label, "numeric": numeric}


def _table(title: str, columns: list[dict], rows: list[dict]) -> dict[str, Any]:
    return {"title": title, "columns": columns, "rows": rows}


def _completeness(total: int, unknown: Unknown, what: str = "medications") -> dict[str, Any]:
    missed = len({u["id"] for u in unknown})
    return {"of": what, "total": total, "assessed": total - missed, "unassessed": missed, "complete": missed == 0, "unknown": unknown}


def _count_sentence(flagged: int, c: dict, what: str) -> str:
    """A count with its denominator. With gaps it is explicitly not the total."""
    if c["complete"]:
        return f"{flagged} of {c['total']} medications {what}. All {c['total']} could be assessed."
    if not c["assessed"]:
        return f"None of the {c['total']} medications could be assessed, so how many {what} is unknown."
    return (f"{flagged} of the {c['assessed']} medications that could be assessed {what}. {c['unassessed']} could not be assessed, so this is not the total for the location: "
            "their exposure is unknown, not nil.")


def _lot_snapshot_note(snap: Snapshot) -> str:
    if pd.isna(snap._lot_date):
        return "There is no lot snapshot."
    age = (snap.as_of - snap._lot_date).days
    return f"Lots are as recorded on {snap._lot_date.date()} ({age} days before the data date); later dispensing and receipts are not reflected."


def _window(snap: Snapshot, days: int, records: pd.Series, what: str) -> tuple[pd.Timestamp, list[str]]:
    start = snap.as_of - pd.Timedelta(days=days)
    first = records.min()
    if pd.isna(first):
        return start, [f"There are no {what} records, so how far back they go is unknown."]
    return start, ([f"{what.capitalize()} records begin {first.date()}, later than the start of the requested window."] if first > start + pd.Timedelta(days=1) else [])


def _inventory(snap: Snapshot, loc: str, meds: list[str], **_: Any) -> dict[str, Any]:
    rows, unknown = [], []
    for med in meds:
        if snap.missing(loc, med, ("inventory",)):
            unknown.append({"id": med, "reason": "no inventory record for the data date"})
            continue
        row: dict[str, Any] = {"med_id": med, "on_hand": snap.on_hand(loc, med), "mean_daily_demand": None, "days_of_cover": None, "note": ""}
        why = "no demand records" if snap.missing(loc, med, ("demand",)) else unsupported_stock_figure(snap, loc, med)
        if why:
            row["note"] = f"cover not given: {why}"
        else:
            f = snap.forecast_daily(loc, med)
            row["mean_daily_demand"] = round(f, 2)
            row["days_of_cover"] = round(row["on_hand"] / f, 1) if f > 0 else None
            row["note"] = "" if f > 0 else "no recent demand, so cover is undefined"
        rows.append(row)
    c = _completeness(len(meds), unknown)
    return {"summary": [f"On-hand stock is recorded for {c['assessed']} of {c['total']} medications at {loc}."],
            "tables": [_table("Stock on hand", [_col("med_id", "Medication"), _col("on_hand", "On hand (recorded)", True), _col("mean_daily_demand", "Mean daily demand, last 28 records", True),
                                               _col("days_of_cover", "Days of cover (estimate)", True), _col("note", "Note")], rows)],
            "completeness": c, "limitations": ["Days of cover is stock divided by recent mean demand: an estimate, not an observation.", "Lots carry no receipt date, so the age of the stock cannot be computed."],
            "evidence": [f"inventory:{loc}:{r['med_id']}:{snap.as_of.date()}" for r in rows]}


COVER_DAYS_DEFAULT = 30       # where the adjustable cover filter starts: an illustration, not a policy for what counts as too much stock


def _check_first(meds: list[str]) -> list[str]:
    """No figure can be given, but the raw calculation crosses the line: these must not sit unnoticed among the unassessed."""
    return [f"Check first, the records are too weak for a figure but these may be at risk: {', '.join(meds)}."] if meds else []


def _expiry_position(snap: Snapshot, loc: str, med: str) -> str:
    """What the expiry gate can say about this stock: an estimate, none flagged, or not assessed."""
    if expiry_gap(snap, loc, med):
        return "not assessed"
    r = snap.expiry_risk(loc, med)
    partial = " (some stock has no lot record)" if lots_short_of_stock(snap, loc, med) else ""
    return (f"{r['expiring_units_30d']} units (estimate)" if r["at_risk"] else "none flagged") + partial


def _cover(snap: Snapshot, loc: str, meds: list[str], cover_days: int, **_: Any) -> dict[str, Any]:
    """Low: recorded stock lasts fewer days, at recent mean demand, than the supplier's observed 90th-percentile lead time. The second list is every medication with more cover than the
    days the caller chose, shown with its lead time and expiry position; it is not a finding that the stock is excess."""
    low, excess, idle, unknown, evidence = [], [], [], [], []
    empty: list[dict] = []
    check: list[str] = []
    for med in meds:
        if not snap.missing(loc, med, ("inventory",)) and snap.on_hand(loc, med) == 0:       # a recorded fact: it needs no demand figure
            empty.append({"med_id": med, "open_qty": sum(o["qty_ordered"] for o in snap.pipeline(loc, med))})
        gone = snap.missing(loc, med)
        why = f"no {' or '.join(gone)} records" if gone else unsupported_stock_figure(snap, loc, med)
        lead = snap.lead_stats(snap._catalog.supplier_id[med])["p90"]
        if why:
            unknown.append({"id": med, "reason": why})
            if not gone and lead is not None and snap.on_hand(loc, med) > 0 and snap.forecast_daily(loc, med) > 0 and snap.on_hand(loc, med) / snap.forecast_daily(loc, med) < lead:
                check.append(med)
            continue
        stock, daily = snap.on_hand(loc, med), snap.forecast_daily(loc, med)
        if daily <= 0:
            idle.append({"med_id": med, "on_hand": stock})
            unknown.append({"id": med, "reason": "no recent demand, so cover is undefined"})
            continue
        elif lead is None:
            unknown.append({"id": med, "reason": "fewer than three received orders from the supplier, so there is no observed lead time to compare with"})
            continue
        else:
            days_cover = stock / daily
            orders = snap.pipeline(loc, med)
            due = min((o["expected_date"] for o in orders), default=None)
            row = {"med_id": med, "on_hand": stock, "days_of_cover": round(days_cover, 1), "lead_p90": round(lead, 1), "open_qty": sum(o["qty_ordered"] for o in orders),
                   "expected": None if due is None else f"{due} (past)" if pd.Timestamp(due) < snap.as_of else due}
            if days_cover < lead:
                low.append(row)
            if days_cover > cover_days:           # not exclusive: the chosen threshold can be below the lead time
                excess.append({**row, "expiry": _expiry_position(snap, loc, med)})
        evidence.append(f"cover:{loc}:{med}:{snap.as_of.date()}")
    low.sort(key=lambda r: (r["days_of_cover"], r["med_id"]))
    excess.sort(key=lambda r: (-r["days_of_cover"], r["med_id"]))
    c = _completeness(len(meds), unknown)
    columns = [_col("med_id", "Medication"), _col("days_of_cover", "Days of cover", True), _col("lead_p90", "Lead time, days (p90)", True), _col("on_hand", "On hand", True),
               _col("open_qty", "On order", True), _col("expected", "Earliest expected")]
    tables = [_table("No stock on hand on the data date", [_col("med_id", "Medication"), _col("open_qty", "Units on open orders", True)], empty),
              _table("Low: less cover than the supplier's lead time", columns, low), _table(f"More than {cover_days} days of cover (threshold you chose)", [*columns, _col("expiry", "Expiring unsold within 30 days")], excess)]
    if idle:
        tables.append(_table("No recent demand: cover is undefined", [_col("med_id", "Medication"), _col("on_hand", "On hand", True)], idle))
    ordered = sum(1 for r in low if r["open_qty"])
    summary = [_count_sentence(len(low), c, "have less cover than the supplier's lead time"), _count_sentence(len(excess), c, f"have more than {cover_days} days of cover, the threshold chosen here"),
               *_check_first(check)]
    if empty:
        summary.insert(0, f"Recorded with no stock on hand: {len(empty)} ({', '.join(r['med_id'] for r in empty)}).")
    if ordered:
        summary.append(f"Of those with low cover, {ordered} already have units on order: check the order before placing another.")
    return {"summary": summary,
            "tables": tables, "completeness": c,
            "limitations": [f"Cover is recorded stock divided by mean demand over the last 28 records. The days-of-cover threshold is a filter you choose ({COVER_DAYS_DEFAULT} is only the starting value). More cover than it does not mean the stock is excess: check the lead time, expiry and how the demand behaves.",
                            "Open orders are shown but not added to cover. This is not a recommendation to order or to return stock.",
                            "Lead time is the 90th percentile over all recorded receipts, as the replenishment policy uses; the supplier view, limited to a window, can differ.",
                            "Shelf life is not considered."], "evidence": evidence}


def _stockout(snap: Snapshot, loc: str, meds: list[str], threshold: float, **_: Any) -> dict[str, Any]:
    found, unknown = [], []
    check: list[str] = []
    for med in meds:
        gone = snap.missing(loc, med)
        why = f"no {' or '.join(gone)} records" if gone else unsupported_probability(snap, loc, med)
        if why and not gone and stockout_probability(snap, loc, med)["p_stockout"] >= threshold:
            check.append(med)
        r = None if why else stockout_probability(snap, loc, med)
        if r is not None and r.get("n_sims") == 0:
            why = "no recent demand, so nothing was simulated"
        if why or r is None:
            unknown.append({"id": med, "reason": str(why)})
            continue
        found.append((r["p_stockout"], {"med_id": med, "probability": probability_text(round(r["p_stockout"] * 100, 1)), "on_hand": r["on_hand"], "open_orders": r["pending_orders"],
                                        "at_threshold": "yes" if r["p_stockout"] >= threshold else "no"}, r["source_id"]))
    found.sort(key=lambda x: (-x[0], x[1]["med_id"]))
    c = _completeness(len(meds), unknown)
    flagged = sum(1 for p, _, _ in found if p >= threshold)
    return {"summary": [_count_sentence(flagged, c, f"are at or above the {threshold:.0%} alert level for a stockout within {HORIZON_DAYS} days"), *_check_first(check)],
            "tables": [_table("Estimated stockout probability", [_col("med_id", "Medication"), _col("probability", "Probability (estimate)", True), _col("at_threshold", "At alert level"),
                                                                 _col("on_hand", "On hand", True), _col("open_orders", "Open orders", True)], [row for _, row, _ in found])],
            "completeness": c, "limitations": ["Probabilities are simulation estimates on synthetic data; <1% and >99% are not certainty."], "evidence": [s for _, _, s in found]}


def _expiry(snap: Snapshot, loc: str, meds: list[str], **_: Any) -> dict[str, Any]:
    estimates, lots, unknown, evidence = [], [], [], []
    flagged = 0
    check: list[str] = []
    for med in meds:
        gone = snap.missing(loc, med)
        gap = None if gone else expiry_gap(snap, loc, med)                  # the same gate as the Risks page
        why = f"no {' or '.join(gone)} records" if gone else gap[1] if gap else None
        if why:
            unknown.append({"id": med, "reason": why})
            if not snap.missing(loc, med, ("demand",)) and snap.expiry_risk(loc, med)["at_risk"]:
                check.append(med)
        else:
            r = snap.expiry_risk(loc, med)
            flagged += r["at_risk"]
            evidence.append(r["source_id"])
            if r["lots_within_30d"]:
                estimates.append({"med_id": med, "expiring_units": r["expiring_units_30d"], "lots": r["lots_within_30d"], "flag": ("yes" if r["at_risk"] else "no") + (" (some stock has no lot record)" if lots_short_of_stock(snap, loc, med) else "")})
        # Recorded lots are observations and are listed even where no estimate can be made.
        for lot in sorted(snap.lots(loc, med), key=lambda x: x["expiry"]):
            left = (pd.Timestamp(lot["expiry"]) - snap.as_of).days
            if left <= EXPIRY_DAYS:
                lots.append({"med_id": med, "qty": lot["qty"], "expiry": lot["expiry"], "days_left": left, "state": "date has passed" if left < 0 else "expires within window"})
    c = _completeness(len(meds), unknown)
    lots.sort(key=lambda x: (x["expiry"], x["med_id"]))
    return {"summary": [_count_sentence(flagged, c, f"are flagged for expiry within {EXPIRY_DAYS} days (5 or more units)"), *_check_first(check)],
            "tables": [_table("Estimated units expiring unsold (assessed medications with lots in the window)", [_col("med_id", "Medication"), _col("expiring_units", "Units (estimate)", True),
                                                                 _col("lots", "Lots in window", True), _col("flag", "Flagged")], estimates),
                       _table("Recorded lots dated within the window", [_col("med_id", "Medication"), _col("qty", "Quantity", True), _col("expiry", "Expiry date"), _col("days_left", "Days left", True),
                                                                        _col("state", "State")], lots)],
            "completeness": c, "limitations": [_lot_snapshot_note(snap), "The unit estimate assumes first-expiry-first-out and recent mean demand."], "evidence": evidence}


def _waste(snap: Snapshot, loc: str, meds: list[str], days: int, **_: Any) -> dict[str, Any]:
    start, notes = _window(snap, days, snap._demand.date, "demand")
    w = snap.ds.waste  # type: ignore[attr-defined]
    w = w[(w.location_id == loc) & w.med_id.isin(meds) & (w.date > start) & (w.date <= snap.as_of)]
    cost = snap._catalog.unit_cost
    rows = [{"med_id": med, "units": int(g.qty.sum()), "events": int(len(g)), "cost": round(float(g.qty.sum()) * float(cost[med]), 2), "last": str(g.date.max().date())}
            for med, g in w.groupby("med_id")]
    rows.sort(key=lambda r: (-r["cost"], r["med_id"]))
    total = sum(r["units"] for r in rows)
    periods = []                                  # whole 30-day periods inside both the window and the records, newest first
    first = snap._demand.date.min()
    for n in range(days // 30):
        end = snap.as_of - pd.Timedelta(days=30 * n)
        begin = end - pd.Timedelta(days=30)
        if pd.isna(first) or begin + pd.Timedelta(days=1) < first:
            break
        g = w[(w.date > begin) & (w.date <= end)]
        periods.append({"from": str((begin + pd.Timedelta(days=1)).date()), "to": str(end.date()), "units": int(g.qty.sum()), "events": int(len(g))})
    said = (f"{total} units of expired stock are recorded as waste at {loc} in the {days} days to {snap.as_of.date()}, across {len(rows)} medications." if rows
            else f"No expiry waste is recorded at {loc} in the {days} days to {snap.as_of.date()}. That is the absence of a record, not proof that nothing was wasted.")
    return {"summary": [said], "tables": [_table("Recorded waste", [_col("med_id", "Medication"), _col("units", "Units (recorded)", True), _col("events", "Events", True),
                                                                   _col("cost", "Cost at catalogue unit price", True), _col("last", "Latest event")], rows),
                                          _table("Recorded waste by 30-day period", [_col("from", "From"), _col("to", "To"), _col("units", "Units (recorded)", True), _col("events", "Events", True)], periods)],
            "completeness": None, "limitations": ["Cost multiplies recorded units by the current synthetic catalogue price; it is not an accounting figure.",
                                                   "A period with no recorded waste shows 0 records, which does not prove nothing was wasted. Only whole periods are listed.", *notes],
            "evidence": [f"waste:{loc}:{r['med_id']}:{snap.as_of.date()}" for r in rows]}


def order_records(snap: Snapshot, loc: str) -> bool:
    """Whether any purchase order, received or not, is recorded for the location. Without one, "none open" would say nothing."""
    return bool((snap._po.location_id == loc).any())


def _purchase_orders(snap: Snapshot, loc: str, meds: list[str], **_: Any) -> dict[str, Any]:
    po = snap._po[(snap._po.location_id == loc) & snap._po.med_id.isin(meds) & snap._po.receipt_date.isna()].sort_values(["expected_date", "po_id"])
    rows = [{"po_id": r.po_id, "med_id": r.med_id, "supplier_id": r.supplier_id, "qty": int(r.qty_ordered), "ordered": str(r.order_date.date()), "expected": str(r.expected_date.date()),
             "days_past": max(0, (snap.as_of - r.expected_date).days)} for r in po.itertuples()]
    late = sum(1 for r in rows if r["days_past"] > 0)
    said = (f"{len(rows)} purchase orders at {loc} have no receipt recorded; past the expected date: {late}." if order_records(snap, loc)
            else f"There are no purchase order records at all for {loc}, so whether anything is on order there is unknown.")
    return {"summary": [said],
            "tables": [_table("Orders without a receipt", [_col("po_id", "Order"), _col("med_id", "Medication"), _col("supplier_id", "Supplier"), _col("qty", "Quantity ordered", True),
                                                          _col("ordered", "Ordered"), _col("expected", "Expected"), _col("days_past", "Days past expected", True)], rows)],
            "completeness": None, "limitations": ["A missing receipt means delivery is not evidenced; the order may be late, lost or simply not yet recorded."],
            "evidence": [f"po:{r['po_id']}" for r in rows]}


def _supplier(snap: Snapshot, supplier_id: str | None, days: int, **_: Any) -> dict[str, Any]:
    start, notes = _window(snap, days, snap._po.order_date, "purchase order")
    everyone = sorted(snap.ds.suppliers.supplier_id)  # type: ignore[attr-defined]
    if supplier_id and supplier_id not in everyone:
        raise QueryError(f"unknown supplier {supplier_id}")
    fulfil, leads = [], []
    fell_due = 0
    for sid in [supplier_id] if supplier_id else everyone:
        po = snap._po[snap._po.supplier_id == sid]
        due = po[(po.expected_date >= start) & (po.expected_date < snap.as_of)]     # due today can still arrive
        got = due[due.receipt_date.notna()]
        on_time = int((got.receipt_date <= got.expected_date).sum())
        ordered = int(got.qty_ordered.sum())
        fell_due += len(due)
        fulfil.append({"supplier_id": sid, "due": int(len(due)), "on_time": on_time, "late": int(len(got)) - on_time, "not_received": int(len(due) - len(got)),
                       "on_time_share": f"{on_time / len(due):.0%}" if len(due) else None, "fill": f"{got.qty_received.sum() / ordered:.0%}" if ordered else None})
        done = po[po.receipt_date.notna() & (po.receipt_date > start)]
        lead = (done.receipt_date - done.order_date).dt.days
        enough = len(lead) >= 3
        leads.append({"supplier_id": sid, "orders": int(len(lead)), "shortest": int(lead.min()) if enough else None, "median": round(float(lead.quantile(0.5)), 1) if enough else None,
                      "p90": round(float(lead.quantile(0.9)), 1) if enough else None, "longest": int(lead.max()) if enough else None})
    return {"summary": [f"Across all locations, {fell_due} orders fell due in the {days} days before {snap.as_of.date()} (orders due that day are not yet counted)."],
            "tables": [_table("Fulfilment of orders that fell due", [_col("supplier_id", "Supplier"), _col("due", "Due", True), _col("on_time", "Received by expected date", True), _col("late", "Received late", True),
                                                                    _col("not_received", "No receipt yet", True), _col("on_time_share", "On time, of due", True), _col("fill", "Quantity received, of ordered on received orders", True)], fulfil),
                       _table("Lead time in days, orders received in the window", [_col("supplier_id", "Supplier"), _col("orders", "Orders", True), _col("shortest", "Shortest", True),
                                                                                   _col("median", "Median", True), _col("p90", "90th percentile", True), _col("longest", "Longest", True)], leads)],
            "completeness": None, "limitations": ["Lead times are given only with three or more received orders. Orders still outstanding are not in them, so long delays can be understated.",
                            "An order received by its expected date counts as on time even if it arrived short; the quantity column shows shortfalls, and a short order is no longer listed as open.", *notes],
            "evidence": [f"supplier:{r['supplier_id']}:{snap.as_of.date()}" for r in fulfil]}


def _forecast(snap: Snapshot, loc: str, meds: list[str], forecast: Callable[[str, str], dict[str, Any]], **_: Any) -> dict[str, Any]:
    rows, unknown = [], []
    for med in meds:
        gap = demand_gap(snap, loc, med)                                    # the same gate, and words, as the forecast page
        why = gap[1] if gap else None
        if why is None:
            try:
                f = forecast(loc, med)
            except (KeyError, IndexError, ValueError):
                why = "the forecast could not be computed"
            else:
                if not f.get("computed", True):
                    why = f.get("reason") or "the forecast method could not produce a figure from the recorded demand"
                elif not 0 <= (snap.as_of - pd.Timestamp(f["as_of"])).days <= 1:
                    why = "the demand records end on a different date from the inventory data"
        if why:
            unknown.append({"id": med, "reason": why})
            continue
        rows.append({"med_id": med, "forecast": f["forecast"], "low": f["interval_80"][0], "high": f["interval_80"][1], "method": f["method"], "source": f["source_id"]})
    c = _completeness(len(meds), unknown)
    return {"summary": [f"A forecast is available for {c['assessed']} of {c['total']} medications at {loc}."],
            "tables": [_table("Forecast daily demand", [_col("med_id", "Medication"), _col("forecast", "Units per day (forecast)", True), _col("low", "80% interval low", True),
                                                       _col("high", "80% interval high", True), _col("method", "Method")], rows)],
            "completeness": c, "limitations": ["Forecasts, not observations. Interval coverage differs by medication category; see Models and evaluation."],
            "evidence": [r.pop("source") for r in rows]}


def _readiness(snap: Snapshot, loc: str, meds: list[str], **_: Any) -> dict[str, Any]:
    rows, evidence = [], []
    unknown: Unknown = []
    for med in meds:
        report = assess(snap, loc, med)
        bad = [k for k in report["checks"] if k["status"] != "ok"]
        rows.append({"med_id": med, "state": report["state"].replace("_", " "), "checks": "; ".join(f"{k['check']}: {k['status']}" for k in bad) or "all ok"})
        evidence.append(f"readiness:{loc}:{med}:{snap.as_of.date()}")
    order = {"not ready": 0, "ready with warnings": 1, "ready": 2}
    rows.sort(key=lambda r: (order.get(r["state"], 0), r["med_id"]))
    c = _completeness(len(meds), unknown)
    count = sum(1 for r in rows if r["state"] == "not ready")
    return {"summary": [_count_sentence(count, c, "have inputs that are not ready for a recommendation"),
                        f"{sum(1 for r in rows if r['state'] == 'ready with warnings')} more are ready only with warnings."],
            "tables": [_table("Readiness of the current data", [_col("med_id", "Medication"), _col("state", "State"), _col("checks", "Checks that are not ok")], rows)],
            "completeness": c, "limitations": ["This assesses the current data. It is not the evidence stored with an earlier recommendation, and the limits are configurable assumptions."], "evidence": evidence}


ROW_LIMIT = 2000


def _capped(rows: list[dict]) -> list[str]:
    return [f"Only the newest {ROW_LIMIT} recommendations of this location were read; older ones are not counted."] if len(rows) >= ROW_LIMIT else []


def _recommendations(snap: Snapshot, loc: str, meds: list[str], recommendations: list[dict], **_: Any) -> dict[str, Any]:
    rows = [r for r in recommendations if r["location_id"] == loc and r["med_id"] in meds and r["status"] == "pending"]
    return {"summary": [f"{len(rows)} advisory recommendations at {loc} are waiting for a person's review."],
            "tables": [_table("Waiting for review", [_col("id", "No.", True), _col("med_id", "Medication"), _col("advised_qty", "Advised quantity", True), _col("as_of", "Data date"),
                                                    _col("readiness", "Stored readiness")], rows)],
            "completeness": None, "limitations": ["Advice only; nothing is ordered. Each figure is as stored when the recommendation was made.",
                            "Recommendations are not generated for zero quantities or missing records, so none waiting does not mean nothing is needed.", *_capped(recommendations)],
            "evidence": [f"recommendation:{r['id']}" for r in rows]}


def _review_history(snap: Snapshot, loc: str, meds: list[str], recommendations: list[dict], days: int, **_: Any) -> dict[str, Any]:
    start = str((snap.as_of - pd.Timedelta(days=days)).date())
    rows = [r for r in recommendations if r["location_id"] == loc and r["med_id"] in meds and r["status"] != "pending" and start < r["as_of"] <= str(snap.as_of.date())]
    accepted = sum(1 for r in rows if r["status"] == "accepted")
    return {"summary": [f"{len(rows)} recommendations dated in the last {days} days at {loc} have been decided: {accepted} accepted, {len(rows) - accepted} rejected."],
            "tables": [_table("Decisions", [_col("id", "No.", True), _col("med_id", "Medication"), _col("advised_qty", "Advised quantity", True), _col("as_of", "Data date"), _col("status", "Decision")], rows)],
            "completeness": None, "limitations": ["A decision records what a reviewer chose. It does not show whether the advice was right.", *_capped(recommendations)],
            "evidence": [f"recommendation:{r['id']}" for r in rows]}


def _completeness_query(snap: Snapshot, loc: str, meds: list[str], **_: Any) -> dict[str, Any]:
    rows, unknown = [], []
    since = snap.as_of - pd.Timedelta(days=28)
    lots = set(snap._lots[snap._lots.location_id == loc].med_id)
    for med in meds:
        series = snap._series.get((loc, med))
        days = 0 if series is None else int((series.index > since).sum())
        stock = not snap.missing(loc, med, ("inventory",))
        gaps = ([f"demand recorded on {days} of the last 28 days"] if days < 28 else []) + ([] if stock else ["no inventory record for the data date"])
        if med not in lots and (not stock or snap.on_hand(loc, med) > 0):
            gaps.append("no lot records for stock that may be on hand")
        elif problem := unknown_expiry(snap, loc, med):
            gaps.append(problem)
        elif lots_short_of_stock(snap, loc, med):
            gaps.append("the lot records account for less than the stock on hand, so some expiry dates are unknown")
        rows.append({"med_id": med, "demand_days": days, "inventory": "yes" if stock else "no", "lots": "yes" if med in lots else "none recorded", "gaps": "; ".join(gaps) or "none found"})
        if gaps:
            unknown.append({"id": med, "reason": "; ".join(gaps)})
    rows.sort(key=lambda r: (r["gaps"] == "none found", r["med_id"]))
    c = _completeness(len(meds), unknown)
    return {"summary": [f"{c['assessed']} of {c['total']} medications at {loc} have no gap in the records checked; {c['unassessed']} have at least one."],
            "tables": [_table("Records by medication", [_col("med_id", "Medication"), _col("demand_days", "Demand days of 28", True), _col("inventory", "Inventory on data date"), _col("lots", "Lots"), _col("gaps", "Gaps")], rows)],
            "completeness": c, "limitations": [_lot_snapshot_note(snap), "Only these records are checked: demand in the last 28 days, inventory on the data date and lot records. Purchase orders, receipts and waste are not checked, and a record that is present can still be wrong."],
            "evidence": [f"completeness:{loc}:{r['med_id']}:{snap.as_of.date()}" for r in rows]}


def _tasks(snap: Snapshot, loc: str, med_id: str | None, tasks: list[dict], **_: Any) -> dict[str, Any]:
    """Recorded tasks as they are now, not as of the data date. Titles and notes are never passed in: they are free text."""
    rows = [t for t in tasks if t["location_id"] == loc and (med_id is None or t["med_id"] == med_id)]
    overdue, waiting, unowned = sum(1 for t in rows if t["overdue"]), sum(1 for t in rows if t["escalation_waiting"]), sum(1 for t in rows if not t["owner"])
    shown = [{"id": t["id"], "priority": t["priority"], "kind": t["kind"].replace("_", " "), "state": t["state"].replace("_", " "), "med_id": t["med_id"], "owner": t["owner"],
              "due_date": t["due_date"], "overdue": "yes" if t["overdue"] else "no", "escalation": "waiting" if t["escalation_waiting"] else "none waiting"} for t in rows]
    return {"summary": [f"{'At least ' if len(tasks) >= ROW_LIMIT else ''}{len(rows)} unfinished tasks are recorded at {loc} now: {overdue} overdue, {waiting} with an escalation waiting, {unowned} without an owner."],
            "tables": [_table("Unfinished tasks", [_col("id", "Task", True), _col("priority", "Priority"), _col("kind", "Type"), _col("state", "State"), _col("med_id", "Medication"),
                                                   _col("owner", "Owner"), _col("due_date", "Due"), _col("overdue", "Overdue"), _col("escalation", "Escalation")], shown)],
            "completeness": None, "limitations": ["Tasks are as recorded now, and overdue is judged against today's date (UTC), not the data date of the stock figures.",
                                                  "Only tasks that someone recorded are listed: none listed does not mean there is nothing to do.",
                                                  "Titles and notes are not included; open the task to read them.",
                                                  *([f"Only the first {ROW_LIMIT} tasks by priority were read."] if len(tasks) >= ROW_LIMIT else [])],
            "evidence": [f"task:{t['id']}" for t in rows]}


_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    "inventory": _inventory, "cover": _cover, "stockout": _stockout, "expiry": _expiry, "waste": _waste, "purchase_orders": _purchase_orders, "supplier": _supplier, "forecast": _forecast,
    "readiness": _readiness, "recommendations": _recommendations, "review_history": _review_history, "completeness": _completeness_query, "tasks": _tasks}


def query(snap: Snapshot, category: str, *, location_id: str | None = None, med_id: str | None = None, supplier_id: str | None = None, days: int = 90,
          cover_days: int | None = None, threshold: float = 0.15, forecast: Callable[[str, str], dict[str, Any]] | None = None, recommendations: list[dict] | None = None, tasks: list[dict] | None = None) -> dict[str, Any]:
    """Run one category. A filter the category does not use is refused, so a caller never believes a result was narrowed when it was not."""
    spec = CATEGORIES.get(category)
    if spec is None:
        raise QueryError("unknown category")
    for name, value in (("location_id", location_id), ("med_id", med_id), ("supplier_id", supplier_id)):
        if value and name not in spec["filters"]:
            raise QueryError(f"{name} does not apply to {category}")
    if cover_days is not None and "cover_days" not in spec["filters"]:
        raise QueryError(f"cover_days does not apply to {category}")
    meds: list[str] = []
    if "location_id" in spec["filters"]:
        if not location_id:
            raise QueryError("choose a location")
        if location_id not in set(snap.ds.locations.location_id):  # type: ignore[attr-defined]
            raise QueryError(f"unknown location {location_id}")
        if med_id and med_id not in snap._catalog.index:
            raise QueryError(f"unknown medication {med_id}")
        meds = [med_id] if med_id else sorted(snap._catalog.index)
    if category == "tasks" and tasks is None:
        raise QueryError(f"the tasks of {location_id} were not read")      # not read is not the same as none
    out = _HANDLERS[category](snap=snap, loc=location_id, meds=meds, supplier_id=supplier_id, days=days, cover_days=cover_days or COVER_DAYS_DEFAULT, threshold=threshold, forecast=forecast, recommendations=recommendations or [], med_id=med_id, tasks=tasks)
    if narrowed := med_id or supplier_id:
        out["summary"] = [f"{narrowed} only: {s}" for s in out["summary"]]
    return {"category": category, "label": spec["label"], "as_of": str(snap.as_of.date()), "location_id": location_id, "med_id": med_id, "supplier_id": supplier_id,
            "days": days if "days" in spec["filters"] else None,
            "cover_days": (cover_days or COVER_DAYS_DEFAULT) if "cover_days" in spec["filters"] else None, **out}
