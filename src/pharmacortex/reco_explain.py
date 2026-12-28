"""Structured, deterministic explanation of a replenishment recommendation.

The explanation is built from the same intermediate values `recommend.compute` produced for the advised quantity (nothing is recalculated and no language
model is involved), so it cannot drift from the recommendation. It separates observed facts, derived calculations, assumptions, the recommendation and its
limitations, lists missing information, and always states that a person must review it. It contains no clinical advice and never places an order."""
from __future__ import annotations

from typing import Any

from . import recommend as R
from .risk import Snapshot

EXPLANATION_VERSION = 1
MIN_HISTORY_DAYS = 28            # the trailing window the policy uses; fewer observed days is reported as missing information, not as zero demand

POLICY_LABELS = {
    "lead_only": {"name": "default (lead-time trigger)", "experimental": False},
    "review_aware": {"name": "review-aware trigger", "experimental": True},
}


def _fact(name: str, value: Any, unit: str, source: str) -> dict[str, Any]:
    return {"name": name, "value": value, "unit": unit, "source": source}


def _num(x: float, nd: int = 2) -> float:
    return round(float(x), nd)


def explain_calc(c: dict[str, Any]) -> dict[str, Any]:
    """Explain one `recommend.compute` result."""
    trig = c["trigger"]
    policy = {**POLICY_LABELS[trig], "trigger": trig,
              "note": "Experimental policy, evaluated only on synthetic data; it is not the active policy." if POLICY_LABELS[trig]["experimental"] else "Active default policy."}
    missing = []
    if c["history_days"] < MIN_HISTORY_DAYS:
        missing.append({"input": "demand history", "detail": f"{c['history_days']} observed days; the policy's trailing window is {MIN_HISTORY_DAYS} days",
                        "effect": "the demand estimate and its variability are less reliable; treat the quantity as weaker evidence"})
    if c["history_first"] is not None and c["history_last"] is not None:
        span = int((c["history_last"] - c["history_first"]).days) + 1
        if span > c["history_days"] and c["history_days"] >= MIN_HISTORY_DAYS:
            missing.append({"input": "demand history", "detail": f"the {c['history_days']} most recent recorded days span {span} calendar days; {span - c['history_days']} days have no record (not treated as zero demand)",
                            "effect": "the demand estimate averages recorded days only and reaches further back in time than the policy's trailing window"})
    if not c["lead_p90_from_history"]:
        missing.append({"input": "supplier lead time", "detail": f"{c['lead_receipts']} completed receipts for {c['supplier']} (at least 3 needed); {c['lead_p90']:.0f} days assumed",
                        "effect": "the cover horizon rests on an assumed lead time, not on observed supplier behaviour"})
    if c["forecast_supplied"]:
        missing.append({"input": "demand estimate", "detail": "a forecast was supplied by the caller instead of the trailing average", "effect": "the quantity depends on that forecast"})
    facts = [
        _fact("inventory_on_hand", c["on_hand"], "units", "latest inventory observation"),
        _fact("open_orders_quantity", c["pipeline"], "units", "purchase orders without a receipt date"),
        _fact("demand_history_days_used", c["history_days"], "days", f"trailing window ending {str(c['history_last'])[:10]}" if c["history_last"] is not None else "none"),
        _fact("demand_days_clipped", c["history_clipped_days"], "days", f"spikes above {c['clip_cap']:.1f} units/day limited before averaging"),
        _fact("supplier_lead_time_p90", c["lead_p90"], "days", f"{c['lead_receipts']} completed receipts" if c["lead_p90_from_history"] else "assumed (too few receipts)"),
        _fact("review_interval", c["review_days"], "days", "policy constant"),
        _fact("shelf_life", c["shelf_life_days"], "days", "catalog"),
        _fact("stockout_probability_7d", _num(c["p_stockout"], 3), "probability", "risk model"),
    ]
    derived = [
        _fact("demand_estimate", _num(c["forecast_daily"]), "units/day", "mean of the clipped trailing window"),
        _fact("demand_variance", _num(c["variance"]), "units^2/day", "sample variance of the clipped window, at least the mean"),
        _fact("inventory_position", c["position"], "units", "on hand + open orders"),
        _fact("cover_horizon", _num(c["horizon_days"]), "days", "supplier lead-time p90 + review interval"),
        _fact("expected_demand_over_horizon", _num(c["expected_demand"]), "units", "demand estimate x cover horizon"),
        _fact("safety_stock", _num(c["safety_stock"]), "units", f"z={c['z']} x sqrt(variance x cover horizon)"),
        _fact("target_inventory", _num(c["target"]), "units", "expected demand + safety stock"),
        _fact("reorder_point", _num(c["reorder_point"]), "units", "demand estimate x (lead time)" if trig == "lead_only" else "demand estimate x (lead time + review interval)"),
        _fact("shelf_life_cap", _num(c["shelf_cap"]), "units", "demand estimate x half the shelf life (limits expiry waste)"),
    ]
    if c["qty"] == 0:
        why = "No order: the inventory position covers the reorder point and the stockout probability is below the alert threshold."
        trigger_reason = "none"
    elif c["triggered_by_risk"]:
        why = f"Order advised: stockout probability {c['p_stockout']:.0%} is at or above the {c['p_threshold']:.0%} alert threshold."
        trigger_reason = "stockout_probability"
    else:
        why = f"Order advised: inventory position {c['position']:.0f} is below the reorder point {c['reorder_point']:.0f}."
        trigger_reason = "reorder_point"
    steps = [{"step": "target_inventory", "value": _num(c["target"])}, {"step": "minus_inventory_position", "value": c["position"]},
             {"step": "shortfall", "value": _num(c["raw"]), "rule": "not below zero"}]
    if c["qty"]:
        steps += [{"step": "shelf_life_cap", "value": _num(c["shelf_cap"]), "applied": c["capped"]},
                  {"step": "rounded_up_to_whole_units", "value": c["qty"], "rule": "ceiling of min(shortfall, cap)"}]
    return {
        "version": EXPLANATION_VERSION, "policy": policy, "observed_facts": facts, "derived_calculations": derived,
        "assumptions": ["Demand over the lead time is about the trailing 28-day level, with spikes limited.", "Supplier lead time follows its history; the 90th percentile is used.",
                        "Open orders arrive in full and on the expected date; partial fills and disruptions raise the real risk.", f"A service factor z={c['z']} sets the safety stock."],
        "recommendation": {"advised_quantity": c["qty"], "unit": "units", "action": "order" if c["qty"] else "no_order", "trigger": trigger_reason, "why": why,
                           "quantity_steps": steps, "requires_human_review": True, "advisory_only": True},
        "missing_information": missing,
        "uncertainty": {"p_stockout_7d": _num(c["p_stockout"], 3), "demand_variance": _num(c["variance"]),
                        "note": "Safety stock covers demand variability only; it does not cover supplier failure, demand shifts or data errors."},
        "limitations": ["Advisory only: this system never places an order or changes inventory; a pharmacist or buyer decides.",
                        "No clinical judgement is implied and no medication-specific clinical advice is given.",
                        "Computed on synthetic data in this project; no claim about real pharmacy performance."],
    }


def explain_unavailable(loc: str, med: str, reason: str) -> dict[str, Any]:
    """Explanation when no recommendation can be computed (for example, no demand history): missing data is never treated as zero demand."""
    return {"version": EXPLANATION_VERSION, "policy": None, "observed_facts": [], "derived_calculations": [], "assumptions": [],
            "recommendation": {"advised_quantity": None, "unit": "units", "action": "no_recommendation", "trigger": "unavailable", "why": reason, "quantity_steps": [],
                               "requires_human_review": True, "advisory_only": True},
            "missing_information": [{"input": "demand history", "detail": reason, "effect": "no quantity is advised; this is not the same as advising zero"}],
            "uncertainty": {}, "limitations": ["A person must decide without a system estimate."]}


def explain(snap: Snapshot, loc: str, med: str, trigger: str = "lead_only") -> dict[str, Any]:
    """Recommendation and its explanation from one calculation."""
    if (loc, med) not in snap._series or len(snap._series[(loc, med)]) == 0:
        return {"recommendation": None, "explanation": explain_unavailable(loc, med, f"no demand history for {loc}/{med} before {snap.as_of.date()}")}
    c = R.compute(snap, loc, med, trigger=trigger)
    return {"recommendation": R.format_recommendation(c), "explanation": explain_calc(c)}
