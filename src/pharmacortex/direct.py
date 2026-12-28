"""Answers to the supported question forms without a language model.

`intent.parse` already says which item, figure and operation are wanted, so the application can pick the evidence itself. The result goes through the same
`claims.verify` and `intent.check` as a model's selection, so a missing or unusable record is refused here for the same reasons."""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from sqlalchemy.exc import TimeoutError as PoolTimeout

from . import claims, insights, intent
from .tools import ToolBox, ToolError

LISTED = 50          # the most order lines a typed answer writes out; it says when there are more
_ONE_RECORD: dict[str, tuple[str, tuple[str, ...]]] = {"on_hand": ("get_stockout_risk", ("on_hand",)), "pending_orders": ("get_stockout_risk", ("pending_orders",)),
               "forecast": ("get_stockout_risk", ("forecast_daily",)), "days_of_cover": ("get_stockout_risk", ("days_of_cover",)),
               "stockout_probability": ("get_stockout_probability", ("stockout_probability", "on_hand")), "expiry": ("get_expiry_risk", ("expiring_units_30d", "lots_within_30d")),
               "anomalies": ("get_anomalies", ("anomaly_events",)), "replenishment": ("get_replenishment_advice", ("advised_qty", "inventory_position", "open_orders_quantity")),
               "readiness": ("get_recommendation_readiness", ("readiness_state", "readiness_status", "evidence_found", "checks_warning", "checks_blocking"))}


def _fact(record: dict, metric: str) -> dict | None:
    """A claim for one figure of one record, or None when the record does not hold it."""
    prefix = record["source_id"].split(":")[0]
    spec = claims.CATALOGUE[prefix][1].get(metric)
    if spec is None or claims._get(record, spec.field) is None:
        return None
    entity = claims.evidence_index([record])[record["source_id"]].entity
    return {"type": "fact", "source_id": record["source_id"], "metric": metric, "value": claims._shown(claims._get(record, spec.field), spec.unit), "unit": spec.unit, **entity}


def _comparison(a: dict, b: dict, metric: str) -> list[dict]:
    """The comparison claim, or nothing when either record lacks a number to compare."""
    spec = claims.CATALOGUE[a["source_id"].split(":")[0]][1][metric]
    x, y = claims._get(a, spec.field), claims._get(b, spec.field)
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (x, y)):
        return []
    relation = "higher" if x > y else "lower" if x < y else "equal"
    return [{"type": "comparison", "source_id": a["source_id"], "other_source_id": b["source_id"], "metric": metric, "relation": relation}]


def _select(asked: intent.Intent, call: Any) -> list[dict]:
    loc, meds = asked.location, asked.meds
    if asked.kind == "ranking":
        result = call("rank_stockout_probability", {"location_id": loc, "top_n": asked.top_n or intent.DEFAULT_RANKING})
        return [c for r in result["items"] if (c := _fact(r, "stockout_probability"))]
    if asked.kind == "location_anomalies":
        return [c for c in [_fact(call("get_location_risk_flags", {"location_id": loc}), "anomaly_flags")] if c]
    if asked.kind == "lead_time":
        records = [call("get_supplier_lead_time", {"med_id": m}) for m in meds] or [call("get_supplier_profile", {"supplier_id": s}) for s in asked.suppliers]
        observed = all(r.get("p90") is not None for r in records)
        if asked.operation == "compare":
            return _comparison(records[0], records[1], "lead_time_p90_days") if observed else []
        lead: tuple[str, ...] = ("lead_time_p50_days", "lead_time_p90_days") if observed else ("nominal_lead_days",)
        return [c for m in lead if (c := _fact(records[0], m))]
    tool, metrics = _ONE_RECORD[asked.kind]
    records = [call(tool, {"location_id": loc, "med_id": m}) for m in meds]
    if asked.operation == "compare":
        return _comparison(records[0], records[1], metrics[0])
    found = [c for m in metrics if (c := _fact(records[0], m))]
    if asked.kind == "readiness":            # a state comes with the check count that qualifies it; a status or "found" stands in only where there is no state
        state = records[0].get("state")
        keep = ({"readiness_state", {"ready_with_warnings": "checks_warning", "not_ready": "checks_blocking"}.get(state)} if state
                else {"readiness_status"} if records[0].get("readiness_status") else {"evidence_found"})
        found = [c for c in found if c["metric"] in keep]
    return found


Forecast = Callable[[str, str], dict[str, Any]]
_CATEGORY = {"on_hand": "inventory", "pending_orders": "purchase_orders", "forecast": "forecast", "ranking": "stockout", "readiness": "readiness",
             "location_waste": "waste", "location_gaps": "completeness", "location_orders": "purchase_orders"}


def from_guided(asked: intent.Intent, question: str, forecast: Forecast | None) -> bool:
    """Whether the guided lookups answer this question. They then answer it alone, so a typed question cannot give another figure than they do, or hide what they disclose.
    A readiness question that names the recommendation asks for the evidence stored with it, which is not the guided view of the current data."""
    if asked.kind == "forecast":
        return forecast is not None             # without the served forecast (library use) it is the plain average, labelled as such
    if asked.kind == "readiness":
        return "recommendation" not in question.lower()
    return asked.kind in _CATEGORY


def guided_only(asked: intent.Intent) -> bool:
    """Forms no evidence claim can express: the model is not asked about them in any configuration."""
    return asked.kind.startswith("location_") and asked.kind != "location_anomalies" or asked.operation == "compare_locations"


def never_model(asked: intent.Intent, question: str, forecast: Forecast | None) -> bool:
    """Questions the application answers itself even with the model on: those of the guided lookups, and expiry, whose lot-record caveats are applied here."""
    return asked.kind == "expiry" or from_guided(asked, question, forecast)


def _refusal(reason: str) -> dict[str, Any]:
    return {"status": "cannot_answer", "answer": f"No figure is given: {reason}.", "claims": [], "sources": [], "tool_calls": []}


def _answered(lines: list[str], sources: list[str]) -> dict[str, Any]:
    return {"status": "answered", "answer": "\n".join(lines), "claims": [], "sources": sources, "tool_calls": []}


def _ranking(asked: intent.Intent, snap: Any) -> dict[str, Any]:
    result = insights.query(snap, "stockout", location_id=asked.location)
    rows, gaps = result["tables"][0]["rows"], result["completeness"]
    shown = rows[:asked.top_n or intent.DEFAULT_RANKING]
    unassessed = [f"Not in this ranking, because they could not be assessed ({gaps['unassessed']}): " + "; ".join(f"{u['id']}: {u['reason']}" for u in gaps["unknown"]) + "."] if gaps["unassessed"] else []
    unassessed += [s for s in result["summary"] if s.startswith("Check first")]      # said with or without a ranking: it matters most when nothing can be ranked
    if not shown:
        refused = _refusal(f"no medication at {asked.location} could be assessed")
        return {**refused, "answer": "\n".join([refused["answer"], *unassessed])}
    lines = [f"The {len(shown)} highest of {len(rows)} assessed medications at {asked.location}; the others, some possibly with the same estimate, are not listed."]
    lines += [f"{r['med_id']}: estimated stockout probability {r['probability']} within 7 days; on hand {r['on_hand']}, open orders {r['open_orders']}." for r in shown]
    lines += [*unassessed, f"Data as of {snap.as_of.date()}."]
    return _answered(lines, result["evidence"][:len(shown)])


def _listing(asked: intent.Intent, snap: Any) -> dict[str, Any]:
    """A whole guided lookup for one location, written out with its limitations: nothing the lookup discloses is dropped."""
    result = insights.query(snap, _CATEGORY[asked.kind], location_id=asked.location, days=asked.days or 90)         # categories without a period ignore it
    rows, sources = result["tables"][0]["rows"], result["evidence"]
    lines = list(result["summary"])
    if asked.kind == "location_waste":
        lines += [f"  {r['med_id']}: {r['units']} units in {r['events']} events, cost {r['cost']}, latest {r['last']}" for r in rows]
        lines += [f"  {p['from']} to {p['to']}: {p['units']} units in {p['events']} events" for p in result["tables"][1]["rows"]]
    elif asked.kind == "location_gaps":
        lines += [f"  {r['med_id']}: {r['gaps']}" for r in rows if r["gaps"] != "none found"]
    else:
        lines += [f"  {r['po_id']}: {r['med_id']}, {r['qty']} units, expected {r['expected']}" + (f", {r['days_past']} days past" if r["days_past"] else "") for r in rows[:LISTED]]
        if len(rows) > LISTED:
            lines.append(f"The first {LISTED} of {len(rows)} orders, by expected date, are listed; the guided lookup lists all of them.")
            sources = sources[:LISTED]
    lines += [*result["limitations"], f"Data as of {snap.as_of.date()}."]
    return _answered(lines, sources)


def _guided(asked: intent.Intent, toolbox: ToolBox, forecast: Forecast | None) -> dict[str, Any]:
    snap, loc, category = toolbox.snap, asked.location, _CATEGORY[asked.kind]
    if asked.kind == "ranking":
        return _ranking(asked, snap)
    if asked.kind.startswith("location_"):
        return _listing(asked, snap)
    lines: list[str] = []
    sources: list[str] = []
    values: list[float] = []
    caveats: list[str] = []
    unknown_sites = False                                       # a site with no order records at all: nothing is compared with it
    across = asked.operation == "compare_locations"
    for loc, med in [(site, asked.meds[0]) for site in asked.locations] if across else [(loc, med) for med in asked.meds]:
        result = insights.query(snap, category, location_id=loc, med_id=med, forecast=forecast)
        rows = result["tables"][0]["rows"]
        if asked.kind == "pending_orders":                      # no rows is a fact here: no order without a receipt is recorded, if orders are recorded at all
            caveats += result["limitations"]
            if not insights.order_records(snap, loc or ""):
                unknown_sites = True
                lines.append(f"{med} at {loc}: {result['summary'][0].removeprefix(f'{med} only: ')}")
                continue
            values.append(len(rows))
            lines.append(f"{med} at {loc}: {len(rows)} purchase orders with no receipt recorded, {sum(r['qty'] for r in rows)} units.")
            lines += [f"  {r['po_id']}: {r['qty']} units, expected {r['expected']}" + (f", {r['days_past']} days past" if r["days_past"] else "") for r in rows]
            sources += result["evidence"] or [f"purchase_orders:{loc}:{med}:{snap.as_of.date()}"]
            continue
        if not rows:
            return _refusal(f"{med} at {loc}: {result['completeness']['unknown'][0]['reason']}")
        row = rows[0]
        if asked.kind == "on_hand":
            values.append(row["on_hand"])
            lines.append(f"{med} at {loc}: {row['on_hand']} units on hand, as recorded.")
        elif asked.kind == "forecast":
            values.append(row["forecast"])
            lines.append(f"{med} at {loc}: forecast {row['forecast']} units per day (80% interval {row['low']} to {row['high']}), method {row['method']}.")
        else:
            lines.append(f"{med} at {loc}: current data is {row['state']}. Checks: {row['checks']}.")
        sources += result["evidence"]
    if asked.operation in ("compare", "compare_locations") and values and not unknown_sites:
        first, other = asked.locations if across else asked.meds
        relation = "higher than" if values[0] > values[1] else "lower than" if values[0] < values[1] else "the same as"
        what = {"on_hand": "stock on hand", "pending_orders": "number of open orders", "forecast": "forecast"}[asked.kind]
        lines.append(f"The {what} at {asked.locations[0]} is {relation} that at {asked.locations[1]}." if across else f"The {what} for {first} is {relation} that for {other}.")
    note = {"forecast": " The served forecast is an estimate, not an observation.", "readiness": " This is the current data, not the evidence stored with a recommendation."}
    lines += dict.fromkeys(caveats)
    lines.append(f"Data as of {snap.as_of.date()}." + note.get(asked.kind, ""))
    return _answered(lines, sources)


def answer(asked: intent.Intent, toolbox: ToolBox, question: str, forecast: Forecast | None = None) -> dict[str, Any]:
    """{answer, claims, sources, tool_calls} for a complete supported question; `status: cannot_answer` with the reason where the data cannot support it."""
    made: list[str] = []

    def call(name: str, args: dict) -> dict:
        made.append(name)
        return toolbox.call(name, args)

    def refuse(reason: str) -> dict[str, Any]:
        return {"status": "cannot_answer", "answer": f"No figure is given: {reason}.", "claims": [], "sources": [], "tool_calls": made}

    snap = toolbox.snap
    named = set(asked.locations) | ({asked.location} if asked.location else set())
    known = (set(asked.meds) <= set(snap._catalog.index) and named <= set(snap.ds.locations.location_id)  # type: ignore[attr-defined]
             and set(asked.suppliers) <= set(snap.ds.suppliers.supplier_id))  # type: ignore[attr-defined]
    if not known:
        return refuse("the named item, location or supplier is not in the current data")
    try:                                     # whatever goes wrong, the user gets a refusal, never a failed request or a guess
        if from_guided(asked, question, forecast):
            return _guided(asked, toolbox, forecast)
        if asked.kind == "expiry" and any(snap.missing(asked.location or "", m) for m in asked.meds):      # the guided lookup withholds here, so this does too
            return refuse("there are no inventory or demand records for it")
        selected = _select(asked, call)
        if not selected:
            return refuse("the records do not hold that figure")
        verified = claims.verify({"status": "answered", "claims": selected}, toolbox, question)
        if not verified["ok"]:
            return refuse(verified["problems"][0]["reason"])
        if problems := intent.check(asked, verified["claims"], toolbox):
            return refuse(problems[0]["reason"])
        header = intent.context(asked, toolbox)
        if asked.kind == "expiry" and (short := [m for m in asked.meds if claims.lots_short_of_stock(snap, asked.location or "", m)]):
            verified["answer"] += f"\nSome stock of {', '.join(short)} has no lot record, so its figure may understate what will expire."
    except ToolError as e:
        return refuse(str(e))
    except PoolTimeout:                      # the service is busy, which is not a statement about the records
        raise
    except Exception:                        # noqa: BLE001
        logging.getLogger(__name__).warning("direct answer failed", exc_info=True)
        return refuse("the figure could not be computed from the current records")
    return {"status": "answered", "answer": f"{header}\n{verified['answer']}" if header else verified["answer"], "claims": verified["claims"],
            "sources": [c["source_id"] for c in verified["claims"]], "tool_calls": made}
