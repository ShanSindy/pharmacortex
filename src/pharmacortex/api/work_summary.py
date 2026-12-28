"""Team-level counts of recorded work per location (GET /tasks/summary). Nonclinical; no patient data.

Deliberately nothing about individuals: no names, and nothing counted per person. Membership is that of the task list. The definitions are in
docs/operational-tasks.md; every figure comes from tasks, their append-only history and handoffs, so work nobody recorded is in none of them."""
import datetime as dt
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from . import db, resolution_view, tasks
from . import models as m

DAYS_DEFAULT, DAYS_MAX = 30, 90


def summary(session: Session, user: m.User, location: str | None, days: int) -> dict[str, Any]:
    if location is not None and session.get(m.Location, location) is None:
        raise HTTPException(404, "location not found")
    scope = tasks.granted_locations(session, user)
    if location is not None and location not in scope:
        tasks.refuse_read(session, user, None, location)
        raise HTTPException(403, "no task access for this location")
    places = [location] if location else scope
    today = tasks.today()
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=days)
    session.commit()
    session.execute(text("set transaction isolation level repeatable read, read only"))      # the figures describe one moment

    def per_location(statement: Any) -> dict[str, Any]:
        return {row[0]: row for row in session.execute(statement.group_by(m.Task.location_id))}

    unfinished = m.Task.state.in_(tasks.UNFINISHED)
    now = per_location(select(m.Task.location_id,
                              func.count(),
                              func.count().filter(m.Task.owner_id.is_(None)),
                              func.count().filter(m.Task.due_date < today),
                              func.count().filter(m.Task.escalated_at.is_not(None), m.Task.acknowledged_at.is_(None)),
                              func.count().filter(m.Task.kind == "inventory_discrepancy"))
                       .where(m.Task.location_id.in_(places), unfinished))
    raised = per_location(select(m.Task.location_id, func.count()).where(m.Task.location_id.in_(places), m.Task.created_at > since))
    events = per_location(select(m.Task.location_id,
                                 *(func.count().filter(m.TaskEvent.action == action) for action in ("complete", "cancel", "reopen")))
                          .join(m.TaskEvent, m.TaskEvent.task_id == m.Task.id)
                          .where(m.Task.location_id.in_(places), m.TaskEvent.at > since))
    # days from raising to the latest completion, for tasks that are complete now and were completed in the period
    finished = (select(m.TaskEvent.task_id, func.max(m.TaskEvent.at).label("at")).join(m.Task, m.Task.id == m.TaskEvent.task_id)
                .where(m.Task.location_id.in_(places), m.TaskEvent.action == "complete", m.TaskEvent.at > since).group_by(m.TaskEvent.task_id)).subquery()      # own locations only
    median = per_location(select(m.Task.location_id,
                                 func.percentile_cont(0.5).within_group(func.extract("epoch", finished.c.at - m.Task.created_at) / 86400))
                          .join(finished, finished.c.task_id == m.Task.id)
                          .where(m.Task.location_id.in_(places), m.Task.state == "done"))
    handoffs = {row[0]: row for row in session.execute(
        select(m.Handoff.location_id, func.count(), func.count().filter(m.Handoff.acknowledged_at.is_(None)))
        .where(m.Handoff.location_id.in_(places), m.Handoff.created_at > since).group_by(m.Handoff.location_id))}

    # discrepancy investigations: completing one and recording what was found are counted apart
    r, discrepancy = m.DiscrepancyResolution, m.Task.kind == resolution_view.KIND
    stands = (r.task_id == m.Task.id) & (r.task_version == m.Task.version) & (m.Task.state == "done")      # only the latest can match the current version
    recent = r.recorded_at > since
    investigations = per_location(select(m.Task.location_id,
                                         func.count().filter(unfinished),
                                         func.count().filter(m.Task.state == "in_progress"),
                                         func.count().filter(m.Task.state == "done", r.id.is_(None)),
                                         func.count().filter(r.outcome == "record_error_found"),
                                         func.count().filter(recent),
                                         func.count().filter(recent, r.outcome == "inconclusive"))
                                  .outerjoin(r, stands).where(m.Task.location_id.in_(places), discrepancy))
    investigated = per_location(select(m.Task.location_id, func.count().filter(m.TaskEvent.action == "complete"), func.count().filter(m.TaskEvent.action == "reopen"))
                                .join(m.TaskEvent, m.TaskEvent.task_id == m.Task.id).where(m.Task.location_id.in_(places), discrepancy, m.TaskEvent.at > since))
    resolved_after = per_location(select(m.Task.location_id, func.percentile_cont(0.5).within_group(func.extract("epoch", r.recorded_at - m.Task.created_at) / 86400))
                                  .join(r, stands).where(m.Task.location_id.in_(places), discrepancy, recent))

    def row(rows: dict[str, Any], place: str, names: tuple[str, ...]) -> dict[str, int]:
        found = rows.get(place)
        return {name: int(found[i + 1]) if found else 0 for i, name in enumerate(names)}

    items = [{"location_id": place,
              "now": row(now, place, ("unfinished", "unowned", "overdue", "escalations_waiting", "discrepancies_unfinished")),
              "period": {**row(raised, place, ("raised",)), **row(events, place, ("completed", "cancelled", "reopened")),
                         "median_days_to_complete": round(float(median[place][1]), 1) if place in median else None,      # unknown, not zero
                         **row(handoffs, place, ("handoffs_written", "handoffs_unacknowledged"))},
              "discrepancy": {**row(investigations, place, ("open", "in_progress", "awaiting_resolution", "record_wrong_not_checked", "resolutions_recorded", "resolutions_inconclusive")),
                              **row(investigated, place, ("investigations_completed", "reopenings")),
                              "median_days_to_resolution": round(float(resolved_after[place][1]), 1) if place in resolved_after else None}} for place in places]
    return {"days": days, "today": str(today), "locations": scope, "items": items}


def register_routes(app: FastAPI, viewer: Any) -> None:
    """Registered before the task routes: /tasks/summary must not be read as a task number."""
    Session_ = Annotated[Session, Depends(db.get_session)]

    @app.get("/tasks/summary")
    def work_summary(p: Annotated[Any, Depends(viewer)], session: Session_, location: Annotated[str | None, Query(max_length=16, pattern=tasks.IDENTIFIER)] = None,
                     days: Annotated[int, Query(ge=1, le=DAYS_MAX)] = DAYS_DEFAULT) -> dict:
        user = session.scalars(select(m.User).where(m.User.username == p.username)).one()
        return summary(session, user, location, days)
