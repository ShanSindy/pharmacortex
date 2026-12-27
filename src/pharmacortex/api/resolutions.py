"""Recording the outcome of an inventory investigation (POST /tasks/{id}/resolutions). Nonclinical; it is a person's attestation, not a system finding.

It is not an inventory adjustment: nothing here writes stock, orders or any external system, and completing a task records no resolution. Recording one is
reserved to the location's task supervisor and administrators (see docs/operational-tasks.md)."""
import datetime as dt
import hashlib
import json
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import audit, db, resolution_view, tasks
from . import models as m

Outcome = Literal["no_discrepancy", "record_error_found", "correction_attested", "inconclusive"]
Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120), AfterValidator(tasks._visible)]


class NewResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: Annotated[str, StringConstraints(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9-]+$")]
    task_version: Annotated[int, Field(ge=1, le=2**31 - 1)]
    outcome: Outcome
    note: tasks.Note
    evidence_ref: Reference | None = None
    supersedes: Annotated[int, Field(ge=1, le=2**31 - 1)] | None = None      # the standing resolution this one corrects

    @model_validator(mode="after")
    def _evidence(self) -> "NewResolution":
        if self.outcome == "correction_attested" and self.evidence_ref is None:
            raise ValueError("say where the correction can be checked")
        return self


def record(session: Session, user: m.User, task_id: int, body: NewResolution) -> dict[str, Any]:
    t = session.get(m.Task, task_id, with_for_update=True, populate_existing=True)     # two confirmations of one task take turns
    if t is None:
        raise HTTPException(404, "task not found")
    session.refresh(user)
    if not user.is_active:
        raise HTTPException(401, "account unavailable")
    location = t.location_id
    if not tasks.may_write(session, user, location):
        tasks.refuse_read(session, user, task_id, location)
        raise HTTPException(404, "task not found")
    if not tasks.may_supervise(session, user, location):
        raise tasks._refuse(session, user, task_id, location, "only a supervisor of the location or an administrator may record a resolution")

    fingerprint = hashlib.sha256(json.dumps([task_id, body.model_dump(mode="json", exclude={"request_id"})], sort_keys=True).encode()).hexdigest()
    R = m.DiscrepancyResolution
    earlier = session.scalar(select(R).where(R.recorded_by == user.id, R.request_id == body.request_id))
    if earlier is not None:
        if earlier.request_hash != fingerprint:
            raise HTTPException(409, "this form was already used for different details; reload and try again")
        return tasks._detail(session, t, user)

    if t.kind != resolution_view.KIND:
        raise HTTPException(409, "only an inventory discrepancy investigation takes a resolution")
    if t.state != "done":
        raise HTTPException(409, "complete the investigation before recording its resolution")
    if body.task_version != t.version:
        raise HTTPException(409, "the task changed since you read it; reload and try again")
    standing = resolution_view.current(resolution_view.history(session, task_id), t)
    if (standing.id if standing else None) != body.supersedes:
        raise HTTPException(409, "a resolution is already recorded; say that you are replacing it" if standing and body.supersedes is None
                            else "the resolution you meant to replace is no longer the standing one; reload")
    seen = resolution_view.stock_record(session, location, t.med_id)
    # a resolution is a change to the task that others must have seen: a reopen or a replacement from a page read before it is refused
    t.version += 1
    t.updated_at = dt.datetime.now(dt.UTC)
    session.add(R(task_id=task_id, task_version=t.version, outcome=body.outcome, note=body.note, evidence_ref=body.evidence_ref, supersedes=body.supersedes,
                  recorded_on_hand=None if seen is None else seen[0], recorded_as_of=None if seen is None else seen[1],
                  recorded_by=user.id, request_id=body.request_id, request_hash=fingerprint))
    session.add(m.TaskEvent(task_id=task_id, actor_id=user.id, action="resolve", from_state=t.state, to_state=t.state, owner_id=t.owner_id, note=None, changes=body.outcome))
    audit.add(session, user.username, "discrepancy.resolve", entity="task", entity_id=str(task_id), location=location, resolution=body.outcome, supersedes=body.supersedes)
    try:
        session.commit()
    except IntegrityError:        # the same form used for another task at the same moment
        session.rollback()
        raise HTTPException(409, "the resolution could not be recorded; reload and try again") from None
    return tasks._detail(session, t, user)


def register_routes(app: FastAPI, viewer: Any) -> None:
    Session_ = Annotated[Session, Depends(db.get_session)]

    @app.post("/tasks/{task_id}/resolutions")
    def resolve(task_id: int, body: NewResolution, p: Annotated[Any, Depends(viewer)], session: Session_) -> dict:
        if not 0 < task_id < 2**31:
            raise HTTPException(404, "task not found")
        return record(session, session.scalars(select(m.User).where(m.User.username == p.username)).one(), task_id, body)
