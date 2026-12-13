"""Append-only operational audit records, written in their own transaction so failures are recorded even if the request rolls back."""
from __future__ import annotations

from typing import Any

from . import db
from .models import AuditLog

SENSITIVE = {"password", "token", "authorization", "secret"}


def _clean(detail: dict[str, Any]) -> dict[str, Any]:
    return {k: ("***" if k.lower() in SENSITIVE else v) for k, v in detail.items()}


def record(username: str | None, action: str, entity: str | None = None, entity_id: str | None = None, outcome: str = "ok", **detail: Any) -> None:
    with db.session() as s:
        s.add(AuditLog(username=username, action=action, entity=entity, entity_id=entity_id, outcome=outcome, detail=_clean(detail)))
        s.commit()
