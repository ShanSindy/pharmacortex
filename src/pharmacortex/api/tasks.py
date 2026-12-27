"""Operational tasks: coordination between staff. Nonclinical; no patient data.

A task never changes inventory, a purchase order or a recommendation, whatever state it reaches. Tasks belong to a location's team: reading and writing both need
a task grant for that location, which an operator gives; administrators cover every location; everything else is denied. A grant with the supervisor flag may also
manage other people's tasks there. A task outside the caller's locations is answered like a task that does not exist. Every change locks the row, checks the version the caller read,
and writes the history event and the audit entry in the same transaction. Free text goes into the task and its history only: never into the audit log."""
import datetime as dt
import hashlib
import json
import unicodedata
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import and_, case, func, select
from sqlalchemy import text as sql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import audit, db, repo, resolution_view, settings
from . import models as m

UNFINISHED = ("open", "in_progress")
CLOSED = ("done", "cancelled")
PRIORITY_RANK = case({"urgent": 0, "high": 1}, value=m.Task.priority, else_=2)

Kind = Literal["restock", "supply_shortage", "inventory_discrepancy", "equipment", "supplier_followup", "expiry_review", "other"]
Priority = Literal["normal", "high", "urgent"]
Action = Literal["claim", "assign", "release", "complete", "cancel", "reopen", "comment", "escalate", "acknowledge", "update"]


def _visible(text: str, allowed: str = "") -> str:
    """No control, format (zero-width, direction override) or line-separator characters, so stored text cannot hide or reorder what is shown."""
    if any(unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") and c not in allowed for c in text):
        raise ValueError("contains a control or invisible character")
    return text


Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120), AfterValidator(_visible)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500), AfterValidator(lambda v: _visible(v, "\n\t"))]
IDENTIFIER = r"^[A-Za-z0-9-]+$"
Identifier = Annotated[str, StringConstraints(max_length=16, pattern=IDENTIFIER)]

NEEDS_NOTE = ("cancel", "reopen", "comment", "escalate")
FROM_STATES: dict[str, tuple[str, ...]] = {
    "claim": ("open",), "assign": UNFINISHED, "release": UNFINISHED, "complete": ("in_progress",), "cancel": UNFINISHED, "reopen": CLOSED,
    "comment": UNFINISHED + CLOSED, "escalate": UNFINISHED, "acknowledge": UNFINISHED, "update": UNFINISHED,
}
# who may do it, besides holding a grant for the location: "any" = every grant holder; otherwise the owner, the creator, a supervisor of the location or an administrator
OPEN_TO_ALL = ("claim", "comment", "escalate", "acknowledge")


class NewTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: Annotated[str, StringConstraints(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")]
    location_id: Identifier
    kind: Kind
    title: Title
    priority: Priority = "normal"
    med_id: Identifier | None = None
    due_date: dt.date | None = None
    recommendation_id: Annotated[int, Field(ge=1, le=2**31 - 1)] | None = None
    po_id: Identifier | None = None
    note: Note | None = None


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Action
    version: Annotated[int, Field(ge=1, le=2**31 - 1)]
    note: Note | None = None
    owner: Annotated[str, StringConstraints(max_length=64), AfterValidator(_visible)] | None = None      # username, for assign
    priority: Priority | None = None                                          # for update
    due_date: dt.date | None = None                                           # for update; send clear_due_date to remove it
    clear_due_date: bool = False


def today() -> dt.date:
    """Overdue tasks are judged by the server's UTC date, never by the data date of the synthetic snapshot."""
    return dt.datetime.now(dt.UTC).date()


def granted_locations(session: Session, user: m.User) -> list[str]:
    """Locations whose tasks `user` may read and write, limited to locations that exist. This is the scope of every list and count."""
    stmt = select(m.Location.location_id).order_by(m.Location.location_id)
    if user.role != "admin":
        stmt = stmt.join(m.TaskGrant, and_(m.TaskGrant.location_id == m.Location.location_id, m.TaskGrant.user_id == user.id))
    return list(session.scalars(stmt))


def may_write(session: Session, user: m.User, location_id: str) -> bool:
    """The grant is read with a shared lock, so a revocation waits for a change already in progress instead of slipping in before its commit."""
    return user.is_active and (user.role == "admin" or session.get(m.TaskGrant, (user.id, location_id), with_for_update={"read": True}) is not None)


def supervised_locations(session: Session, user: m.User) -> list[str]:
    if user.role == "admin":
        return granted_locations(session, user)
    return list(session.scalars(select(m.TaskGrant.location_id).join(m.Location, m.Location.location_id == m.TaskGrant.location_id)
                                .where(m.TaskGrant.user_id == user.id, m.TaskGrant.supervisor).order_by(m.TaskGrant.location_id)))


def may_supervise(session: Session, user: m.User, location_id: str) -> bool:
    if user.role == "admin":
        return True
    grant = session.get(m.TaskGrant, (user.id, location_id), with_for_update={"read": True})
    return grant is not None and grant.supervisor


def refuse_read(session: Session, user: m.User, task_id: int | None, location_id: str) -> None:
    """Audit a refused read. The caller chooses the answer."""
    username = user.username
    session.rollback()
    audit.record(username, "forbidden", entity="task", entity_id=None if task_id is None else str(task_id), outcome="denied", location=location_id, reason="not a member of the location")


def eligible_owners(session: Session, location_id: str) -> list[str]:
    granted = select(m.TaskGrant.user_id).where(m.TaskGrant.location_id == location_id)
    return list(session.scalars(select(m.User.username).where(m.User.is_active, (m.User.role == "admin") | m.User.id.in_(granted)).order_by(m.User.username)))


def names(session: Session, ids: set[int]) -> dict[int, str]:
    return {i: n for i, n in session.execute(select(m.User.id, m.User.username).where(m.User.id.in_(ids)))} if ids else {}


def view(t: m.Task, who: dict[int, str], on: dt.date) -> dict[str, Any]:
    escalation = None
    if t.escalated_at is not None:
        escalation = {"reason": t.escalation_reason, "by": who.get(t.escalated_by or 0), "at": t.escalated_at.isoformat(),
                      "acknowledged_by": who.get(t.acknowledged_by or 0), "acknowledged_at": t.acknowledged_at.isoformat() if t.acknowledged_at else None}
    return {"id": t.id, "version": t.version, "location_id": t.location_id, "med_id": t.med_id, "kind": t.kind, "priority": t.priority, "title": t.title,
            "state": t.state, "owner": who.get(t.owner_id or 0), "created_by": who.get(t.created_by), "created_at": t.created_at.isoformat(),
            "updated_at": t.updated_at.isoformat(), "due_date": str(t.due_date) if t.due_date else None,
            "overdue": t.state in UNFINISHED and t.due_date is not None and t.due_date < on,
            "recommendation_id": t.recommendation_id, "po_id": t.po_id, "source_data_date": str(t.source_data_date) if t.source_data_date else None,
            "escalation": escalation}


def views(session: Session, rows: list[m.Task], on: dt.date) -> list[dict[str, Any]]:
    who = names(session, {i for t in rows for i in (t.owner_id, t.created_by, t.escalated_by, t.acknowledged_by) if i})
    return [view(t, who, on) for t in rows]


def source(session: Session, t: m.Task) -> dict[str, Any] | None:
    """The record that prompted the task, as it stands now. The task keeps no copy of any figure, so no change can be claimed."""
    if t.recommendation_id and (r := session.get(m.Recommendation, t.recommendation_id)):
        return {"kind": "recommendation", "id": r.id, "status": r.status, "as_of": str(r.as_of), "advised_qty": r.advised_qty}
    if t.po_id and (o := session.get(m.PurchaseOrder, t.po_id)):
        return {"kind": "purchase_order", "id": o.po_id, "order_date": str(o.order_date), "expected_date": str(o.expected_date),
                "receipt_date": str(o.receipt_date) if o.receipt_date else None}
    return None


def _detail(session: Session, t: m.Task, user: m.User) -> dict[str, Any]:
    events = list(session.scalars(select(m.TaskEvent).where(m.TaskEvent.task_id == t.id).order_by(m.TaskEvent.id)))
    who = names(session, {i for e in events for i in (e.actor_id, e.owner_id) if i})
    as_of = repo.data_as_of(session)
    may_resolve = t.kind == resolution_view.KIND and t.state == "done" and t.location_id in supervised_locations(session, user)
    return {**views(session, [t], today())[0], **resolution_view.views(session, t), "may_resolve": may_resolve, "source": source(session, t), "data_as_of": str(as_of) if as_of else None,
            "history": [{"at": e.at.isoformat(), "by": who.get(e.actor_id), "action": e.action, "from_state": e.from_state, "to_state": e.to_state,
                         "owner": who.get(e.owner_id or 0), "note": e.note, "changes": e.changes} for e in events]}


def _event(session: Session, t: m.Task, actor: m.User, action: str, from_state: str | None, note: str | None, **audited: Any) -> None:
    session.add(m.TaskEvent(task_id=t.id, actor_id=actor.id, action=action, from_state=from_state, to_state=t.state, owner_id=t.owner_id, note=note, changes=audited.get("changes")))
    audit.add(session, actor.username, f"task.{action}", entity="task", entity_id=str(t.id), location=t.location_id, from_state=from_state, to_state=t.state, **audited)


def _refuse(session: Session, user: m.User, task_id: int | None, location_id: str, reason: str) -> HTTPException:
    username = user.username
    session.rollback()      # give back the connection and any row lock before the independent audit write takes another
    audit.record(username, "forbidden", entity="task", entity_id=None if task_id is None else str(task_id), outcome="denied", location=location_id, reason=reason)
    return HTTPException(403, reason)


def open_follow_up(session: Session, location: str, med_id: str | None, po_id: str | None, recommendation_id: int | None) -> int | None:
    """The unfinished task already following the same evidence: the same order, or any recommendation for the same item (advice is regenerated under new numbers).
    Takes a lock on that evidence until the transaction ends, so two people cannot both find none."""
    if po_id is None and recommendation_id is None:
        return None
    key = f"task-follow-up:{location}:{po_id or 'advice:' + str(med_id)}"
    session.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))
    same = m.Task.po_id == po_id if po_id is not None else and_(m.Task.recommendation_id.is_not(None), m.Task.med_id == med_id)
    return session.scalar(select(m.Task.id).where(m.Task.location_id == location, m.Task.state.in_(UNFINISHED), same).order_by(m.Task.id).limit(1))


def _already_followed(task_id: int) -> HTTPException:
    return HTTPException(409, {"message": f"task {task_id} is already following this up; add to it instead of raising another", "task_id": task_id, "existing": True})


def create(session: Session, user: m.User, body: NewTask) -> dict[str, Any]:
    if session.get(m.Location, body.location_id) is None:
        raise HTTPException(422, "unknown location")
    if not may_write(session, user, body.location_id):
        raise _refuse(session, user, None, body.location_id, "no task access for this location")
    if body.recommendation_id is not None and body.po_id is not None:
        raise HTTPException(422, "a task points to a recommendation or to an order, not both")

    fingerprint = hashlib.sha256(json.dumps(body.model_dump(mode="json", exclude={"request_id"}), sort_keys=True).encode()).hexdigest()

    def repeated() -> dict[str, Any] | None:
        t = session.scalar(select(m.Task).where(m.Task.created_by == user.id, m.Task.request_id == body.request_id))
        if t is None:
            return None
        if not may_write(session, user, t.location_id):      # not even its number: the caller has left that location
            raise HTTPException(409, "this form was already used; reload and try again")
        if t.request_hash != fingerprint:      # never answer "recorded" for details that were not recorded
            raise HTTPException(409, {"message": f"task {t.id} was already recorded from this form with different details", "task_id": t.id})
        return {**_detail(session, t, user), "duplicate": True}

    if (again := repeated()) is not None:
        return again
    session.execute(sql("lock table tasks in row exclusive mode"))      # a reseed in progress finishes before the linked record is checked
    med_id = body.med_id
    record: m.Recommendation | m.PurchaseOrder | None = None
    if body.recommendation_id is not None:
        record = session.get(m.Recommendation, body.recommendation_id)
    elif body.po_id is not None:
        record = session.get(m.PurchaseOrder, body.po_id)
    if (body.recommendation_id is not None or body.po_id is not None):
        # one answer for "does not exist" and "belongs elsewhere": the link must match the task's own location and medication
        if record is None or record.location_id != body.location_id or (med_id is not None and record.med_id != med_id):
            raise HTTPException(422, "the linked record does not exist for this location and medication")
        med_id = record.med_id
    if med_id is not None and session.get(m.Medication, med_id) is None:
        raise HTTPException(422, "unknown medication")
    existing = open_follow_up(session, body.location_id, med_id, body.po_id, body.recommendation_id)
    if existing is not None:
        if (again := repeated()) is not None:        # this very submission, sent twice at once
            return again
        raise _already_followed(existing)
    t = m.Task(location_id=body.location_id, med_id=med_id, kind=body.kind, priority=body.priority, title=body.title, state="open", due_date=body.due_date,
               recommendation_id=body.recommendation_id, po_id=body.po_id, source_data_date=repo.data_as_of(session), created_by=user.id, request_id=body.request_id, request_hash=fingerprint, version=1)
    session.add(t)
    try:
        session.flush()
    except IntegrityError:          # the same submission arriving twice at once: the unique constraint lets one through
        session.rollback()          # this released the lock on the grant, so look at it again
        if not may_write(session, user, body.location_id):
            raise _refuse(session, user, None, body.location_id, "no task access for this location") from None
        if (again := repeated()) is not None:
            return again
        raise HTTPException(409, "the task could not be created; reload and try again") from None
    _event(session, t, user, "create", None, body.note, kind=t.kind, priority=t.priority)
    session.commit()
    return {**_detail(session, t, user), "duplicate": False}


def change(session: Session, user: m.User, task_id: int, body: Change) -> dict[str, Any]:
    t = session.get(m.Task, task_id, with_for_update=True, populate_existing=True)     # a concurrent change waits, then sees the new version
    if t is None:
        raise HTTPException(404, "task not found")
    session.refresh(user)       # the account as it is now, not as it was before waiting for the task
    if not user.is_active:
        raise HTTPException(401, "account unavailable")
    action, location = body.action, t.location_id
    if not may_write(session, user, location):
        refuse_read(session, user, task_id, location)
        raise HTTPException(404, "task not found")          # as for a task that does not exist
    if action not in OPEN_TO_ALL and user.id not in (t.owner_id, t.created_by) and not may_supervise(session, user, location):
        raise _refuse(session, user, task_id, location, "only the owner, the creator, a supervisor of the location or an administrator may do this")
    if body.version != t.version:
        raise HTTPException(409, "the task changed since you read it; reload and try again")
    if t.state not in FROM_STATES[action]:
        raise HTTPException(409, f"a task that is {t.state.replace('_', ' ')} cannot take the action '{action}'")
    if action in NEEDS_NOTE and body.note is None:
        raise HTTPException(422, f"the action '{action}' needs a note")

    if (action == "reopen" and t.kind == resolution_view.KIND and resolution_view.current(resolution_view.history(session, t.id), t)
            and not may_supervise(session, user, location)):
        raise _refuse(session, user, task_id, location, "a resolution is recorded; only a supervisor of the location or an administrator may reopen it")
    if action == "reopen" and (other := open_follow_up(session, location, t.med_id, t.po_id, t.recommendation_id)) is not None:
        raise _already_followed(other)

    before, extra = t.state, {}
    now = dt.datetime.now(dt.UTC)
    if action == "claim":
        if t.owner_id not in (None, user.id):
            raise HTTPException(409, "the task already has an owner; its owner, creator, a supervisor or an administrator can reassign it")
        t.owner_id, t.state = user.id, "in_progress"
    elif action == "assign":
        target = session.scalar(select(m.User).where(m.User.username == body.owner)) if body.owner else None
        if target is None or not may_write(session, target, location):
            raise HTTPException(422, "the new owner must be an active user with task access for this location")
        t.owner_id = target.id
        extra["owner"] = target.username
    elif action == "release":
        if t.owner_id is None:
            raise HTTPException(409, "the task has no owner to release")
        t.owner_id, t.state = None, "open"
    elif action == "complete":
        t.state = "done"
    elif action == "cancel":
        t.state = "cancelled"
    elif action == "reopen":
        t.state, t.owner_id = "open", None
        t.escalated_at = t.escalated_by = t.escalation_reason = t.acknowledged_at = t.acknowledged_by = None     # the history keeps them
    elif action == "escalate":
        if t.escalated_at is not None and t.acknowledged_at is None:
            raise HTTPException(409, "the task is already escalated and not yet acknowledged")
        t.escalated_at, t.escalated_by, t.escalation_reason, t.acknowledged_at, t.acknowledged_by = now, user.id, body.note, None, None
    elif action == "acknowledge":
        if t.escalated_at is None or t.acknowledged_at is not None:
            raise HTTPException(409, "there is no escalation waiting for acknowledgement")
        if t.escalated_by == user.id:
            raise HTTPException(409, "an escalation is acknowledged by someone other than the person who raised it")
        t.acknowledged_at, t.acknowledged_by = now, user.id
    elif action == "update":
        if body.priority is None and body.due_date is None and not body.clear_due_date:
            raise HTTPException(422, "nothing to update")
        was_priority, was_due = t.priority, t.due_date
        if body.priority is not None:
            t.priority = body.priority
        if body.clear_due_date:
            t.due_date = None
        elif body.due_date is not None:
            t.due_date = body.due_date
        changed = []
        if t.priority != was_priority:
            changed.append(f"priority {was_priority} to {t.priority}")
        if t.due_date != was_due:
            changed.append(f"due date {was_due or 'none'} to {t.due_date or 'none'}")
        if not changed:
            raise HTTPException(422, "nothing to update")
        extra["changes"] = "; ".join(changed)
    if action != "comment":
        t.version += 1
        t.updated_at = now
    _event(session, t, user, action, before, body.note, **extra)
    session.commit()
    return _detail(session, t, user)


def listing(session: Session, user: m.User, *, location: str | None, state: str, kind: str | None, priority: str | None, mine: bool, overdue: bool,
            escalated: bool, page: int, size: int, med_id: str | None = None,
            unowned: bool = False) -> dict[str, Any]:
    if location is not None and session.get(m.Location, location) is None:
        raise HTTPException(404, "location not found")       # an empty list would read as "no tasks there"
    scope = granted_locations(session, user)
    if location is not None and location not in scope:
        refuse_read(session, user, None, location)
        raise HTTPException(403, "no task access for this location")
    on = today()
    where: list[Any] = [m.Task.location_id.in_(scope)]
    if location:
        where.append(m.Task.location_id == location)
    if state == "unfinished":
        where.append(m.Task.state.in_(UNFINISHED))
    elif state != "all":
        where.append(m.Task.state == state)
    if med_id:
        where.append(m.Task.med_id == med_id)
    if kind:
        where.append(m.Task.kind == kind)
    if priority:
        where.append(m.Task.priority == priority)
    if mine:
        where.append(m.Task.owner_id == user.id)
    if unowned:
        where += [m.Task.state.in_(UNFINISHED), m.Task.owner_id.is_(None)]
    if overdue:
        where += [m.Task.state.in_(UNFINISHED), m.Task.due_date < on]
    if escalated:
        where += [m.Task.state.in_(UNFINISHED), m.Task.escalated_at.is_not(None), m.Task.acknowledged_at.is_(None)]
    total = session.scalar(select(func.count()).select_from(m.Task).where(*where)) or 0
    rows = list(session.scalars(select(m.Task).where(*where).order_by(PRIORITY_RANK, m.Task.due_date.asc().nulls_last(), m.Task.id)
                                .offset((page - 1) * size).limit(size)))
    as_of = repo.data_as_of(session)
    return {"items": views(session, rows, on), "page": page, "page_size": size, "total": total, "locations": scope, "today": str(on), "data_as_of": str(as_of) if as_of else None}


def lookup_rows(session: Session, user: m.User, location_id: str, limit: int, med_id: str | None = None) -> list[dict[str, Any]]:
    """Unfinished tasks of a location for the guided lookup, with the same membership rule as the task list. Titles and notes are not returned."""
    if location_id not in granted_locations(session, user):
        refuse_read(session, user, None, location_id)
        raise HTTPException(403, "no task access for this location")
    where = [m.Task.location_id == location_id, m.Task.state.in_(UNFINISHED), *([m.Task.med_id == med_id] if med_id else [])]
    rows = list(session.scalars(select(m.Task).where(*where)      # filtered before the limit, so the limit cannot hide a medication's tasks
                                .order_by(PRIORITY_RANK, m.Task.due_date.asc().nulls_last(), m.Task.id).limit(limit)))
    who, on = names(session, {t.owner_id for t in rows if t.owner_id}), today()
    return [{"id": t.id, "location_id": t.location_id, "med_id": t.med_id, "kind": t.kind, "priority": t.priority, "state": t.state, "owner": who.get(t.owner_id or 0),
             "due_date": str(t.due_date) if t.due_date else None, "overdue": t.due_date is not None and t.due_date < on,
             "escalation_waiting": t.escalated_at is not None and t.acknowledged_at is None} for t in rows]


def register_routes(app: FastAPI, viewer: Any) -> None:
    Session_ = Annotated[Session, Depends(db.get_session)]

    def user_of(session: Session, username: str) -> m.User:
        return session.scalars(select(m.User).where(m.User.username == username)).one()

    @app.get("/tasks")
    def tasks(p: Annotated[Any, Depends(viewer)], session: Session_, location: Annotated[str | None, Query(max_length=16, pattern=IDENTIFIER)] = None,
              state: Annotated[Literal["unfinished", "all", "open", "in_progress", "done", "cancelled"], Query()] = "unfinished",
              kind: Kind | None = None, priority: Priority | None = None, mine: bool = False, overdue: bool = False, escalated: bool = False,
              page_no: Annotated[int, Query(alias="page", ge=1, le=100_000)] = 1, page_size: Annotated[int, Query(ge=1, le=settings.MAX_PAGE_SIZE)] = 25,
              med: Annotated[str | None, Query(max_length=16, pattern=IDENTIFIER)] = None,
              unowned: bool = False) -> dict:
        return listing(session, user_of(session, p.username), location=location, state=state, kind=kind, priority=priority, mine=mine, overdue=overdue,
                       escalated=escalated, page=page_no, size=page_size, med_id=med, unowned=unowned)

    @app.get("/tasks/access")
    def access(p: Annotated[Any, Depends(viewer)], session: Session_) -> dict:
        user = user_of(session, p.username)
        return {"username": p.username, "admin": p.role == "admin", "locations": granted_locations(session, user), "supervises": supervised_locations(session, user)}

    @app.get("/tasks/assignees")
    def assignees(p: Annotated[Any, Depends(viewer)], session: Session_, location: Annotated[str, Query(max_length=16, pattern=IDENTIFIER)]) -> dict:
        user = user_of(session, p.username)
        if location not in granted_locations(session, user):      # user names are listed only to people who can assign there
            raise _refuse(session, user, None, location, "no task access for this location")
        return {"items": eligible_owners(session, location)}

    @app.get("/tasks/{task_id}")
    def task(task_id: int, p: Annotated[Any, Depends(viewer)], session: Session_) -> dict:
        t = session.get(m.Task, task_id) if 0 < task_id < 2**31 else None
        user = user_of(session, p.username)
        if t is not None and t.location_id not in granted_locations(session, user):
            refuse_read(session, user, task_id, t.location_id)
            t = None
        if t is None:
            raise HTTPException(404, "task not found")
        return _detail(session, t, user)

    @app.post("/tasks")
    def new_task(body: NewTask, p: Annotated[Any, Depends(viewer)], session: Session_) -> dict:
        return create(session, user_of(session, p.username), body)

    @app.post("/tasks/{task_id}/actions")
    def act(task_id: int, body: Change, p: Annotated[Any, Depends(viewer)], session: Session_) -> dict:
        if not 0 < task_id < 2**31:
            raise HTTPException(404, "task not found")
        return change(session, user_of(session, p.username), task_id, body)
