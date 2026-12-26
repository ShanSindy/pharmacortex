"""Administration of task-team membership. Administrators only; it changes which locations a person belongs to or supervises and never a role or an account.
Grants are the only thing written, so nothing here can raise anyone above what the administrator doing it already has."""
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import audit, db, tasks
from . import models as m

Level = Literal["none", "member", "supervisor"]
ACTIONS = ("task.grant", "task.revoke")


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: Annotated[str, Field(min_length=1, max_length=64), AfterValidator(tasks._visible)]
    location_id: tasks.Identifier
    level: Level
    expected: Level          # what the administrator's screen showed; anything else now means someone changed it meanwhile


def level_of(grant: m.TaskGrant | None) -> Level:
    return "none" if grant is None else "supervisor" if grant.supervisor else "member"


def listing(session: Session) -> dict[str, Any]:
    locations = list(session.scalars(select(m.Location.location_id).order_by(m.Location.location_id)))
    grants: dict[int, dict[str, str]] = {}
    for g in session.scalars(select(m.TaskGrant).order_by(m.TaskGrant.location_id)):
        grants.setdefault(g.user_id, {})[g.location_id] = level_of(g)
    users = []
    for u in session.scalars(select(m.User).order_by(m.User.username)):
        held = grants.get(u.id, {})
        effective = {} if not u.is_active else dict.fromkeys(locations, "administrator") if u.role == "admin" else {k: v for k, v in held.items() if k in locations}
        users.append({"username": u.username, "role": u.role, "active": u.is_active, "grants": held, "effective": effective})
    return {"locations": locations, "users": users}


def apply(session: Session, actor: str, body: Change) -> dict[str, Any]:
    # Changes to one person happen one at a time. "No key update", not "update": that person's own writes, which hold their grant, then need this row for their
    # foreign keys, and a stronger lock here would deadlock with them.
    user = session.scalar(select(m.User).where(m.User.username == body.username).with_for_update(key_share=True))
    if user is None:
        raise HTTPException(404, "unknown user")
    grant = session.get(m.TaskGrant, (user.id, body.location_id), with_for_update=True)      # waits for that person's writes in progress
    by = session.scalar(select(m.User).where(m.User.username == actor).execution_options(populate_existing=True))      # as they are after any wait
    if by is None or not by.is_active or by.role != "admin":
        raise HTTPException(403, "administrator access is required")
    current = level_of(grant)
    # a grant can outlive its location (a reseed with fewer locations): it may still be taken away
    if session.get(m.Location, body.location_id) is None and not (grant is not None and body.level == "none"):
        raise HTTPException(404, "unknown location")
    if user.role == "admin" and body.level != "none":
        raise HTTPException(422, "administrators already have every location")
    if not user.is_active and body.level != "none":
        raise HTTPException(422, "the account is inactive; access can only be removed from it")
    changed = current != body.level
    if changed and current != body.expected:
        raise HTTPException(409, f"access is now '{current}', not '{body.expected}'; reload and try again")
    if changed:
        if body.level == "none":
            session.delete(grant)
        elif grant is None:
            session.add(m.TaskGrant(user_id=user.id, location_id=body.location_id, supervisor=body.level == "supervisor"))
        else:
            grant.supervisor = body.level == "supervisor"
        audit.add(session, actor, "task.revoke" if body.level == "none" else "task.grant", entity="user", entity_id=user.username, location=body.location_id,
                  supervisor="yes" if (body.level == "supervisor" or (body.level == "none" and current == "supervisor")) else "no", level=body.level, previous=current)
    owned = session.scalar(select(func.count()).select_from(m.Task).where(m.Task.location_id == body.location_id, m.Task.owner_id == user.id,
                                                                           m.Task.state.in_(tasks.UNFINISHED))) or 0
    session.commit()
    return {"username": user.username, "location_id": body.location_id, "level": body.level, "changed": changed, "unfinished_owned": owned}


def history(session: Session, limit: int = 50) -> dict[str, Any]:
    rows = session.scalars(select(m.AuditLog).where(m.AuditLog.action.in_(ACTIONS)).order_by(m.AuditLog.id.desc()).limit(limit))
    out = []
    for r in rows:
        detail = r.detail or {}
        # entries written by the operator command carry only the supervisor flag
        level = detail.get("level") or ("none" if r.action == "task.revoke" else "supervisor" if detail.get("supervisor") == "yes" else "member")
        out.append({"id": r.id, "at": r.ts.isoformat(), "by": r.username, "username": r.entity_id, "location_id": detail.get("location"), "level": level,
                    "previous": detail.get("previous")})
    return {"items": out}


def register_routes(app: FastAPI, admin: Any) -> None:
    Session_ = Annotated[Session, Depends(db.get_session)]

    @app.get("/admin/task-access")
    def access_list(p: Annotated[Any, Depends(admin)], session: Session_) -> dict:
        return listing(session)

    @app.get("/admin/task-access/history")
    def access_history(p: Annotated[Any, Depends(admin)], session: Session_) -> dict:
        return history(session)

    @app.post("/admin/task-access")
    def access_change(body: Change, p: Annotated[Any, Depends(admin)], session: Session_) -> dict:
        return apply(session, p.username, body)
