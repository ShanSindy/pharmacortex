"""Append-only operational audit records.

`record` writes in its own transaction, so denials, failed logins and errors are kept even though the request rolls back.
`add` stages the row in the caller's session: a successful state change and its audit row then commit together or not at all."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from . import db
from .models import AuditLog

SENSITIVE = {"password", "token", "authorization", "secret"}


def _clean(detail: dict[str, Any]) -> dict[str, Any]:
    return {k: ("***" if k.lower() in SENSITIVE else v) for k, v in detail.items()}


def add(session: Session, username: str | None, action: str, entity: str | None = None, entity_id: str | None = None, outcome: str = "ok", **detail: Any) -> None:
    """Stage an audit row in `session` without committing; the caller's commit makes it atomic with the business change."""
    session.add(AuditLog(username=username, action=action, entity=entity, entity_id=entity_id, outcome=outcome, detail=_clean(detail)))


def record(username: str | None, action: str, entity: str | None = None, entity_id: str | None = None, outcome: str = "ok", **detail: Any) -> None:
    with db.session() as s:
        s.add(AuditLog(username=username, action=action, entity=entity, entity_id=entity_id, outcome=outcome, detail=_clean(detail)))
        s.commit()
