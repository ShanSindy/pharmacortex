"""Shift handoffs: what was unfinished at a location when a shift ended. Nonclinical; no patient data.

A handoff is a copy of the location's unfinished tasks as they stood, with an optional note. It is never edited (the runtime role may update only the two
acknowledgement columns) and is acknowledged once, by someone other than its author. Permissions are those of tasks: only members of the location's task team (and
administrators) read or write its handoffs; a handoff of another location is answered like one that does not exist. Acknowledging records that it was read."""
import datetime as dt
import hashlib
import json
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import exists, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import audit, db, settings, tasks
from . import models as m

MAX_ITEMS = 200      # more than a shift can read; the rest are counted, not silently dropped
SHOWN = 10           # rows of each kind of change; the totals are complete


class NewHandoff(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: Annotated[str, StringConstraints(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")]
    location_id: tasks.Identifier
    note: tasks.Note | None = None


def _refuse(session: Session, user: m.User, handoff_id: int | None, location_id: str) -> HTTPException:
    username, reason = user.username, "no task access for this location"
    session.rollback()
    audit.record(username, "forbidden", entity="handoff", entity_id=None if handoff_id is None else str(handoff_id), outcome="denied", location=location_id, reason=reason)
    return HTTPException(403, reason)


def view(h: m.Handoff, who: dict[int, str]) -> dict[str, Any]:
    return {"id": h.id, "location_id": h.location_id, "note": h.note, "items": h.items, "omitted": h.omitted, "created_by": who.get(h.created_by),
            "created_at": h.created_at.isoformat(), "acknowledged_by": who.get(h.acknowledged_by or 0),
            "acknowledged_at": h.acknowledged_at.isoformat() if h.acknowledged_at else None}


def views(session: Session, rows: list[m.Handoff]) -> list[dict[str, Any]]:
    who = tasks.names(session, {i for h in rows for i in (h.created_by, h.acknowledged_by) if i})
    return [view(h, who) for h in rows]


def _waiting(t: m.Task) -> bool:
    return t.escalated_at is not None and t.acknowledged_at is None


def _snapshot(session: Session, location_id: str) -> tuple[list[dict[str, Any]], int]:
    where = (m.Task.location_id == location_id, m.Task.state.in_(tasks.UNFINISHED))
    rows = list(session.scalars(select(m.Task).where(*where).order_by(tasks.PRIORITY_RANK, m.Task.due_date.asc().nulls_last(), m.Task.id).limit(MAX_ITEMS + 1)))
    total = len(rows) if len(rows) <= MAX_ITEMS else session.scalar(select(func.count()).select_from(m.Task).where(*where)) or len(rows)
    who = tasks.names(session, {t.owner_id for t in rows if t.owner_id})
    items = [{"task_id": t.id, "title": t.title, "kind": t.kind, "state": t.state, "priority": t.priority, "owner": who.get(t.owner_id or 0),
              "due_date": str(t.due_date) if t.due_date else None, "escalation_waiting": _waiting(t)}
             for t in rows[:MAX_ITEMS]]
    return items, max(total - len(items), 0)


def create(session: Session, user: m.User, body: NewHandoff) -> dict[str, Any]:
    if session.get(m.Location, body.location_id) is None:
        raise HTTPException(422, "unknown location")
    if not tasks.may_write(session, user, body.location_id):
        raise _refuse(session, user, None, body.location_id)
    fingerprint = hashlib.sha256(json.dumps(body.model_dump(mode="json", exclude={"request_id"}), sort_keys=True).encode()).hexdigest()

    def repeated() -> dict[str, Any] | None:
        h = session.scalar(select(m.Handoff).where(m.Handoff.created_by == user.id, m.Handoff.request_id == body.request_id))
        if h is None:
            return None
        if not tasks.may_write(session, user, h.location_id):
            raise HTTPException(409, "this form was already used; reload and try again")
        if h.request_hash != fingerprint:
            raise HTTPException(409, {"message": f"handoff {h.id} was already recorded from this form with different details", "handoff_id": h.id})
        return {**views(session, [h])[0], "duplicate": True}

    if (again := repeated()) is not None:
        return again
    session.execute(text("lock table handoffs in row exclusive mode"))      # before reading tasks: a reseed in progress finishes first
    items, omitted = _snapshot(session, body.location_id)
    h = m.Handoff(location_id=body.location_id, note=body.note, items=items, omitted=omitted, created_by=user.id, request_id=body.request_id, request_hash=fingerprint)
    session.add(h)
    try:
        session.flush()
    except IntegrityError:          # the same submission arriving twice at once
        session.rollback()          # this released the lock on the grant, so look at it again
        if not tasks.may_write(session, user, body.location_id):
            raise _refuse(session, user, None, body.location_id) from None
        if (again := repeated()) is not None:
            return again
        raise HTTPException(409, "the handoff could not be recorded; reload and try again") from None
    audit.add(session, user.username, "handoff.create", entity="handoff", entity_id=str(h.id), location=h.location_id, tasks=len(items), omitted=omitted)
    session.commit()
    return {**views(session, [h])[0], "duplicate": False}


def acknowledge(session: Session, user: m.User, handoff_id: int) -> dict[str, Any]:
    h = session.get(m.Handoff, handoff_id, with_for_update=True, populate_existing=True) if 0 < handoff_id < 2**31 else None
    if h is None:
        raise HTTPException(404, "handoff not found")
    session.refresh(user)
    if not user.is_active:
        raise HTTPException(401, "account unavailable")
    if not tasks.may_write(session, user, h.location_id):
        _refuse(session, user, handoff_id, h.location_id)
        raise HTTPException(404, "handoff not found")          # as for one that does not exist
    if h.created_by == user.id:
        raise HTTPException(409, "a handoff is acknowledged by someone other than the person who wrote it")
    if h.acknowledged_at is not None:
        raise HTTPException(409, "the handoff has already been acknowledged")
    h.acknowledged_by, h.acknowledged_at = user.id, dt.datetime.now(dt.UTC)
    audit.add(session, user.username, "handoff.acknowledge", entity="handoff", entity_id=str(h.id), location=h.location_id)
    session.commit()
    return views(session, [h])[0]


def pending_or_all(session: Session, user: m.User, location: str | None, pending: bool, page_no: int, page_size: int) -> dict[str, Any]:
    """The handoffs of the reader's own locations. The page and typed questions both go through here, so they cannot differ in who sees what."""
    if location is not None and session.get(m.Location, location) is None:
        raise HTTPException(404, "location not found")
    scope = tasks.granted_locations(session, user)
    if location is not None and location not in scope:
        raise _refuse(session, user, None, location)
    where: list[Any] = [m.Handoff.location_id.in_(scope)]
    where += ([m.Handoff.location_id == location] if location else []) + ([m.Handoff.acknowledged_at.is_(None)] if pending else [])
    total = session.scalar(select(func.count()).select_from(m.Handoff).where(*where)) or 0
    rows = list(session.scalars(select(m.Handoff).where(*where).order_by(m.Handoff.id.desc()).offset((page_no - 1) * page_size).limit(page_size)))
    return {"items": views(session, rows), "page": page_no, "page_size": page_size, "total": total, "locations": scope}


def changes(session: Session, location_id: str) -> dict[str, Any]:
    """Tasks of a location sorted by what happened since its latest handoff. The caller has checked membership. Derived from the tasks and their history as they
    are now; nothing is stored and nothing is inferred about work nobody recorded. A task carried over also says how its owner, priority, state, due date or waiting
    escalation differ from the copy in the handoff; those that changed come first, so the cut to SHOWN never hides a change behind unchanged work."""
    h = session.scalar(select(m.Handoff).where(m.Handoff.location_id == location_id).order_by(m.Handoff.id.desc()).limit(1))
    groups: dict[str, tuple[int, list[m.Task]]] = {name: (0, []) for name in ("finished", "added", "carried", "unlisted")}
    was: dict[int, dict[str, Any]] = {}
    reopened: set[int] = set()
    changed = 0
    if h is not None:
        then = {i["task_id"]: i for i in h.items}
        listed = m.Task.id.in_([i["task_id"] for i in h.items])
        ended = exists().where(m.TaskEvent.task_id == m.Task.id, m.TaskEvent.action.in_(("complete", "cancel")), m.TaskEvent.at > h.created_at)
        unfinished, since = m.Task.state.in_(tasks.UNFINISHED), m.Task.created_at > h.created_at
        urgency = (tasks.PRIORITY_RANK, m.Task.due_date.asc().nulls_last(), m.Task.id)
        # not listed: raised since, or (rarely) reopened, recorded while the handoff was being written, or left out of a full one
        for name, condition, order in (("finished", m.Task.state.in_(tasks.CLOSED) & (listed | ended), (m.Task.updated_at.desc(), m.Task.id.desc())),
                                       ("added", unfinished & ~listed & since, urgency), ("carried", unfinished & listed, urgency),
                                       ("unlisted", unfinished & ~listed & ~since, urgency)):
            where = (m.Task.location_id == location_id, condition)
            if name == "carried":                   # only listed tasks, so at most MAX_ITEMS: all are read to find the changed ones
                rows = list(session.scalars(select(m.Task).where(*where).order_by(*order)))
                owners = tasks.names(session, {t.owner_id for t in rows if t.owner_id})
                for t in rows:
                    current = {"owner": owners.get(t.owner_id or 0), "priority": t.priority, "state": t.state,
                               "due_date": str(t.due_date) if t.due_date else None, "escalation_waiting": _waiting(t)}
                    was[t.id] = {k: then[t.id][k] for k, value in current.items() if then[t.id][k] != value}
                total = len(rows)
            else:
                total = session.scalar(select(func.count()).select_from(m.Task).where(*where)) or 0
                rows = list(session.scalars(select(m.Task).where(*where).order_by(*order).limit(SHOWN))) if total else []
            groups[name] = (total, rows)
        reopened = set(session.scalars(select(m.TaskEvent.task_id).join(m.Task, m.Task.id == m.TaskEvent.task_id)
                                       .where(m.Task.location_id == location_id, m.TaskEvent.action == "reopen", m.TaskEvent.at > h.created_at)))
        total, rows = groups["carried"]
        rows.sort(key=lambda t: not (was[t.id] or t.id in reopened))          # stable: urgency order is kept within each half
        changed = sum(1 for t in rows if was[t.id] or t.id in reopened)
        groups["carried"] = (total, rows[:SHOWN])
    who = tasks.names(session, {t.owner_id for _, rows in groups.values() for t in rows if t.owner_id})
    on = tasks.today()
    reference = None if h is None else {k: v for k, v in views(session, [h])[0].items() if k in ("id", "created_at", "created_by", "acknowledged_by", "omitted")}
    def item(t: m.Task) -> dict[str, Any]:
        return {"id": t.id, "title": t.title, "state": t.state, "priority": t.priority, "owner": who.get(t.owner_id or 0),
                "due_date": str(t.due_date) if t.due_date else None, "overdue": t.state in tasks.UNFINISHED and t.due_date is not None and t.due_date < on,
                "escalation_waiting": _waiting(t), "reopened": t.id in reopened, "was": was.get(t.id, {})}

    out = {name: {"total": total, "items": [item(t) for t in rows]} for name, (total, rows) in groups.items()}
    if h is not None:
        out["carried"]["changed"] = changed
    return {"location_id": location_id, "handoff": reference, **out}


def since_latest(session: Session, user: m.User, location_id: str) -> dict[str, Any]:
    """`changes` for a location the reader must belong to; refused and audited otherwise. Read as one moment."""
    scope = tasks.granted_locations(session, user)
    if location_id not in scope:
        raise _refuse(session, user, None, location_id)
    session.commit()
    session.execute(text("set transaction isolation level repeatable read, read only"))     # the groups must not disagree about a task finished meanwhile
    return {**changes(session, location_id), "locations": scope}


def register_routes(app: FastAPI, viewer: Any) -> None:
    Session_ = Annotated[Session, Depends(db.get_session)]

    def user_of(session: Session, username: str) -> m.User:
        return session.scalars(select(m.User).where(m.User.username == username)).one()

    @app.get("/handoffs")
    def listing(p: Annotated[Any, Depends(viewer)], session: Session_, location: Annotated[str | None, Query(max_length=16, pattern=tasks.IDENTIFIER)] = None,
                pending: bool = False, page_no: Annotated[int, Query(alias="page", ge=1, le=100_000)] = 1,
                page_size: Annotated[int, Query(ge=1, le=settings.MAX_PAGE_SIZE)] = 10) -> dict:
        return pending_or_all(session, user_of(session, p.username), location, pending, page_no, page_size)

    @app.get("/handoffs/since")
    def since(p: Annotated[Any, Depends(viewer)], session: Session_, location: Annotated[str, Query(max_length=16, pattern=tasks.IDENTIFIER)]) -> dict:
        if session.get(m.Location, location) is None:
            raise HTTPException(404, "location not found")
        return since_latest(session, user_of(session, p.username), location)

    @app.get("/handoffs/{handoff_id}")
    def one(handoff_id: int, p: Annotated[Any, Depends(viewer)], session: Session_) -> dict:
        h = session.get(m.Handoff, handoff_id) if 0 < handoff_id < 2**31 else None
        user = user_of(session, p.username)
        if h is not None and h.location_id not in tasks.granted_locations(session, user):
            _refuse(session, user, handoff_id, h.location_id)
            h = None
        if h is None:
            raise HTTPException(404, "handoff not found")
        return views(session, [h])[0]

    @app.post("/handoffs")
    def new(body: NewHandoff, p: Annotated[Any, Depends(viewer)], session: Session_) -> dict:
        return create(session, user_of(session, p.username), body)

    @app.post("/handoffs/{handoff_id}/acknowledge")
    def read_receipt(handoff_id: int, p: Annotated[Any, Depends(viewer)], session: Session_) -> dict:
        return acknowledge(session, user_of(session, p.username), handoff_id)
