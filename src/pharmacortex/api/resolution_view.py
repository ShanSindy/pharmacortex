"""Reading recorded discrepancy resolutions. Separate from resolutions.py so the task module can use it without a cycle.

A resolution stands only while its task is complete at the version it was recorded against: reopening the task supersedes it without rewriting anything."""
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m

KIND = "inventory_discrepancy"


def history(session: Session, task_id: int) -> list[m.DiscrepancyResolution]:
    return list(session.scalars(select(m.DiscrepancyResolution).where(m.DiscrepancyResolution.task_id == task_id).order_by(m.DiscrepancyResolution.id)))


def current(rows: list[m.DiscrepancyResolution], t: m.Task) -> m.DiscrepancyResolution | None:
    return rows[-1] if rows and t.state == "done" and rows[-1].task_version == t.version else None


def stock_record(session: Session, location_id: str, med_id: str | None) -> tuple[int, Any] | None:
    """What the synthetic stock record says now: the latest balance for this item. Read, never written."""
    if med_id is None:
        return None
    b = m.InventoryBalance
    row = session.execute(select(b.on_hand, b.date).where(b.location_id == location_id, b.med_id == med_id).order_by(b.date.desc()).limit(1)).first()
    return None if row is None else (row[0], row[1])


def views(session: Session, t: m.Task) -> dict[str, Any]:
    if t.kind != KIND:
        return {"resolutions": [], "stock_record": None}
    rows = history(session, t.id)
    standing = current(rows, t)
    who = {i: n for i, n in session.execute(select(m.User.id, m.User.username).where(m.User.id.in_({r.recorded_by for r in rows})))} if rows else {}
    now = stock_record(session, t.location_id, t.med_id)
    return {"stock_record": None if now is None else {"on_hand": now[0], "as_of": str(now[1])},
            "resolutions": [{"id": r.id, "outcome": r.outcome, "note": r.note, "evidence_ref": r.evidence_ref, "by": who.get(r.recorded_by),
                             "at": r.recorded_at.isoformat(), "supersedes": r.supersedes, "current": standing is not None and r.id == standing.id,
                             "stock_record": None if r.recorded_on_hand is None else {"on_hand": r.recorded_on_hand, "as_of": str(r.recorded_as_of)}}
                            for r in rows]}
