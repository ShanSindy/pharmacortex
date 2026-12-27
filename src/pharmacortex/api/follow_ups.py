"""Which tasks already follow up each item, shown beside its risk row. Read only; the task's own state is the only status there is.

Per location, medication and kind: the unfinished task if there is one, otherwise the latest finished one of the last 30 days, a completed one before a cancelled one. A completed discrepancy
investigation that is still outstanding (no standing resolution, or the record was found wrong) is kept however old it is, and counted if another task is shown. Finished work never means the risk or the discrepancy is gone."""
import datetime as dt
from typing import Annotated, Any

from fastapi import Depends, FastAPI
from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.orm import Session

from . import db, repo, resolution_view, tasks
from . import models as m

KINDS = ("restock", "expiry_review", resolution_view.KIND)
RECENT = dt.timedelta(days=30)


def follow_ups(session: Session, user: m.User) -> dict[str, Any]:
    """Only the caller's own locations; anything else is simply absent. Bounded by locations × medications × kinds, in a fixed number of queries."""
    scope = tasks.granted_locations(session, user)
    t, r = m.Task, m.DiscrepancyResolution
    unfinished = t.state.in_(tasks.UNFINISHED)
    # a resolution stands only for the version it was recorded on, so anything else still counts as unresolved
    unresolved = and_(t.kind == resolution_view.KIND, t.state == "done", ~exists().where(r.task_id == t.id, r.task_version == t.version))
    since = dt.datetime.now(dt.UTC) - RECENT
    resolved_lately = exists().where(r.task_id == t.id, r.recorded_at >= since)      # recording one does not move the task's own update time
    wrong = and_(t.state == "done", exists().where(r.task_id == t.id, r.task_version == t.version, r.outcome == "record_error_found"))
    outstanding = or_(unresolved, wrong)      # the same two the team summary counts at any age
    reopened = exists().where(m.TaskEvent.task_id == t.id, m.TaskEvent.action == "reopen")
    key = (t.location_id, t.med_id, t.kind)
    rows = session.execute(
        select(t, func.count().filter(unfinished).over(partition_by=key), func.count().filter(outstanding).over(partition_by=key), outstanding, reopened).distinct(*key)
        .where(t.location_id.in_(scope), t.med_id.is_not(None), t.kind.in_(KINDS), or_(unfinished, outstanding, t.updated_at >= since, resolved_lately))
        .order_by(*key, case((t.state == "in_progress", 0), (unfinished, 1), (outstanding, 2), (t.state == "done", 3), else_=4), t.updated_at.desc(), t.id.desc())).all()
    done = [x for x, *_ in rows if x.kind == resolution_view.KIND and x.state == "done"]
    standing = {(res.task_id, res.task_version): res.outcome
                for res in session.scalars(select(r).where(r.task_id.in_([x.id for x in done])).order_by(r.id))} if done else {}
    who = tasks.names(session, {x.owner_id for x, *_ in rows if x.owner_id})
    as_of = repo.data_as_of(session)
    return {"items": [{"location_id": x.location_id, "med_id": x.med_id, "kind": x.kind, "task_id": x.id, "state": x.state, "owner": who.get(x.owner_id or 0),
                       "updated_at": x.updated_at.isoformat(), "resolution": standing.get((x.id, x.version)) if x.state == "done" else None,
                       "data_moved_on": x.source_data_date is not None and as_of is not None and x.source_data_date < as_of,
                       "more_unfinished": max(unfinished_count - 1, 0), "more_outstanding": outstanding_count - (1 if is_outstanding else 0),
                       "reopened": was_reopened and x.state in tasks.UNFINISHED}
                      for x, unfinished_count, outstanding_count, is_outstanding, was_reopened in rows]}


def register_routes(app: FastAPI, viewer: Any) -> None:
    @app.get("/tasks/follow-ups")
    def risk_follow_ups(p: Annotated[Any, Depends(viewer)], session: Annotated[Session, Depends(db.get_session)]) -> dict:
        return follow_ups(session, session.scalars(select(m.User).where(m.User.username == p.username)).one())
