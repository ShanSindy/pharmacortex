"""FastAPI application. Secure defaults: no open CORS, all data routes need a bearer token, role checks per route, bounded
pagination, uniform error bodies, security headers, audit of mutating and failed actions."""

import datetime as dt
import json
import logging
import uuid
from collections.abc import Callable
from typing import Annotated, Any

import jwt
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.orm import Session

from .. import assistant, insights, lifecycle
from ..assistant_metrics import METRICS
from ..reco_readiness import read_snapshot
from . import (
    access,
    audit,
    db,
    evaluation,
    follow_ups,
    handoffs,
    repo,
    resolutions,
    security,
    services,
    settings,
    task_questions,
    tasks,
    throttle,
    work_summary,
)
from . import models as m
from .routing import ReleasingRoute

LOCKOUT_AFTER = 5
LOCKOUT_MINUTES = 15
SessionDep = Annotated[Session, Depends(db.get_session)]
log = logging.getLogger("pharmacortex.api")


class Principal(BaseModel):
    username: str
    role: str


def create_app() -> FastAPI:
    throttle.config()      # a bad throttle setting stops startup instead of failing every login later
    app = FastAPI(title="PharmaCortex API", version="0.1.0", docs_url="/docs", redoc_url=None,
                  description="Synthetic-data pharmacy operations intelligence. Advisory only; not clinical software.")
    app.router.route_class = ReleasingRoute      # before any route is added

    @app.middleware("http")
    async def headers(request: Request, call_next: Callable) -> Any:
        resp = await call_next(request)
        resp.headers.update({"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                             "Cache-Control": "no-store", "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'" if not request.url.path.startswith("/docs") else ""})
        return resp

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse({"error": {"code": exc.status_code, "message": exc.detail}}, status_code=exc.status_code, headers=getattr(exc, "headers", None))

    # Both handlers are plain functions on purpose: they then run in a worker thread. A blocking database write on the event loop stalls every request.
    @app.exception_handler(PoolTimeout)
    def busy(request: Request, exc: PoolTimeout) -> JSONResponse:
        log.warning("no database connection was free (%s) path=%s", db.engine().pool.status(), request.url.path)      # counts and the path: no parameters, body, user or token
        return JSONResponse({"error": {"code": 503, "message": "the service is busy; try again"}}, status_code=503, headers={"Retry-After": "2"})

    @app.exception_handler(Exception)
    def unhandled(request: Request, exc: Exception) -> JSONResponse:
        rid = uuid.uuid4().hex[:12]
        try:
            audit.record(None, "unhandled_error", outcome="error", request_id=rid, path=request.url.path, type=type(exc).__name__)
        except Exception as failed:    # noqa: BLE001  (the database may be what failed; the caller still gets the answer and the log gets the id)
            log.error("unhandled error %s (%s) could not be recorded: %s", rid, type(exc).__name__, type(failed).__name__)
        return JSONResponse({"error": {"code": 500, "message": "internal error", "request_id": rid}}, status_code=500)

    def current(request: Request) -> Principal:
        auth = request.headers.get("authorization", "")
        if not auth.lower().startswith("bearer "):
            raise HTTPException(401, "authentication required", headers={"WWW-Authenticate": "Bearer"})
        try:
            claims = security.decode_token(auth[7:])
        except jwt.PyJWTError:
            raise HTTPException(401, "invalid or expired token", headers={"WWW-Authenticate": "Bearer"}) from None
        return Principal(username=claims["sub"], role=claims.get("role", ""))

    def require(role: str) -> Callable[..., Principal]:
        def dep(p: Annotated[Principal, Depends(current)], session: SessionDep) -> Principal:
            user = session.scalar(select(m.User).where(m.User.username == p.username))
            if user is None or not user.is_active:                 # role comes from the DB, not from the token
                raise HTTPException(401, "account unavailable")
            who = Principal(username=user.username, role=user.role)
            session.commit()          # ends the read: the pooled connection goes back before the endpoint does anything slow
            if security.RANK.get(who.role, 0) < security.RANK[role]:
                audit.record(who.username, "forbidden", outcome="denied", required=role)
                raise HTTPException(403, "insufficient role")
            return who
        return dep

    viewer, analyst, admin = require("viewer"), require("analyst"), require("admin")

    def ensure_loaded(session: Session) -> None:
        if not services.STATE.ready():
            services.STATE.load_if_empty(session)
        if not services.STATE.ready():
            raise HTTPException(503, "no data loaded; run the seed command")

    # ---- health / auth -------------------------------------------------------------------------
    @app.get("/health")
    def health(session: SessionDep) -> dict:
        session.execute(select(1))
        return {"status": "ok", "data_loaded": services.STATE.ready()}

    class Login(BaseModel):
        username: str = Field(max_length=64)
        password: str = Field(max_length=256)

    @app.post("/auth/login")
    def login(body: Login, request: Request, session: SessionDep) -> dict:
        # Source throttle first: a blocked source is refused before any account lookup or password hashing, with an answer that does not depend on the username.
        source = throttle.source_of(request.client.host if request.client else None, ",".join(request.headers.getlist("x-forwarded-for")))
        if (wait := throttle.retry_after(source)) is not None:
            raise HTTPException(429, "too many failed attempts from this source; try again later", headers={"Retry-After": str(wait)})

        def failed() -> None:
            """Count the failure in its own transaction (the request's rollback cannot lose it); audit once per block. The request's own session is released first, so a
            failing login never holds two pooled connections (and the account row lock) while it waits for a third. A problem recording the count must not turn the
            401 into a 500 (that would be an oracle), so it is logged and the attempt still answers 401: counting fails open, the pre-check does not."""
            session.rollback()
            try:
                if throttle.record_failure(source):
                    audit.record(None, "login", outcome="denied", reason="source_blocked", source=source)
            except Exception:    # noqa: BLE001
                logging.getLogger("pharmacortex.auth").exception("could not record a login failure for source throttling")
        settings.jwt_secret()           # fail before any state changes if tokens cannot be signed
        # Read, verify, lock, revalidate. The expensive Argon2 verification runs with NO database connection and NO row lock held; only the short
        # decision step takes the account's row lock, and it re-reads the account under that lock, so a verification result never outlives a change
        # to the credentials, the account's state or its lockout counter. If the stored hash changed while verifying, the result is discarded and
        # the attempt is verified once more against the new hash.
        for _ in range(2):
            snap = session.execute(select(m.User.password_hash).where(m.User.username == body.username)).first()
            session.rollback()          # end the read transaction: the pooled connection goes back before the slow work starts
            try:    # one verification whatever the account's state (unknown, locked, inactive, wrong or right password), so work and answer reveal none of them
                password_ok, upgrade = security.verify_bounded(body.password, snap[0] if snap else security.DUMMY_HASH, source)
            except security.VerifierBusy:
                raise HTTPException(503, "authentication is busy; try again", headers={"Retry-After": "5"}) from None
            user = session.scalar(select(m.User).where(m.User.username == body.username).with_for_update())     # short critical section starts here
            now = dt.datetime.now(dt.UTC)
            if (user.password_hash if user else None) != (snap[0] if snap else None):
                session.rollback()      # stale: the account appeared, vanished or changed credentials since the snapshot
                continue
            if user is None:
                session.rollback()      # release the pooled connection and the row lock before the independent audit write
                audit.record(body.username[:64], "login", outcome="failed", reason="unknown_user")
                failed()
                raise HTTPException(401, "invalid credentials")
            if user.locked_until and user.locked_until > now:       # the lockout is judged on the row as locked, not as first read
                uname = user.username       # read before the rollback expires the object (a later read would check out a second connection)
                session.rollback()
                audit.record(uname, "login", outcome="denied", reason="locked")     # the audit log keeps the distinct reason
                failed()
                raise HTTPException(401, "invalid credentials")
            if not user.is_active or not password_ok:
                user.failed_logins += 1         # counted on the locked row: parallel guesses cannot hide behind lost counter updates
                if user.failed_logins >= LOCKOUT_AFTER:
                    user.locked_until = now + dt.timedelta(minutes=LOCKOUT_MINUTES); user.failed_logins = 0
                uname = user.username
                session.commit()
                audit.record(uname, "login", outcome="failed", reason="bad_password")
                failed()
                raise HTTPException(401, "invalid credentials")
            user.failed_logins = 0; user.locked_until = None
            audit.add(session, user.username, "login")
            username, role, uid, old_hash = user.username, user.role, user.id, user.password_hash
            session.commit()
            if upgrade:     # after the decision and the commit, so a rehash is never part of what a wrong or locked attempt costs; best effort
                try:
                    new_hash = security.upgraded_hash(body.password)
                    session.execute(update(m.User).where(m.User.id == uid, m.User.password_hash == old_hash).values(password_hash=new_hash))     # compare-and-set
                    session.commit()
                except Exception as exc:    # noqa: BLE001  (busy slot, database error: the login already succeeded; the upgrade is retried on the next login)
                    try:
                        session.rollback()
                    except Exception:    # noqa: BLE001  (a dead connection must not turn a committed, audited success into an error)
                        pass
                    # the exception text is not logged: a database error can carry the statement parameters, which here are password hashes
                    logging.getLogger("pharmacortex.auth").warning("password hash upgrade skipped (%s)", type(exc).__name__)
            return {"access_token": security.create_token(username, role), "token_type": "bearer", "expires_in": settings.ACCESS_TOKEN_MINUTES * 60, "role": role}    # signed only after the commit
        audit.record(body.username[:64], "login", outcome="failed", reason="credentials_changed")
        failed()
        raise HTTPException(401, "invalid credentials")

    @app.get("/auth/me")
    def me(p: Annotated[Principal, Depends(viewer)]) -> Principal:
        return p

    # ---- catalog / operations ------------------------------------------------------------------
    def page(total: int, items: list, page_no: int, size: int) -> dict:
        return {"items": items, "page": page_no, "page_size": size, "total": total}

    @app.get("/overview")
    def overview(p: Annotated[Principal, Depends(viewer)], session: SessionDep) -> dict:
        ensure_loaded(session)
        return services.overview(session)

    @app.get("/medications")
    def medications(p: Annotated[Principal, Depends(viewer)], session: SessionDep, category: str | None = None, q: Annotated[str | None, Query(max_length=64)] = None,
                    page_no: Annotated[int, Query(alias="page", ge=1)] = 1, page_size: Annotated[int, Query(ge=1, le=settings.MAX_PAGE_SIZE)] = 25) -> dict:
        stmt = select(m.Medication)
        if category:
            stmt = stmt.where(m.Medication.category == category)
        if q:
            stmt = stmt.where(m.Medication.name.ilike(f"%{q.replace('%', '').replace('_', '')}%"))
        total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = session.scalars(stmt.order_by(m.Medication.med_id).offset((page_no - 1) * page_size).limit(page_size)).all()
        return page(total, [{"med_id": r.med_id, "name": r.name, "category": r.category, "shelf_life_days": r.shelf_life_days, "unit_cost": r.unit_cost, "supplier_id": r.supplier_id} for r in rows], page_no, page_size)

    @app.get("/locations")
    def locations(p: Annotated[Principal, Depends(viewer)], session: SessionDep) -> dict:
        return {"items": [{"location_id": r.location_id, "name": r.name} for r in session.scalars(select(m.Location).order_by(m.Location.location_id))]}

    @app.get("/evaluation/summary")
    def evaluation_summary(p: Annotated[Principal, Depends(viewer)]) -> dict:
        return evaluation.summary()

    @app.get("/monitoring/forecast")
    def forecast_monitoring(p: Annotated[Principal, Depends(viewer)], session: SessionDep) -> dict:
        ensure_loaded(session)
        return services.forecast_monitoring(session)

    @app.get("/suppliers")
    def suppliers(p: Annotated[Principal, Depends(viewer)], session: SessionDep) -> dict:
        rows = session.scalars(select(m.Supplier).order_by(m.Supplier.supplier_id)).all()
        late = {r[0]: (r[1], r[2]) for r in session.execute(
            select(m.PurchaseOrder.supplier_id, func.avg(m.PurchaseOrder.receipt_date - m.PurchaseOrder.order_date), func.count()).where(m.PurchaseOrder.receipt_date.is_not(None)).group_by(m.PurchaseOrder.supplier_id)).all()}
        return {"items": [{"supplier_id": r.supplier_id, "nominal_lead_days": r.lead_mean, "lead_sd_days": r.lead_sd, "observed_mean_lead_days": None if r.supplier_id not in late else round(float(late[r.supplier_id][0]), 2),
                           "received_orders": 0 if r.supplier_id not in late else late[r.supplier_id][1]} for r in rows]}

    @app.get("/inventory/balances")
    def balances(p: Annotated[Principal, Depends(viewer)], session: SessionDep, location: str | None = None, page_no: Annotated[int, Query(alias="page", ge=1)] = 1,
                 page_size: Annotated[int, Query(ge=1, le=settings.MAX_PAGE_SIZE)] = 50) -> dict:
        d = repo.data_as_of(session)
        stmt = select(m.InventoryBalance).where(m.InventoryBalance.date == d)
        if location:
            stmt = stmt.where(m.InventoryBalance.location_id == location)
        total = session.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = session.scalars(stmt.order_by(m.InventoryBalance.location_id, m.InventoryBalance.med_id).offset((page_no - 1) * page_size).limit(page_size)).all()
        return {**page(total, [{"date": str(r.date), "location_id": r.location_id, "med_id": r.med_id, "on_hand": r.on_hand} for r in rows], page_no, page_size), "as_of": str(d)}

    @app.get("/inventory/movements")
    def movements(p: Annotated[Principal, Depends(viewer)], session: SessionDep, location: str, med: str, days: Annotated[int, Query(ge=1, le=180)] = 30) -> dict:
        d = repo.data_as_of(session)
        if d is None:
            raise HTTPException(503, "no data loaded")
        start = d - dt.timedelta(days=days)
        out: list[dict] = []
        out += [{"date": str(r.date), "kind": "dispense", "qty": -r.dispensed} for r in session.scalars(select(m.DemandDaily).where(m.DemandDaily.location_id == location, m.DemandDaily.med_id == med, m.DemandDaily.date > start, m.DemandDaily.dispensed > 0))]
        out += [{"date": str(r.receipt_date), "kind": "receipt", "qty": r.qty_received, "po_id": r.po_id} for r in session.scalars(select(m.PurchaseOrder).where(m.PurchaseOrder.location_id == location, m.PurchaseOrder.med_id == med, m.PurchaseOrder.receipt_date > start))]
        out += [{"date": str(r.date), "kind": "expiry_waste", "qty": -r.qty} for r in session.scalars(select(m.WasteEvent).where(m.WasteEvent.location_id == location, m.WasteEvent.med_id == med, m.WasteEvent.date > start))]
        out.sort(key=lambda x: x["date"], reverse=True)
        return {"location_id": location, "med_id": med, "as_of": str(d), "items": out[:500]}

    @app.get("/lots/expiring")
    def lots(p: Annotated[Principal, Depends(viewer)], session: SessionDep, days: Annotated[int, Query(ge=1, le=365)] = 60, location: str | None = None) -> dict:
        d = session.scalar(select(func.max(m.Lot.snapshot_date)))
        stmt = select(m.Lot).where(m.Lot.snapshot_date == d, m.Lot.expiry <= (d or dt.date.min) + dt.timedelta(days=days))
        if location:
            stmt = stmt.where(m.Lot.location_id == location)
        rows = session.scalars(stmt.order_by(m.Lot.expiry).limit(500)).all()
        return {"snapshot_date": str(d), "items": [{"location_id": r.location_id, "med_id": r.med_id, "qty": r.qty, "expiry": str(r.expiry), "days_to_expiry": (r.expiry - d).days if d else None} for r in rows]}

    @app.get("/demand/{location}/{med}")
    def demand(location: str, med: str, p: Annotated[Principal, Depends(viewer)], session: SessionDep, days: Annotated[int, Query(ge=7, le=730)] = 90) -> dict:
        d = repo.data_as_of(session)
        rows = session.scalars(select(m.DemandDaily).where(m.DemandDaily.location_id == location, m.DemandDaily.med_id == med, m.DemandDaily.date > (d or dt.date.min) - dt.timedelta(days=days)).order_by(m.DemandDaily.date)).all()
        if not rows:
            raise HTTPException(404, "series not found")
        return {"location_id": location, "med_id": med, "unit": "units per day", "items": [{"date": str(r.date), "demanded": r.demanded, "dispensed": r.dispensed} for r in rows]}

    def check_location(location: str | None) -> None:
        if location and not services.known_location(location):
            raise HTTPException(404, "location not found")       # an empty list would read as "nothing at risk there"

    # ---- analytics -----------------------------------------------------------------------------
    @app.get("/forecast/{location}/{med}")
    def forecast(location: str, med: str, p: Annotated[Principal, Depends(viewer)], session: SessionDep) -> dict:
        ensure_loaded(session)
        try:
            return services.forecast(session, location, med)
        except KeyError:
            raise HTTPException(404, "series not found") from None

    @app.get("/risks/stockout")
    def risks_stockout(p: Annotated[Principal, Depends(viewer)], session: SessionDep, location: str | None = None, min_p: Annotated[float, Query(ge=0, le=1)] = 0.0, limit: Annotated[int, Query(ge=1, le=1000)] = 50) -> dict:
        ensure_loaded(session)
        check_location(location)
        return {"as_of": str(services.STATE.snap.as_of.date()), "threshold": services.P_THRESHOLD, "items": services.stockout_risks(location, min_p, limit),
                "unavailable": services.unavailable_series(location), "unassessed": services.unassessed("stockout", location), "series": services.series_count(location),
                "ranked": services.ranked_count("stockout", location)}

    @app.get("/risks/expiry")
    def risks_expiry(p: Annotated[Principal, Depends(viewer)], session: SessionDep, location: str | None = None) -> dict:
        ensure_loaded(session)
        check_location(location)
        return {"as_of": str(services.STATE.snap.as_of.date()), "items": services.expiry_risks(location),
                "unavailable": services.unavailable_series(location), "unassessed": services.unassessed("expiry", location), "series": services.series_count(location)}

    @app.get("/anomalies")
    def anomalies(p: Annotated[Principal, Depends(viewer)], session: SessionDep, location: str | None = None) -> dict:
        ensure_loaded(session)
        check_location(location)
        return {"as_of": str(services.STATE.snap.as_of.date()), "items": services.anomalies(location),
                "unavailable": services.unavailable_series(location), "unassessed": services.unassessed("anomaly", location), "series": services.series_count(location)}

    # ---- recommendations (advisory, human review) --------------------------------------------
    @app.get("/recommendations")
    def recommendations(p: Annotated[Principal, Depends(viewer)], session: SessionDep, status: str | None = None) -> dict:
        if not services.STATE.ready():
            services.STATE.load_if_empty(session)        # the list itself needs no snapshot, so an empty database is not an error here
        stmt = select(m.Recommendation).order_by(m.Recommendation.id.desc()).limit(200)
        if status:
            stmt = stmt.where(m.Recommendation.status == status)
        rows = session.scalars(stmt).all()
        reviewed_at = services.review_times(session, [r for r in rows if r.status != "pending"])
        # Today's estimate is not part of the stored recommendation; it is given only for items still awaiting a decision.
        series = {(r.location_id, r.med_id) for r in rows if r.status == "pending"}
        data_date = services.STATE.snap.as_of.date() if services.STATE.ready() else None
        if not series:
            est = {}                                              # nothing pending: skip the data check
        elif data_date is None:
            est = {k: {"p": None, "evidence": "unavailable"} for k in series}
        elif repo.data_signature(session) != services.STATE.signature:       # the data changed after this process read it
            est = {k: {"p": None, "evidence": "stale_snapshot"} for k in series}
        else:
            session.commit()                                      # everything needed is read: compute without a connection
            est = {k: services.current_stockout_estimate(*k) for k in series}
        none = {"p": None, "evidence": None}
        return {"advisory_only": True, "estimate_data_date": str(data_date) if data_date else None, "items": [{"id": r.id, "as_of": str(r.as_of), "location_id": r.location_id, "med_id": r.med_id, "advised_qty": r.advised_qty, "status": r.status,
                                                   "reviewed_by": r.reviewed_by, "review_note": r.review_note, "created_at": r.created_at.isoformat() if r.created_at else None, "reviewed_at": reviewed_at.get(r.id), "rationale": r.rationale,
                                                   "readiness": read_snapshot(r.rationale),
                                                   "current_stockout_p_7d": (e := est.get((r.location_id, r.med_id), none) if r.status == "pending" else none)["p"],
                                                   "current_stockout_evidence": e["evidence"]} for r in rows]}

    @app.post("/recommendations/generate")
    def generate(p: Annotated[Principal, Depends(analyst)], session: SessionDep, location: str | None = None) -> dict:
        ensure_loaded(session)
        created = services.make_recommendations(session, location)
        skipped = len(services.unavailable_series(location))
        audit.add(session, p.username, "recommendations.generate", entity="recommendation", created=len(created), skipped=skipped)
        session.commit()
        return {"created": len(created), "skipped": skipped}

    class Review(BaseModel):
        decision: Annotated[str, Field(pattern="^(accepted|rejected)$")]
        note: Annotated[str, Field(min_length=3, max_length=500)]

    @app.post("/recommendations/{rec_id}/review")
    def review(rec_id: int, body: Review, p: Annotated[Principal, Depends(analyst)], session: SessionDep) -> dict:
        rec = session.get(m.Recommendation, rec_id, with_for_update=True)   # row lock: a concurrent review waits, then sees the decision
        if rec is None:
            raise HTTPException(404, "not found")
        if rec.status != "pending":
            raise HTTPException(409, "already reviewed")
        rec.status, rec.reviewed_by, rec.review_note = body.decision, p.username, body.note
        audit.add(session, p.username, "recommendation.review", entity="recommendation", entity_id=str(rec_id), decision=body.decision)
        session.commit()
        return {"id": rec.id, "status": rec.status, "note": "Recorded as a human decision only; no order is placed by this system."}

    # ---- model lifecycle -----------------------------------------------------------------------
    @app.get("/models")
    def models_list(p: Annotated[Principal, Depends(viewer)], session: SessionDep) -> dict:
        rows = session.scalars(select(m.ModelVersion).order_by(m.ModelVersion.id.desc())).all()
        return {"items": [{"id": r.id, "name": r.name, "version": r.version, "status": r.status, "fingerprint": r.fingerprint, "metrics": r.metrics, "provenance": r.provenance,
                           "created_by": r.created_by, "promoted_by": r.promoted_by, "promotion_note": r.promotion_note} for r in rows]}

    class Register(BaseModel):
        config: dict

    @app.post("/models")
    def register(body: Register, p: Annotated[Principal, Depends(admin)], session: SessionDep) -> dict:
        try:
            cfg = lifecycle.load_config(json.dumps(body.config))
        except (ValueError, KeyError) as e:
            raise HTTPException(422, f"invalid model config: {e}") from None
        version = repo.next_model_version(session, "forecast_router")   # serialized per name until the commit below
        mv = m.ModelVersion(name="forecast_router", version=version, status="candidate", fingerprint=cfg["fingerprint"], config=cfg, metrics=cfg.get("metrics", {}),
                            provenance=cfg.get("provenance", {}), created_by=p.username)
        session.add(mv); session.flush()
        audit.add(session, p.username, "model.register", entity="model", entity_id=str(mv.id), version=version)
        session.commit()
        return {"id": mv.id, "version": version, "status": mv.status}

    class Promote(BaseModel):
        note: Annotated[str, Field(min_length=10, max_length=500)]
        override_gate: bool = False

    def lock_family(session: Session, name: str) -> None:
        """Serialize lifecycle changes within one model name: lock every version of it, always in id order (no lock-order deadlocks), and
        refresh the loaded rows. Other names are not blocked. Released at commit or rollback, so state read after this call is current."""
        session.scalars(select(m.ModelVersion).where(m.ModelVersion.name == name).order_by(m.ModelVersion.id).with_for_update()
                        .execution_options(populate_existing=True)).all()

    def retire_active(session: Session, name: str) -> None:
        """Retire the current active version(s) of `name` and flush, so the UPDATE reaches PostgreSQL before the replacement is activated.
        The partial unique index uq_model_one_active is checked per row; the ORM would otherwise order the two UPDATEs by primary key."""
        for other in session.scalars(select(m.ModelVersion).where(m.ModelVersion.name == name, m.ModelVersion.status == "active")):
            other.status = "retired"
        session.flush()

    @app.post("/models/{model_id}/promote")
    def promote(model_id: int, body: Promote, p: Annotated[Principal, Depends(admin)], session: SessionDep) -> dict:
        mv = session.get(m.ModelVersion, model_id)
        if mv is None:
            raise HTTPException(404, "not found")
        lock_family(session, mv.name)
        gate = promotion_gate(session, mv)
        if not gate["passed"] and not body.override_gate:
            audit.record(p.username, "model.promote", entity="model", entity_id=str(model_id), outcome="denied", gate=gate)
            raise HTTPException(422, {"message": "promotion gate failed", "gate": gate})
        retire_active(session, mv.name)
        mv.status, mv.promoted_by, mv.promotion_note = "active", p.username, body.note
        audit.add(session, p.username, "model.promote", entity="model", entity_id=str(model_id), gate=gate, override=body.override_gate)
        session.commit()
        return {"id": mv.id, "status": mv.status, "gate": gate}

    @app.post("/models/{model_id}/rollback")
    def rollback(model_id: int, p: Annotated[Principal, Depends(admin)], session: SessionDep) -> dict:
        mv = session.get(m.ModelVersion, model_id)
        if mv is not None:
            lock_family(session, mv.name)
        if mv is None or mv.status != "retired":
            raise HTTPException(409, "only a retired version can be restored")
        retire_active(session, mv.name)
        mv.status = "active"
        audit.add(session, p.username, "model.rollback", entity="model", entity_id=str(model_id))
        session.commit()
        return {"id": mv.id, "status": mv.status}

    def promotion_gate(session: Session, mv: m.ModelVersion) -> dict:
        """Multi-criteria gate: not worse than the moving-average baseline on the held-out window, interval coverage within 10 points of
        nominal, no WAPE regression against the active model, and a bounded bias. Failing any criterion blocks promotion unless an admin overrides (audited)."""
        mt = mv.metrics or {}
        checks = {
            "beats_or_matches_ma28": mt.get("test_WAPE", 9) <= mt.get("test_ma28_WAPE", 0) * 1.02,
            "coverage_within_10pts": abs(mt.get("test_interval_coverage", 0) - mt.get("interval_nominal", 0.8)) <= 0.10,
            "abs_bias_below_10pct": abs(mt.get("test_bias", 1)) <= 0.10,
        }
        active = session.scalar(select(m.ModelVersion).where(m.ModelVersion.name == mv.name, m.ModelVersion.status == "active"))
        checks["no_regression_vs_active"] = True if active is None else mt.get("test_WAPE", 9) <= (active.metrics or {}).get("test_WAPE", 9) * 1.02
        return {"passed": all(checks.values()), "checks": checks}

    work_summary.register_routes(app, viewer)
    follow_ups.register_routes(app, viewer)      # before /tasks/{task_id}
    tasks.register_routes(app, viewer)
    resolutions.register_routes(app, viewer)
    access.register_routes(app, admin)
    handoffs.register_routes(app, viewer)

    # ---- assistant -----------------------------------------------------------------------------
    class Ask(BaseModel):
        question: Annotated[str, Field(min_length=3, max_length=500)]
        location: Annotated[str | None, Field(pattern=r"^LOC-[A-C]$")] = None

    @app.get("/assistant/categories")
    def assistant_categories(p: Annotated[Principal, Depends(viewer)]) -> dict:
        return {"items": [{"category": k, **v} for k, v in insights.CATEGORIES.items()]}

    @app.get("/assistant/query")
    def assistant_query(p: Annotated[Principal, Depends(viewer)], session: SessionDep, category: str,
                        location_id: Annotated[str | None, Query(pattern=r"^LOC-[A-Z]$")] = None, med_id: Annotated[str | None, Query(pattern=r"^MED-\d{3}$")] = None,
                        supplier_id: Annotated[str | None, Query(pattern=r"^SUP-\d{1,2}$")] = None, days: Annotated[int, Query(ge=7, le=180)] = 90,
                        cover_days: Annotated[int | None, Query(ge=1, le=365)] = None) -> dict:
        """Guided read-only query: the category and filters choose the records; the application writes the answer. No model."""
        ensure_loaded(session)
        rows = services.recommendation_rows(session, location_id) if category in ("recommendations", "review_history") else None
        open_tasks = None
        if category == "tasks" and location_id and session.get(m.Location, location_id) is not None:      # an unknown one is refused by the query itself
            open_tasks = tasks.lookup_rows(session, session.scalars(select(m.User).where(m.User.username == p.username)).one(), location_id, insights.ROW_LIMIT, med_id)
        session.commit()          # the records are read: compute without a connection (a forecast reads again when it needs to)
        try:
            return insights.query(services.STATE.snap, category, location_id=location_id, med_id=med_id, supplier_id=supplier_id, days=days, cover_days=cover_days, threshold=services.P_THRESHOLD,
                                  forecast=lambda loc, med: services.forecast(session, loc, med), recommendations=rows, tasks=open_tasks)
        except insights.QueryError as e:
            raise HTTPException(422, str(e)) from None

    @app.post("/assistant/ask")
    def assistant_ask(body: Ask, p: Annotated[Principal, Depends(viewer)], session: SessionDep) -> dict:
        ensure_loaded(session)
        work = task_questions.parse(body.question)
        if work is not None:        # recorded work: deterministic, under the same membership as the Tasks page, never a model
            kind, named = work
            if named and body.location and named != body.location:
                found: dict[str, Any] = {"status": "needs_clarification", "answer": f"The question names {named} and the location chosen is {body.location}. Which one is meant?", "sources": []}
            else:
                user = session.scalars(select(m.User).where(m.User.username == p.username)).one()
                found = task_questions.answer(session, user, kind, named or body.location)
            session.rollback()
            audit.record(p.username, "assistant.ask", entity="assistant", outcome="fallback", ai=False, verified=False, repaired=False, reason="recorded work",
                         tools=["recorded_work"], question=body.question[:200], location=body.location, status=found["status"])
            return {"question": body.question, "as_of": str(services.STATE.snap.as_of.date()), "ai_generated": False, "verified": False, "claims": [], "tool_calls": ["recorded_work"],
                    "fallback_reason": "answered from recorded work; no model", **found,
                    "disclaimer": "Recorded operational work on synthetic data. Not clinical advice."}
        out = assistant.ask(body.question, services.STATE.snap, location=body.location, readiness=lambda: services.readiness_evidence(session),
                            llm_enabled=settings.assistant_llm_enabled(), structured=True,
                            forecast=lambda loc, med: services.forecast(session, loc, med))
        session.rollback()        # nothing was written here, and the record below takes its own connection
        audit.record(p.username, "assistant.ask", entity="assistant", outcome="ok" if out["ai_generated"] else "fallback", ai=out["ai_generated"], verified=out["verified"], repaired=out.get("repaired", False),
                     reason=out["fallback_reason"], tools=out.get("tool_calls", []), question=body.question[:200],
                     location=body.location, status=out.get("status"))
        return {**out, "disclaimer": "Operational decision support on synthetic data. Not clinical advice. AI text is checked against deterministic results; figures come from the cited sources."}

    @app.get("/assistant/metrics")
    def assistant_metrics(p: Annotated[Principal, Depends(admin)]) -> dict:
        """Local, text-free counters and duration histograms of this process (see assistant_metrics.py). Admin only; nothing is transmitted."""
        return METRICS.snapshot()

    # ---- audit ---------------------------------------------------------------------------------
    @app.get("/audit")
    def audit_list(p: Annotated[Principal, Depends(admin)], session: SessionDep, limit: Annotated[int, Query(ge=1, le=200)] = 50, action: str | None = None) -> dict:
        stmt = select(m.AuditLog).order_by(m.AuditLog.id.desc()).limit(limit)
        if action:
            stmt = stmt.where(m.AuditLog.action == action)
        return {"items": [{"id": r.id, "ts": r.ts.isoformat(), "username": r.username, "action": r.action, "entity": r.entity, "entity_id": r.entity_id, "outcome": r.outcome, "detail": r.detail} for r in session.scalars(stmt)]}

    return app


app = create_app()
