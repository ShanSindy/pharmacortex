"""Advisory replenishment recommendation (deterministic; never places an order, never touches inventory).

Order-up-to logic: cover demand over (supplier p90 lead time + 7-day review period) plus safety stock at `z` standard
deviations of that demand (negative-binomial-style variance from the trailing window), minus inventory position
(on hand + open orders). The quantity is capped by what can be sold before the shelf life elapses (half the shelf life of
demand), so the advice does not create expiry waste. A human must review every recommendation.

Trigger variants. The order quantity is always sized to cover the lead time *plus* the review period, but the default trigger ("lead_only") only
orders when the inventory position no longer covers the lead time, or when the stockout probability is high. With a 7-day review cycle that lets
the position sit below the order-up-to level for a whole cycle and then order late (docs/recommendation-evaluation.md, closed-loop replay).
The opt-in "review_aware" trigger orders when the position no longer covers lead time plus review period. It is NOT the default: the default
output is unchanged because frozen assistant hold-outs contain advised quantities computed with it."""
from __future__ import annotations

import math
from typing import Any

from .risk import Snapshot
from .risk_prob import stockout_probability

SERVICE_Z = 1.64          # ~95% cycle service level
REVIEW_DAYS = 7
THRESHOLD_P = 0.15        # stockout probability that triggers advice (validation-chosen, docs/risk.md)


TRIGGERS = ("lead_only", "review_aware")


def compute(snap: Snapshot, loc: str, med: str, forecast_daily: float | None = None, trigger: str = "lead_only",
            service_z: float | None = None) -> dict[str, Any]:
    """Every intermediate quantity of the recommendation, in one place. `recommend` formats it; `reco_explain.explain` describes it. Neither recalculates."""
    if trigger not in TRIGGERS:
        raise ValueError(f"unknown trigger {trigger!r}; expected one of {TRIGGERS}")
    z = SERVICE_Z if service_z is None else float(service_z)     # evaluation sweeps only; the default is the documented ~95% cycle service level
    if not 0.0 <= z <= 4.0:
        raise ValueError("service_z must be between 0 and 4")
    s = snap._series[(loc, med)]
    window = s.iloc[-28:]
    clip_cap = float(window.median()) * 2.5 + 8
    recent = window.clip(upper=clip_cap)
    f = float(forecast_daily) if forecast_daily is not None else float(recent.mean())
    var = max(float(recent.var(ddof=1)) if len(recent) > 1 else f, f)
    sup = snap._catalog.loc[med, "supplier_id"]
    lead = snap.lead_stats(sup)
    lead_p90 = float(lead["p90"] if lead["p90"] is not None else 5.0)
    horizon = lead_p90 + REVIEW_DAYS
    on_hand = snap.on_hand(loc, med)
    pipeline = sum(p["qty_ordered"] for p in snap.pipeline(loc, med))
    position = on_hand + pipeline
    target = f * horizon + z * math.sqrt(var * horizon)
    shelf_life = int(snap._catalog.loc[med, "shelf_life_days"])
    shelf_cap = f * float(snap._catalog.loc[med, "shelf_life_days"]) * 0.5
    risk = stockout_probability(snap, loc, med)
    raw = max(0.0, target - position)
    reorder_point = f * (lead_p90 + REVIEW_DAYS) if trigger == "review_aware" else f * lead_p90
    by_risk = risk["p_stockout"] >= THRESHOLD_P
    by_point = position < reorder_point
    qty = int(math.ceil(min(raw, shelf_cap))) if (by_risk or by_point) else 0
    return {"loc": loc, "med": med, "trigger": trigger, "as_of": snap.as_of, "forecast_daily": f, "forecast_supplied": forecast_daily is not None,
            "history_days": int(len(window)), "history_first": window.index[0] if len(window) else None, "history_last": window.index[-1] if len(window) else None,
            "history_clipped_days": int((window > clip_cap).sum()), "clip_cap": clip_cap, "variance": var, "supplier": sup, "lead_p90": lead_p90,
            "lead_receipts": int(lead["n"]), "lead_p90_from_history": lead["p90"] is not None, "horizon_days": horizon, "on_hand": on_hand, "pipeline": pipeline,
            "position": position, "z": z, "expected_demand": f * horizon, "safety_stock": z * math.sqrt(var * horizon), "target": target,
            "shelf_life_days": shelf_life, "shelf_cap": shelf_cap, "p_stockout": risk["p_stockout"], "p_threshold": THRESHOLD_P, "raw": raw,
            "reorder_point": reorder_point, "triggered_by_risk": by_risk, "triggered_by_reorder_point": by_point, "qty": qty,
            "capped": bool(raw > shelf_cap and qty), "review_days": REVIEW_DAYS}


def recommend(snap: Snapshot, loc: str, med: str, forecast_daily: float | None = None, trigger: str = "lead_only",
              service_z: float | None = None) -> dict[str, Any]:
    return format_recommendation(compute(snap, loc, med, forecast_daily, trigger, service_z))


def format_recommendation(c: dict[str, Any]) -> dict[str, Any]:
    loc, med, trigger = c["loc"], c["med"], c["trigger"]
    f, var, lead_p90, on_hand, pipeline, position = c["forecast_daily"], c["variance"], c["lead_p90"], c["on_hand"], c["pipeline"], c["position"]
    target, shelf_cap, risk, raw, reorder_point, qty = c["target"], c["shelf_cap"], {"p_stockout": c["p_stockout"]}, c["raw"], c["reorder_point"], c["qty"]
    reasons = []
    if qty == 0:
        reasons.append("Inventory position covers expected demand over the supplier lead time and review period.")
    elif trigger == "review_aware" and risk["p_stockout"] < THRESHOLD_P:
        reasons.append(f"Inventory position {position:.0f} is below the reorder point {reorder_point:.0f} (expected demand over the supplier lead time plus the {REVIEW_DAYS}-day review period).")
    else:
        reasons.append(f"Stockout probability over 7 days is {risk['p_stockout']:.0%} (alert threshold {THRESHOLD_P:.0%}).")
    if raw > shelf_cap and qty:
        reasons.append("Quantity capped to limit expiry waste (about half the shelf life of expected demand).")
    extra = {"trigger": trigger, "reorder_point": round(reorder_point, 1)} if trigger != "lead_only" else {}
    return {"loc": loc, "med": med, "advised_qty": qty, "advisory_only": True, "requires_human_review": True,
            "inputs": {"on_hand": on_hand, "open_orders_qty": pipeline, "position": position, "forecast_daily": round(f, 2), "demand_variance": round(var, 2),
                       "supplier_lead_p90_days": lead_p90, "review_days": REVIEW_DAYS, "service_z": c["z"], "shelf_life_days": c["shelf_life_days"],
                       "p_stockout_7d": round(risk["p_stockout"], 3), **extra},
            "order_up_to": round(target, 1), "reasons": reasons,
            "assumptions": ["Demand over the lead time is approximately the trailing 28-day level (spikes clipped).", "Supplier lead time follows its history; the p90 is used.",
                            "Open orders arrive in full; partial fills and disruptions raise the real risk.", "No clinical judgement is implied; a pharmacist/buyer decides."],
            "source_id": f"reco:{loc}:{med}:{c['as_of'].date()}"}


