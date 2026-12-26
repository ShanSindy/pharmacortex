"""Application services. The analytical dataset is loaded from PostgreSQL and cached per process (refreshed after imports)."""
from __future__ import annotations

import threading
from collections import Counter
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import claims, insights, monitoring
from .. import forecast as fc
from ..forecast_eval import forecast_with
from ..lifecycle import FALLBACK, load_config
from ..reco_explain import explain
from ..reco_readiness import SNAPSHOT_KEY, assess, read_snapshot
from ..reco_readiness import snapshot as readiness_snapshot
from ..risk import Snapshot
from ..risk_prob import stockout_probability
from ..synth import Dataset
from . import models as m
from . import repo

DEFAULT_ROUTER = {"schema": "pharmacortex.router/v1", "horizon_days": 7, "routes": {}, "fallback": {"method": FALLBACK, "z_lo": -1.3, "z_hi": 1.3}, "fingerprint": "builtin-fallback"}
P_THRESHOLD = 0.15


class Analytics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.ds: Dataset | None = None
        self.as_of: pd.Timestamp | None = None
        self._snap: Snapshot | None = None
        self._W: pd.DataFrame | None = None
        self.signature: tuple | None = None

    def refresh(self, session: Session) -> None:
        with self._lock:
            self._load(session)

    def load_if_empty(self, session: Session) -> None:
        """For the first requests of a process: whoever arrives while the data is loading waits and then uses it, instead of loading it again and discarding
        what has been computed from it. A request that loads ends its read transaction. One that only waits is not touched, so callers must not have read anything first."""
        with self._lock:
            if not self.ready():
                self._load(session)
                session.commit()

    def _load(self, session: Session) -> None:
        signature = repo.data_signature(session)          # read before loading: a change made while loading then shows as stale, not as current
        ds = repo.load_dataset(session)
        as_of = pd.Timestamp(ds.inventory.date.max()) if len(ds.inventory) else None
        snap = Snapshot(ds, as_of) if as_of is not None else None
        W = fc.wide_demand(ds.demand) if len(ds.demand) else None
        self.ds, self.as_of, self._W = ds, as_of, W
        self._snap = snap                                 # last: `ready` is true only once everything it vouches for is there
        self.signature = signature                        # published after the snapshot, so it never vouches for an older one

    def stockout_prob(self, loc: str, med: str) -> dict[str, Any]:
        """Memoised per snapshot inside `stockout_probability` (the simulation is seeded, so the result only changes when the data is refreshed, which builds a new snapshot)."""
        return stockout_probability(self.snap, loc, med)

    def ready(self) -> bool:
        return self.ds is not None and self._snap is not None

    @property
    def snap(self) -> Snapshot:
        assert self._snap is not None
        return self._snap

    @property
    def W(self) -> pd.DataFrame:
        assert self._W is not None
        return self._W


STATE = Analytics()


def active_router(session: Session) -> tuple[dict[str, Any], int | None]:
    mv = session.scalar(select(m.ModelVersion).where(m.ModelVersion.name == "forecast_router", m.ModelVersion.status == "active"))
    found = None if mv is None else (mv.config, mv.id)
    session.commit()          # the configuration is read: the caller computes without a connection
    if found is None:
        return DEFAULT_ROUTER, None
    import json
    return load_config(json.dumps(found[0])), found[1]


def forecast(session: Session, loc: str, med: str, history_days: int = 90) -> dict[str, Any]:
    cfg, model_id = active_router(session)
    ds = STATE.ds
    assert ds is not None
    W = STATE.W if len(ds.demand) else pd.DataFrame(index=pd.DatetimeIndex([STATE.snap.as_of]))
    key = (loc, med)
    if key not in W.columns:
        if loc not in set(ds.locations.location_id) or med not in set(ds.catalog.med_id):
            raise KeyError("unknown series")
        W = pd.DataFrame(np.nan, index=W.index, columns=pd.MultiIndex.from_tuples([key]))      # a real item with no demand records at all
    cls = str(ds.catalog.set_index("med_id").loc[med, "class"])
    route = cfg["routes"].get(cls, cfg["fallback"])
    h = int(cfg["horizon_days"])
    gap = claims.demand_gap(STATE.snap, loc, med)
    p = None
    if not gap:
        value = float(forecast_with(route["method"], W[[key]], h).iloc[-1, 0])
        if np.isfinite(value):
            p = max(value, 0.0)
        else:
            gap = ("not_assessed", "the forecasting method returned no result for this series")
    interval = None
    if p is not None:
        sd = np.sqrt(max(p, 0.5))
        interval = [round(max(p + route["z_lo"] * sd, 0.0), 2), round(p + route["z_hi"] * sd, 2)]
    hist = W[key].iloc[-history_days:]
    return {"location_id": loc, "med_id": med, "category": cls, "as_of": str(W.index[-1].date()), "horizon_days": h, "unit": "units per day (mean over horizon)",
            "computed": p is not None, "state": gap[0] if gap else "assessed", "reason": gap[1] if gap else None,
            "forecast": None if p is None else round(p, 2), "interval_80": interval, "method": route["method"], "model_version_id": model_id,
            "model_fingerprint": cfg["fingerprint"], "history": [{"date": str(d.date()), "units": None if pd.isna(v) else int(v)} for d, v in hist.items()],
            "limitations": ["Intervals are empirical: residual quantiles from all history before the evaluation window (fixed, uncalibrated bounds for the built-in fallback); coverage differs by category.", "Synthetic data: not evidence of real-world accuracy."],
            "source_id": f"forecast:{loc}:{med}:{W.index[-1].date()}"}


def unavailable_series(location: str | None = None) -> list[dict[str, Any]]:
    """Series that the lists cannot cover, with the records each one lacks. Their absence from a list says nothing about their risk."""
    snap = STATE.snap
    return [{"location_id": loc, "med_id": med, "missing": gone} for loc in snap.ds.locations.location_id  # type: ignore[attr-defined]
            if not location or loc == location for med in snap._catalog.index if (gone := snap.missing(loc, med))]


def current_stockout_estimate(loc: str, med: str) -> dict[str, Any]:
    """7-day stockout estimate from the loaded snapshot, with the readiness state of the data behind it. No figure is given when the readiness
    assessment says the inputs do not support one, or when it cannot be computed."""
    try:
        report = assess(STATE.snap, loc, med)
        state = report["state"]
        # The calculation uses the last 28 demand records, not days, so with too little or patchy recent demand it would silently rest on older data.
        if state != "not_ready" and any(c["check"] == "demand_history" and c["status"] != "ok" for c in report["checks"]):
            state = "incomplete_demand"
        p = None
        if state not in ("not_ready", "incomplete_demand"):
            result = STATE.stockout_prob(loc, med)
            if result.get("n_sims") == 0:               # zero recent demand: the calculation returns 0 without simulating anything
                state = "no_recent_demand"
            else:
                p = round(float(result["p_stockout"]), 3)
    except (KeyError, IndexError, ValueError):
        return {"p": None, "evidence": "unavailable"}
    return {"p": p, "evidence": state}


def forecast_monitoring(session: Session) -> dict[str, Any]:
    """Past windows of the served forecasts against recorded demand, for the active configuration. Report only: reads, computes, writes nothing."""
    cfg, model_id = active_router(session)
    ds = STATE.ds
    assert ds is not None
    if not len(ds.demand):         # nothing to compare a forecast with: say so instead of failing
        return {"as_of": str(STATE.snap.as_of.date()), "model": {"model_version_id": model_id, "fingerprint": cfg["fingerprint"]}, "reference_method": "ma28", "window_days": 28,
                "windows": [], "demand_level": {"series_compared": 0, "ratio_quartiles": None, "meaning": ""}, "limitations": [], "by_class": {}, "series": None,
                "note": "No demand records are loaded, so no forecast can be compared with recorded demand."}
    W = STATE.W
    classes = ds.catalog.set_index("med_id")["class"].astype(str).to_dict()
    return {"as_of": str((STATE.as_of if STATE.as_of is not None else W.index[-1]).date()), "model": {"model_version_id": model_id, "fingerprint": cfg["fingerprint"]}, **monitoring.forecast_report(W, classes, cfg, series=[(loc, med) for loc in ds.locations.location_id for med in ds.catalog.med_id], as_of=STATE.as_of)}


_gaps: tuple[Any, dict[str, dict[tuple[str, str], dict[str, Any]]]] = (None, {})     # per loaded snapshot; a refresh replaces the snapshot
_gap_lock = threading.Lock()
# The first computation over every series takes seconds of CPU. It runs once at a time: requests arriving meanwhile wait and then find its cached parts done,
# instead of each repeating it and slowing all of them. A computation that fails caches nothing, and each waiter then tries for itself. Nothing may touch the database while holding this lock (a caller may be waiting with a connection).
_compute_lock = threading.RLock()


def _gaps_of(kind: str, snap: Snapshot | None = None) -> dict[tuple[str, str], dict[str, Any]]:
    """Every series a list cannot give a figure for, with the state and reason."""
    global _gaps
    snap = snap or STATE.snap
    with _gap_lock:
        if _gaps[0] is not snap:
            _gaps = (snap, {})
        cache = _gaps[1]                      # held locally, so a newer snapshot's cache is never written with these results
    with _compute_lock:
        if kind not in cache:
            rule = {"stockout": claims.stockout_gap, "expiry": claims.expiry_gap, "anomaly": claims.anomaly_gap}[kind]
            found: dict[tuple[str, str], dict[str, Any]] = {}
            for loc in snap.ds.locations.location_id:  # type: ignore[attr-defined, union-attr]
                for med in snap._catalog.index:
                    gap = rule(snap, loc, med)
                    estimate = None
                    if kind == "stockout" and not snap.missing(loc, med):
                        estimate = STATE.stockout_prob(loc, med)
                        if not gap and estimate.get("n_sims") == 0:
                            gap = ("not_applicable", "no recent demand, so no probability is estimated")
                    if not gap:
                        continue
                    entry: dict[str, Any] = {"location_id": loc, "med_id": med, "state": gap[0], "reason": gap[1]}
                    # No figure is shown, but an item whose raw calculation crosses the alert line should not slip out of view.
                    if estimate is not None:
                        entry["check_first"] = bool(estimate["p_stockout"] >= P_THRESHOLD)
                    elif kind == "expiry" and not snap.missing(loc, med, ("demand",)):
                        entry["check_first"] = bool(snap.expiry_risk(loc, med)["at_risk"])
                    found[(loc, med)] = entry
            cache[kind] = found
    return cache[kind]


def unassessed(kind: str, location: str | None = None) -> list[dict[str, Any]]:
    return [entry for (loc, _), entry in _gaps_of(kind).items() if not location or loc == location]


def series_count(location: str | None = None) -> int:
    snap = STATE.snap
    return (1 if location else len(snap.ds.locations)) * len(snap._catalog)  # type: ignore[attr-defined]


def ranked_count(kind: str, location: str | None = None) -> int:
    return series_count(location) - len(unassessed(kind, location))


def known_location(location: str) -> bool:
    return location in set(STATE.snap.ds.locations.location_id)  # type: ignore[attr-defined]


def stockout_risks(location: str | None = None, min_p: float = 0.0, limit: int = 100) -> list[dict[str, Any]]:
    snap = STATE.snap
    gaps = _gaps_of("stockout", snap)
    out = []
    for loc in snap.ds.locations.location_id:  # type: ignore[attr-defined]
        if location and loc != location:
            continue
        for med in snap._catalog.index:
            if (loc, med) in gaps:
                continue
            r = STATE.stockout_prob(loc, med)
            if r["p_stockout"] >= min_p:
                out.append({"location_id": loc, "med_id": med, "p_stockout_7d": round(r["p_stockout"], 3), "on_hand": r["on_hand"], "forecast_daily": r["forecast_daily"],
                            "pending_orders": r["pending_orders"], "alert": r["p_stockout"] >= P_THRESHOLD, "source_id": r["source_id"]})
    out.sort(key=lambda x: -x["p_stockout_7d"])
    return out[:limit]


def expiry_risks(location: str | None = None) -> list[dict[str, Any]]:
    snap = STATE.snap
    gaps = _gaps_of("expiry", snap)
    out = []
    with _compute_lock:
        for loc in snap.ds.locations.location_id:  # type: ignore[attr-defined]
            if location and loc != location:
                continue
            for med in snap._catalog.index:
                if (loc, med) in gaps:
                    continue
                r = snap.expiry_risk(loc, med)
                if r["at_risk"]:
                    out.append({**r, "partial": claims.lots_short_of_stock(snap, loc, med)})
    out.sort(key=lambda x: -x["expiring_units_30d"])
    return out


def anomalies(location: str | None = None) -> list[dict[str, Any]]:
    snap = STATE.snap
    gaps = _gaps_of("anomaly", snap)
    out = []
    for loc in snap.ds.locations.location_id:  # type: ignore[attr-defined]
        if location and loc != location:
            continue
        for med in snap._catalog.index:
            if (loc, med) in gaps:
                continue
            ev = claims.recent_anomalies(snap, loc, med)
            if ev:
                recorded = int((snap._series[(loc, med)].index > snap.as_of - pd.Timedelta(days=claims.ANOMALY_LOOKBACK)).sum())
                out.append({"location_id": loc, "med_id": med, "events": ev, "partial": recorded < claims.ANOMALY_LOOKBACK - 1,   # other anomalies may be unrecorded
                            "source_id": f"anomaly:{loc}:{med}:{snap.as_of.date()}"})
    return out


QUEUE_SCAN_LIMIT = 2000
QUEUE_BUCKETS = ("ready", "ready_with_warnings", "not_ready", "not_assessed", "no_evidence", "unreadable")


def review_queue(session: Session) -> dict[str, Any]:
    """Pending recommendations grouped by the readiness evidence stored with them. Reads only what was stored: nothing is re-assessed, and a recommendation without
    usable evidence is counted as such, never as ready."""
    rows = session.scalars(select(m.Recommendation.rationale).where(m.Recommendation.status == "pending").order_by(m.Recommendation.id.desc()).limit(QUEUE_SCAN_LIMIT + 1)).all()
    shown = rows[:QUEUE_SCAN_LIMIT]
    counts: Counter[str] = Counter()
    for r in shown:
        v = read_snapshot(r)
        counts["ready" if v["status"] == "assessed" and v["state"] == "ready" else v["state"] if v["status"] == "assessed" else
               "not_assessed" if v["status"] == "not_assessed" else "no_evidence" if v["status"] == "no_evidence" else "unreadable"] += 1
    return {"pending": len(shown), "truncated": len(rows) > QUEUE_SCAN_LIMIT, "by_readiness": {k: counts.get(k, 0) for k in QUEUE_BUCKETS}}


def outstanding_orders() -> dict[str, Any]:
    """Purchase orders without a receipt date as of the data date (units on order are counted once; overdue means past the expected date)."""
    snap = STATE.snap
    po = snap._po[snap._po.receipt_date.isna()]
    valid = po[po.qty_ordered.notna() & (po.qty_ordered >= 0)]
    return {"open_orders": int(len(po)), "open_units": int(valid.qty_ordered.sum()), "overdue_orders": int((po.expected_date < snap.as_of).sum()), "invalid_quantity_orders": int(len(po) - len(valid))}


WASTE_DAYS, SUPPLIER_DAYS = 30, 90     # the periods the overview reports; the guided lookups offer others


_records: tuple[tuple, dict[str, Any]] = ((), {})


def record_attention(snap: Snapshot | None = None) -> dict[str, Any]:
    """`_record_attention` computed once per loaded snapshot (it takes over a second, and the overview is read often). Computed again if a refresh publishes a new
    snapshot or a frame it reads is replaced."""
    global _records
    snap, held = snap or STATE.snap, _records                 # the caller's snapshot, so one response never mixes two
    read = (snap, snap.ds, snap.ds.waste,  # type: ignore[attr-defined]
            snap._inv, snap._inv_hist, snap._demand, snap._lots, snap._po, snap._catalog, snap._lot_date, snap.as_of)
    if len(held[0]) != len(read) or any(a is not b for a, b in zip(held[0], read, strict=True)):
        held = _records = (read, _record_attention(snap))
    return held[1]


def _record_attention(snap: Snapshot) -> dict[str, Any]:
    """How current and complete the records are, what was wasted and how suppliers delivered, for the overview. Counts and recorded figures only: no threshold, score or
    ranking. Every figure comes from the guided lookups or their evidence gates, so the overview cannot disagree with them."""
    meds = sorted(snap._catalog.index)
    rows = []
    notes: list[str] = []                                  # what the lookups say about these figures, such as records starting inside the window
    for loc in sorted(snap.ds.locations.location_id):  # type: ignore[attr-defined]
        gaps = insights.query(snap, "completeness", location_id=loc)["completeness"]["unassessed"]
        wasted = insights.query(snap, "waste", location_id=loc, days=WASTE_DAYS)
        waste = wasted["tables"][0]["rows"]
        notes += wasted["limitations"]
        stocked = [med for med in meds if not snap.missing(loc, med, ("inventory",))]        # coverage cannot be checked without a stock figure
        rows.append({"location_id": loc, "with_record_gaps": gaps, "lots_checked": len(stocked),
                     "stock_without_lot_record": sum(1 for med in stocked if claims.lots_short_of_stock(snap, loc, med)),
                     "waste_units": sum(r["units"] for r in waste), "waste_cost": round(sum(r["cost"] for r in waste), 2)})
    supplied = insights.query(snap, "supplier", days=SUPPLIER_DAYS)
    day = lambda value: None if pd.isna(value) else str(value.date())  # noqa: E731
    return {"medications": len(meds), "window_days": {"waste": WASTE_DAYS, "supplier": SUPPLIER_DAYS}, "locations": rows,
            "dates": {"inventory": day(snap.as_of), "latest_demand": day(snap._demand.date.max()), "lot_snapshot": day(snap._lot_date), "latest_order": day(snap._po.order_date.max())},
            "suppliers": supplied["tables"][0]["rows"], "notes": list(dict.fromkeys([*notes, *supplied["limitations"]]))}


def recommendation_rows(session: Session, location: str | None) -> list[dict[str, Any]]:
    """The newest recommendations of one location as plain rows, without review notes or reviewer names (the review queue holds those)."""
    stmt = select(m.Recommendation).where(m.Recommendation.location_id == location).order_by(m.Recommendation.id.desc()).limit(insights.ROW_LIMIT)
    out = []
    for r in session.scalars(stmt):
        v = read_snapshot(r.rationale)
        out.append({"id": r.id, "location_id": r.location_id, "med_id": r.med_id, "as_of": str(r.as_of), "advised_qty": r.advised_qty, "status": r.status,
                    "readiness": str(v.get("state") if v.get("status") == "assessed" else v.get("status")).replace("_", " ")})
    return out


def overview(session: Session) -> dict[str, Any]:
    snap = STATE.snap
    so = stockout_risks(min_p=P_THRESHOLD)
    ex = expiry_risks()
    an = anomalies()
    with _compute_lock:
        records = record_attention(snap)
    queue = review_queue(session)        # the only database read, after the computation, so no connection is held during it
    return {"as_of": str(snap.as_of.date()), "medications": int(len(snap._catalog)), "locations": int(len(snap.ds.locations)),  # type: ignore[attr-defined]
            "stockout_alerts": len(so), "expiry_alerts": len(ex), "anomaly_series": len(an), "unavailable_series": len(unavailable_series()), "series": series_count(),
            "stockout_assessed": series_count() - len(unassessed("stockout")), "expiry_assessed": series_count() - len(unassessed("expiry")),
            "stockout_check_first": sum(1 for u in unassessed("stockout") if u.get("check_first")),
            "expiry_check_first": sum(1 for u in unassessed("expiry") if u.get("check_first")), "expiry_partial": sum(1 for e in ex if e["partial"]),
            "anomaly_assessed": ranked_count("anomaly"), "expiring_units_30d": int(sum(e["expiring_units_30d"] for e in ex)),
            "top_stockout": so[:5], "top_expiry": ex[:5], "stockout_alert_threshold": P_THRESHOLD, "review_queue": queue, "outstanding_orders": outstanding_orders(), "records": records,
            "note": "Synthetic data. Probabilities are model estimates; all recommendations are advisory."}


def readiness_evidence(session: Session) -> dict[tuple[str, str], dict[str, Any]]:
    """Stored readiness view of the LATEST recommendation of every (location, medication), read once (one row per series, so the size is bounded by the catalog,
    not by how many recommendations were generated). The view is validated by `read_snapshot`; nothing is recomputed."""
    latest = select(func.max(m.Recommendation.id)).group_by(m.Recommendation.location_id, m.Recommendation.med_id).scalar_subquery()
    try:
        return {(r.location_id, r.med_id): {"recommendation_id": r.id, "as_of": str(r.as_of), "status": r.status, "readiness": read_snapshot(r.rationale)}
                for r in session.scalars(select(m.Recommendation).where(m.Recommendation.id.in_(latest)))}
    finally:
        session.rollback()    # a read only, failed or not: whoever asked may go on to work for seconds (a model answer), without a connection


def review_times(session: Session, recs: list[m.Recommendation]) -> dict[int, str]:
    """When each decided recommendation was reviewed, taken from the audit row written in the same transaction as the decision (there is no review-time column).
    The time is the audit row's server timestamp, i.e. when the review transaction began (PostgreSQL now()); it is not a guaranteed commit order, and a review that waited on the row lock is stamped with its start, not its commit. One query for the whole page, bounded by the ts index (only audit rows newer than the oldest of these recommendations); a recommendation whose audit row is not found simply has no time."""
    ids = {str(r.id): r.id for r in recs}
    created = [r.created_at for r in recs if r.created_at is not None]
    if not ids or not created:
        return {}
    rows = session.execute(select(m.AuditLog.entity_id, func.max(m.AuditLog.ts)).where(
        m.AuditLog.action == "recommendation.review", m.AuditLog.entity == "recommendation", m.AuditLog.outcome == "ok", m.AuditLog.ts >= min(created), m.AuditLog.entity_id.in_(list(ids))).group_by(m.AuditLog.entity_id)).all()
    return {ids[e]: t.isoformat() for e, t in rows if e in ids and t is not None}


def make_recommendations(session: Session, location: str | None = None, only_nonzero: bool = True) -> list[dict[str, Any]]:
    snap = STATE.snap
    created = []
    for loc in snap.ds.locations.location_id:  # type: ignore[attr-defined]
        if location and loc != location:
            continue
        for med in snap._catalog.index:
            if snap.missing(loc, med):
                continue
            out = explain(snap, loc, med)      # one calculation: the stored advice and its structured explanation cannot disagree
            if out["recommendation"] is None:
                continue
            r = out["recommendation"]
            if only_nonzero and r["advised_qty"] == 0:
                continue
            exists = session.scalar(select(m.Recommendation).where(m.Recommendation.as_of == snap.as_of.date(), m.Recommendation.location_id == loc, m.Recommendation.med_id == med))
            if exists:
                continue
            rec = m.Recommendation(as_of=snap.as_of.date(), location_id=loc, med_id=med, advised_qty=r["advised_qty"], rationale={**r, "explanation": out["explanation"], SNAPSHOT_KEY: readiness_snapshot(snap, loc, med)})
            session.add(rec)
            created.append(r)
    return created   # the caller commits, together with its audit row
