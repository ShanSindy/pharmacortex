"""Data readiness for a replenishment recommendation: are the inputs present, recent and consistent enough that the number deserves attention?

Report only: it never changes a recommendation and never blocks a person from deciding. Unknown is never treated as zero: a missing observation is `missing`, a
recorded zero is a zero. The limits (`ReadinessConfig`) are configurable assumptions with conservative defaults taken from the policy's own windows, not
universal pharmacy standards; the owner should set them. Synthetic fixtures only.

Check statuses: ok / warning (usable, weaker evidence) / blocking (the recommendation should not be relied on) / unknown (cannot be assessed). Overall state:
`ready`, `ready_with_warnings`, `not_ready`. Each check says how its finding affects reliability."""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pandas as pd

from .risk import Snapshot

READINESS_VERSION = 1
SNAPSHOT_VERSION = 1             # layout of the readiness snapshot stored with a recommendation
SNAPSHOT_KEY = "readiness"       # key inside Recommendation.rationale; no table or column was added for it
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReadinessConfig:
    max_inventory_age_days: int = 1        # newest inventory observation may be this many days before the as-of date (daily data: 1)
    min_history_days: int = 21             # observed demand days required in the trailing window (the policy averages 28; a default of 21 tolerates a few gaps)
    max_missing_fraction: float = 0.1      # share of days without a demand row in the window above which the history is incomplete
    min_lead_receipts: int = 3             # completed receipts needed for an observed supplier lead time (the policy's own minimum)
    max_censored_fraction: float = 0.2     # share of window days with stock-out censoring above which demand is likely understated
    overdue_order_days: int = 14           # an open order this many days past its expected date is treated as unreliable
    window_days: int = 28

    def validate(self) -> None:
        for name, v in vars(self).items():
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
                raise ValueError(f"{name} must be a finite non-negative number")
        if self.min_history_days > self.window_days or self.window_days < 1:
            raise ValueError("min_history_days must not exceed window_days")
        if not (0 <= self.max_missing_fraction <= 1 and 0 <= self.max_censored_fraction <= 1):
            raise ValueError("fractions must be between 0 and 1")


def _check(name: str, status: str, detail: str, effect: str) -> dict[str, str]:
    return {"check": name, "status": status, "detail": detail, "effect": effect}


def assess(snap: Snapshot, loc: str, med: str, config: ReadinessConfig | None = None) -> dict[str, Any]:
    cfg = config or ReadinessConfig()
    cfg.validate()
    as_of, checks = snap.as_of, []

    # inventory observation: present, recent, valid
    inv = snap._inv_hist[(snap._inv_hist.location_id == loc) & (snap._inv_hist.med_id == med)]
    if inv.empty:
        checks.append(_check("inventory_observation", "blocking", "no inventory observation on or before the as-of date",
                             "inventory position is unknown; it is not zero, so no quantity can be trusted"))
    else:
        last = inv.date.max(); age = int((as_of - last).days); oh = inv[inv.date == last].on_hand.iloc[0]
        if oh is None or pd.isna(oh) or oh < 0:
            checks.append(_check("inventory_observation", "blocking", f"invalid on-hand value {oh!r} on {last.date()}", "the inventory position is not usable"))
        elif age > cfg.max_inventory_age_days:
            checks.append(_check("inventory_observation", "blocking", f"latest observation is {age} days old (limit {cfg.max_inventory_age_days}, configurable)",
                                 "stock may have changed since; the quantity is built on a stale position"))
        else:
            checks.append(_check("inventory_observation", "ok", f"observed {last.date()} ({age} days before as-of)", "inventory position is current"))

    # demand history: present, long enough, complete, valid, uncensored
    s = snap._series.get((loc, med))
    if s is None or len(s) == 0:
        checks.append(_check("demand_history", "blocking", "no demand rows on or before the as-of date", "demand is unknown (not zero); no estimate or safety stock can be computed"))
    else:
        window = s[s.index > as_of - pd.Timedelta(days=cfg.window_days)]
        observed = int(len(window)); missing_days = cfg.window_days - observed
        if (window < 0).any() or window.isna().any():
            checks.append(_check("demand_history", "blocking", "negative or missing demand values in the window", "the demand estimate is not valid"))
        elif observed < cfg.min_history_days:
            checks.append(_check("demand_history", "blocking" if observed == 0 else "warning", f"{observed} observed demand days in the last {cfg.window_days} (minimum {cfg.min_history_days}, configurable); days without a record are not treated as zero demand",
                                 "the demand level and its variability rest on little data"))
        elif missing_days / cfg.window_days > cfg.max_missing_fraction:
            checks.append(_check("demand_history", "warning", f"{missing_days} of {cfg.window_days} days have no demand record (not treated as zero demand)", "the estimate averages only observed days"))
        else:
            zeros = int((window == 0).sum())
            checks.append(_check("demand_history", "ok", f"{observed} observed days, {zeros} recorded as zero demand (kept as zero: a recorded zero is not missing)", "demand estimate is supported"))
        # censoring: days with no stock cannot show true demand
        dem = snap._demand[(snap._demand.location_id == loc) & (snap._demand.med_id == med) & (snap._demand.date > as_of - pd.Timedelta(days=cfg.window_days))]
        zero_stock = inv[(inv.date > as_of - pd.Timedelta(days=cfg.window_days)) & (inv.on_hand == 0)]
        short = int((dem.dispensed < dem.demanded).sum()) if "dispensed" in dem else 0
        censored = max(len(zero_stock), short)
        if observed and censored / max(observed, 1) > cfg.max_censored_fraction:
            checks.append(_check("stockout_censoring", "warning", f"{censored} of {observed} window days had no stock or unmet demand (limit {cfg.max_censored_fraction:.0%}, configurable)",
                                 "observed demand understates true demand on those days; the estimate and the advised quantity are likely low"))
        elif censored:
            checks.append(_check("stockout_censoring", "ok", f"{censored} censored day(s) in the window, below the limit", "small effect on the demand estimate"))
        else:
            checks.append(_check("stockout_censoring", "ok", "no stock-out days in the window", "demand estimate is not censored"))

    # supplier lead time
    sup = snap._catalog.loc[med, "supplier_id"] if med in snap._catalog.index else None
    if sup is None:
        checks.append(_check("supplier_lead_time", "blocking", f"{med} is not in the catalog", "no supplier is known"))
    else:
        n = int(snap.lead_stats(sup)["n"])
        if n < cfg.min_lead_receipts:
            checks.append(_check("supplier_lead_time", "warning", f"{n} completed receipts for {sup} (minimum {cfg.min_lead_receipts}); the policy assumes 5 days",
                                 "the cover horizon rests on an assumed lead time"))
        else:
            checks.append(_check("supplier_lead_time", "ok", f"{n} completed receipts for {sup}", "observed lead time (p90) is used"))

    # outstanding orders
    po = snap._po[(snap._po.location_id == loc) & (snap._po.med_id == med) & snap._po.receipt_date.isna()]
    bad = po[(po.qty_ordered.isna()) | (po.qty_ordered < 0)]
    overdue = po[(as_of - po.expected_date).dt.days > cfg.overdue_order_days]
    if len(bad):
        checks.append(_check("outstanding_orders", "blocking", f"{len(bad)} open order(s) with a missing or negative quantity", "the inventory position cannot be computed reliably"))
    elif len(overdue):
        checks.append(_check("outstanding_orders", "warning", f"{len(overdue)} open order(s) more than {cfg.overdue_order_days} days past the expected date",
                             "the policy counts open orders as arriving; these may be lost or delayed, so the position may be overstated"))
    else:
        checks.append(_check("outstanding_orders", "ok", f"{len(po)} open order(s), none overdue", "pipeline is consistent"))

    # expiry information (lot snapshot)
    lots = snap._lots[(snap._lots.location_id == loc) & (snap._lots.med_id == med)]
    if pd.isna(snap._lot_date) or lots.empty:
        checks.append(_check("expiry_information", "warning", "no lot/expiry record for this item at the latest lot snapshot",
                             "expiry risk cannot be assessed; the shelf-life cap uses catalog shelf life only"))
    else:
        age = int((as_of - snap._lot_date).days)
        checks.append(_check("expiry_information", "ok" if age <= 7 else "warning", f"lot snapshot {snap._lot_date.date()} ({age} days before as-of)",
                             "expiry dates are current" if age <= 7 else "lots may have been used or added since the snapshot"))

    # forecast uncertainty: relative variability of the window (descriptive)
    if s is not None and len(s) >= 2:
        w = s.iloc[-cfg.window_days:]
        mean = float(w.mean())
        cv = float(w.std(ddof=1) / mean) if mean > 0 else None
        if cv is None:
            checks.append(_check("forecast_uncertainty", "unknown", "mean demand in the window is zero; relative variability is undefined", "intermittent or inactive item; a level estimate says little"))
        else:
            checks.append(_check("forecast_uncertainty", "ok" if cv <= 1.0 else "warning", f"coefficient of variation {cv:.2f} over the window",
                                 "demand is fairly stable" if cv <= 1.0 else "demand is highly variable; the safety stock covers only part of the uncertainty"))

    statuses = {c["status"] for c in checks}
    state = "not_ready" if "blocking" in statuses else "ready_with_warnings" if statuses & {"warning", "unknown"} else "ready"
    return {"version": READINESS_VERSION, "loc": loc, "med": med, "as_of": str(as_of.date()), "state": state, "checks": checks,
            "config": vars(cfg) | {}, "requires_human_review": True,
            "note": "Readiness is a report on the inputs; it does not change or approve the recommendation. Limits are configurable assumptions."}


# ---- evidence stored with a recommendation -------------------------------------------------------------------------------------------------------------------
# The snapshot is the assessment that was true when the recommendation was created. It is stored in the same row and commit as the recommendation, never recomputed
# for old rows, and it is report-only: it does not change the advised quantity, and a recommendation without a snapshot is "no evidence", never "ready".
_STATES = {"ready", "ready_with_warnings", "not_ready"}
_STATUSES = {"ok", "warning", "blocking", "unknown"}
_SNAPSHOT_ASSUMPTIONS = ["Readiness describes the inputs the recommendation was built from; it does not change or approve the advised quantity.",
                         "The limits used are configurable assumptions with conservative defaults, not pharmacy standards, and were fixed when the recommendation was created.",
                         "A warning means weaker evidence, not a clinical finding; a person decides."]


def _stamp(now: datetime | None) -> str:
    return (now or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds")


def not_assessed(reason: str, now: datetime | None = None) -> dict[str, Any]:
    return {"schema_version": SNAPSHOT_VERSION, "status": "not_assessed", "reason": reason, "assessed_at": _stamp(now), "report_only": True, "requires_human_review": True}


def snapshot(snap: Snapshot, loc: str, med: str, config: ReadinessConfig | None = None, now: datetime | None = None) -> dict[str, Any]:
    """The readiness assessment as stored with a recommendation. Uses `assess` unchanged; if the assessment itself fails, that is recorded as `not_assessed`
    (the failure is logged) so that creating the recommendation is not blocked and the gap is visible rather than silent."""
    try:
        r = assess(snap, loc, med, config)
    except Exception as exc:   # noqa: BLE001 - report-only evidence must not stop the recommendation; the failure is stored and logged
        log.exception("readiness assessment failed for %s/%s", loc, med)
        return not_assessed(f"the readiness assessment failed ({type(exc).__name__})", now)
    return {"schema_version": SNAPSHOT_VERSION, "status": "assessed", "state": r["state"], "assessed_at": _stamp(now), "as_of": r["as_of"],
            "readiness_version": r["version"], "checks": r["checks"], "limitations": [c for c in r["checks"] if c["status"] != "ok"],
            "thresholds": r["config"], "assumptions": list(_SNAPSHOT_ASSUMPTIONS), "report_only": True, "requires_human_review": True}


def read_snapshot(rationale: Any) -> dict[str, Any]:
    """Validated view of the stored snapshot for API output. Statuses: assessed, not_assessed, no_evidence (created before snapshots existed),
    unsupported_version, malformed. Nothing is recomputed from current data, so an old recommendation is never shown with today's readiness."""
    if not isinstance(rationale, dict) or SNAPSHOT_KEY not in rationale:
        return {"status": "no_evidence", "detail": "This recommendation was created before readiness evidence was stored. Its readiness is unknown; it is not assumed to be ready and has not been re-assessed."}
    s = rationale[SNAPSHOT_KEY]
    if not isinstance(s, dict):
        return {"status": "malformed", "detail": "The stored readiness evidence could not be read."}
    v = s.get("schema_version")
    if isinstance(v, bool) or v != SNAPSHOT_VERSION:
        return {"status": "unsupported_version", "schema_version": v if isinstance(v, (int, str)) and not isinstance(v, bool) else None,
                "detail": "The stored readiness evidence uses a layout this version cannot display."}
    if s.get("status") == "not_assessed":
        return {"status": "not_assessed", "schema_version": v, "reason": str(s.get("reason", ""))[:300], "assessed_at": s.get("assessed_at")}
    checks = s.get("checks")
    state = s.get("state")
    ok = (s.get("status") == "assessed" and isinstance(state, str) and state in _STATES and isinstance(checks, list) and checks
          and all(isinstance(c, dict) and isinstance(c.get("status"), str) and c.get("status") in _STATUSES and isinstance(c.get("check"), str) and isinstance(c.get("detail"), str) and isinstance(c.get("effect"), str) for c in checks))
    if not ok or not isinstance(checks, list):
        return {"status": "malformed", "detail": "The stored readiness evidence could not be read."}
    return {"status": "assessed", "schema_version": v, "state": s["state"], "assessed_at": s.get("assessed_at"), "as_of": s.get("as_of"), "readiness_version": s.get("readiness_version"),
            "checks": [{k: c[k] for k in ("check", "status", "detail", "effect")} for c in checks], "assumptions": [a for a in s["assumptions"] if isinstance(a, str)] if isinstance(s.get("assumptions"), list) else [],
            "thresholds": s.get("thresholds") if isinstance(s.get("thresholds"), dict) else {}, "report_only": True, "requires_human_review": True}
