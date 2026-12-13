"""Advisory replenishment recommendation (deterministic; never places an order, never touches inventory).

Order-up-to logic: cover demand over (supplier p90 lead time + 7-day review period) plus safety stock at `z` standard
deviations of that demand (negative-binomial-style variance from the trailing window), minus inventory position
(on hand + open orders). The quantity is capped by what can be sold before the shelf life elapses (half the shelf life of
demand), so the advice does not create expiry waste. A human must review every recommendation."""
from __future__ import annotations

import math
from typing import Any

from .risk import Snapshot
from .risk_prob import stockout_probability

SERVICE_Z = 1.64          # ~95% cycle service level
REVIEW_DAYS = 7
THRESHOLD_P = 0.15        # stockout probability that triggers advice (validation-chosen, docs/risk.md)


def recommend(snap: Snapshot, loc: str, med: str, forecast_daily: float | None = None) -> dict[str, Any]:
    s = snap._series[(loc, med)]
    recent = s.iloc[-28:].clip(upper=float(s.iloc[-28:].median()) * 2.5 + 8)
    f = float(forecast_daily) if forecast_daily is not None else float(recent.mean())
    var = max(float(recent.var(ddof=1)) if len(recent) > 1 else f, f)
    sup = snap._catalog.loc[med, "supplier_id"]
    lead = snap.lead_stats(sup)
    lead_p90 = float(lead["p90"] if lead["p90"] is not None else 5.0)
    horizon = lead_p90 + REVIEW_DAYS
    on_hand = snap.on_hand(loc, med)
    pipeline = sum(p["qty_ordered"] for p in snap.pipeline(loc, med))
    position = on_hand + pipeline
    target = f * horizon + SERVICE_Z * math.sqrt(var * horizon)
    shelf_cap = f * float(snap._catalog.loc[med, "shelf_life_days"]) * 0.5
    risk = stockout_probability(snap, loc, med)
    raw = max(0.0, target - position)
    qty = int(math.ceil(min(raw, shelf_cap))) if (risk["p_stockout"] >= THRESHOLD_P or position < f * lead_p90) else 0
    reasons = []
    if qty == 0:
        reasons.append("Inventory position covers expected demand over the supplier lead time and review period.")
    else:
        reasons.append(f"Stockout probability over 7 days is {risk['p_stockout']:.0%} (alert threshold {THRESHOLD_P:.0%}).")
    if raw > shelf_cap and qty:
        reasons.append("Quantity capped to limit expiry waste (about half the shelf life of expected demand).")
    return {"loc": loc, "med": med, "advised_qty": qty, "advisory_only": True, "requires_human_review": True,
            "inputs": {"on_hand": on_hand, "open_orders_qty": pipeline, "position": position, "forecast_daily": round(f, 2), "demand_variance": round(var, 2),
                       "supplier_lead_p90_days": lead_p90, "review_days": REVIEW_DAYS, "service_z": SERVICE_Z, "shelf_life_days": int(snap._catalog.loc[med, "shelf_life_days"]),
                       "p_stockout_7d": round(risk["p_stockout"], 3)},
            "order_up_to": round(target, 1), "reasons": reasons,
            "assumptions": ["Demand over the lead time is approximately the trailing 28-day level (spikes clipped).", "Supplier lead time follows its history; the p90 is used.",
                            "Open orders arrive in full; partial fills and disruptions raise the real risk.", "No clinical judgement is implied; a pharmacist/buyer decides."],
            "source_id": f"reco:{loc}:{med}:{snap.as_of.date()}"}


