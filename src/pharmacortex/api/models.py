"""Relational schema (PostgreSQL). Dates are calendar dates of the synthetic world; timestamps are timezone-aware UTC."""
from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ROLES = ("viewer", "analyst", "admin")
TASK_KINDS = ("restock", "supply_shortage", "inventory_discrepancy", "equipment", "supplier_followup", "expiry_review", "other")
TASK_PRIORITIES = ("normal", "high", "urgent")
TASK_STATES = ("open", "in_progress", "done", "cancelled")


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (CheckConstraint("role in ('viewer','analyst','admin')", name="ck_users_role"),)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(64))
    entity: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    outcome: Mapped[str] = mapped_column(String(16), default="ok")
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Location(Base):
    __tablename__ = "locations"
    location_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))


class Supplier(Base):
    __tablename__ = "suppliers"
    supplier_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    lead_mean: Mapped[float] = mapped_column(Float)
    lead_sd: Mapped[float] = mapped_column(Float)


class Medication(Base):
    __tablename__ = "medications"
    med_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(32), index=True)
    shelf_life_days: Mapped[int] = mapped_column(Integer)
    unit_cost: Mapped[float] = mapped_column(Float)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("suppliers.supplier_id"))


class DemandDaily(Base):
    __tablename__ = "demand_daily"
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.location_id"), primary_key=True)
    med_id: Mapped[str] = mapped_column(ForeignKey("medications.med_id"), primary_key=True)
    demanded: Mapped[int] = mapped_column(Integer)
    dispensed: Mapped[int] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("demanded >= 0 and dispensed >= 0 and dispensed <= demanded", name="ck_demand_nonneg"),)


class InventoryBalance(Base):
    __tablename__ = "inventory_balance"
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.location_id"), primary_key=True)
    med_id: Mapped[str] = mapped_column(ForeignKey("medications.med_id"), primary_key=True)
    on_hand: Mapped[int] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("on_hand >= 0", name="ck_inventory_nonneg"),)


class Lot(Base):
    __tablename__ = "lots"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    snapshot_date: Mapped[dt.date] = mapped_column(Date)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.location_id"))
    med_id: Mapped[str] = mapped_column(ForeignKey("medications.med_id"))
    qty: Mapped[int] = mapped_column(Integer)
    expiry: Mapped[dt.date] = mapped_column(Date)
    __table_args__ = (CheckConstraint("qty > 0", name="ck_lot_qty"), Index("ix_lots_snapshot", "snapshot_date", "location_id", "med_id"))


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    po_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.location_id"))
    med_id: Mapped[str] = mapped_column(ForeignKey("medications.med_id"))
    supplier_id: Mapped[str] = mapped_column(ForeignKey("suppliers.supplier_id"))
    order_date: Mapped[dt.date] = mapped_column(Date)
    expected_date: Mapped[dt.date] = mapped_column(Date)
    receipt_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    qty_ordered: Mapped[int] = mapped_column(Integer)
    qty_received: Mapped[int] = mapped_column(Integer, default=0)
    __table_args__ = (CheckConstraint("expected_date >= order_date and (receipt_date is null or receipt_date >= order_date)", name="ck_po_dates"),
                      Index("ix_po_series", "location_id", "med_id", "order_date"))


class StockoutEvent(Base):
    __tablename__ = "stockout_events"
    date: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.location_id"), primary_key=True)
    med_id: Mapped[str] = mapped_column(ForeignKey("medications.med_id"), primary_key=True)
    shortfall: Mapped[int] = mapped_column(Integer)


class WasteEvent(Base):
    __tablename__ = "waste_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    date: Mapped[dt.date] = mapped_column(Date)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.location_id"))
    med_id: Mapped[str] = mapped_column(ForeignKey("medications.med_id"))
    qty: Mapped[int] = mapped_column(Integer)


class ModelVersion(Base):
    __tablename__ = "model_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="candidate")  # candidate | active | retired | rejected
    fingerprint: Mapped[str] = mapped_column(String(64))
    config: Mapped[dict[str, Any]] = mapped_column(JSON)          # JSON config, never a pickle
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON)
    provenance: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    promoted_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    promotion_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    __table_args__ = (UniqueConstraint("name", "version", name="uq_model_name_version"),
                      CheckConstraint("status in ('candidate','active','retired','rejected')", name="ck_model_status"),
                      Index("uq_model_one_active", "name", unique=True, postgresql_where=text("status = 'active'")))


class Recommendation(Base):
    __tablename__ = "recommendations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    as_of: Mapped[dt.date] = mapped_column(Date)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.location_id"))
    med_id: Mapped[str] = mapped_column(ForeignKey("medications.med_id"))
    advised_qty: Mapped[int] = mapped_column(Integer)
    rationale: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="pending")   # pending | accepted | rejected  (advisory only)
    reviewed_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (CheckConstraint("status in ('pending','accepted','rejected')", name="ck_rec_status"),
                      UniqueConstraint("as_of", "location_id", "med_id", name="uq_rec_series_day"))


class AuthThrottle(Base):
    """Recent login failures per source (normalized address or a shared bucket); transient, holds no usernames. See api/throttle.py."""
    __tablename__ = "auth_throttle"
    source: Mapped[str] = mapped_column(String(64), primary_key=True)
    failures: Mapped[int] = mapped_column(Integer)
    window_start: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)
    blocked_until: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (CheckConstraint("failures >= 0", name="ck_auth_throttle_failures"),)


class TaskGrant(Base):
    """Who belongs to a location's team for tasks, and who supervises it. Operator configuration, kept across a reseed, so the location has no foreign key."""
    __tablename__ = "task_grants"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    location_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    supervisor: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)


class Task(Base):
    """A nonclinical operational task. It records coordination only: no state of a task changes inventory, orders or recommendations."""
    __tablename__ = "tasks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.location_id"))
    med_id: Mapped[str | None] = mapped_column(ForeignKey("medications.med_id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(24))
    priority: Mapped[str] = mapped_column(String(8), default="normal")
    title: Mapped[str] = mapped_column(String(120))
    state: Mapped[str] = mapped_column(String(16), default="open")
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    due_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    recommendation_id: Mapped[int | None] = mapped_column(ForeignKey("recommendations.id"), nullable=True)
    po_id: Mapped[str | None] = mapped_column(ForeignKey("purchase_orders.po_id"), nullable=True)
    source_data_date: Mapped[dt.date | None] = mapped_column(Date, nullable=True)     # data date when the task was raised; no figure is copied
    escalated_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    escalated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    escalation_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    acknowledged_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    request_id: Mapped[str] = mapped_column(String(64))     # chosen by the client, so a repeated submission does not create a second task
    request_hash: Mapped[str] = mapped_column(String(64))   # of the whole submission: a repeat must match it exactly
    version: Mapped[int] = mapped_column(Integer, default=1)
    __table_args__ = (UniqueConstraint("created_by", "request_id", name="uq_task_request"),
                      CheckConstraint("state in ('open','in_progress','done','cancelled')", name="ck_task_state"),
                      CheckConstraint("priority in ('normal','high','urgent')", name="ck_task_priority"),
                      CheckConstraint("kind in ('restock','supply_shortage','inventory_discrepancy','equipment','supplier_followup','expiry_review','other')", name="ck_task_kind"),
                      CheckConstraint("length(trim(title)) >= 3", name="ck_task_title"),
                      CheckConstraint("state <> 'in_progress' or owner_id is not null", name="ck_task_owner"),
                      CheckConstraint("recommendation_id is null or po_id is null", name="ck_task_one_source"),
                      CheckConstraint("(escalated_at is null) = (escalated_by is null) and (escalated_at is null) = (escalation_reason is null)", name="ck_task_escalation"),
                      CheckConstraint("(acknowledged_at is null) = (acknowledged_by is null) and (acknowledged_at is null or escalated_at is not null)", name="ck_task_ack"),
                      Index("ix_tasks_location_state", "location_id", "state"), Index("ix_tasks_med_id", "med_id"),
                      Index("ix_tasks_recommendation_id", "recommendation_id"), Index("ix_tasks_po_id", "po_id"))


class TaskEvent(Base):
    """History of a task. The runtime role may add and read events but not change or delete them; they go only with their task (reseed)."""
    __tablename__ = "task_events"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"), index=True)
    at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(16))
    from_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_state: Mapped[str] = mapped_column(String(16))
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    changes: Mapped[str | None] = mapped_column(String(200), nullable=True)      # written by the application: what an update changed


class DiscrepancyResolution(Base):
    """A supervisor's attestation about a completed discrepancy investigation. The runtime role may add and read rows, never change or delete them."""
    __tablename__ = "discrepancy_resolutions"
    __table_args__ = (UniqueConstraint("recorded_by", "request_id", name="uq_resolution_request"), UniqueConstraint("supersedes", name="uq_resolution_supersedes"),
                      UniqueConstraint("id", "task_id", name="uq_resolution_task"),       # so that a replacement can only name a resolution of the same task
                      ForeignKeyConstraint(["supersedes", "task_id"], ["discrepancy_resolutions.id", "discrepancy_resolutions.task_id"], name="fk_resolution_supersedes", ondelete="CASCADE"),
                      CheckConstraint("outcome in ('no_discrepancy','record_error_found','correction_attested','inconclusive')", name="ck_resolution_outcome"),
                      CheckConstraint("length(trim(note)) >= 3", name="ck_resolution_note"),
                      CheckConstraint("outcome <> 'correction_attested' or evidence_ref is not null", name="ck_resolution_evidence"),
                      Index("ix_discrepancy_resolutions_task", "task_id", "id"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("tasks.id", ondelete="CASCADE"))
    task_version: Mapped[int] = mapped_column(Integer)
    outcome: Mapped[str] = mapped_column(String(24))
    note: Mapped[str] = mapped_column(String(500))
    evidence_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    recorded_on_hand: Mapped[int | None] = mapped_column(Integer, nullable=True)       # read from the stock record at the time, not attested by the person
    recorded_as_of: Mapped[dt.date | None] = mapped_column(Date, nullable=True)
    supersedes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    recorded_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    request_id: Mapped[str] = mapped_column(String(64))
    request_hash: Mapped[str] = mapped_column(String(64))


class Handoff(Base):
    """What was unfinished at a location when a shift ended. The runtime role may set only the acknowledgement; a reseed deletes handoffs."""
    __tablename__ = "handoffs"
    __table_args__ = (UniqueConstraint("created_by", "request_id", name="uq_handoff_request"),
                      CheckConstraint("(acknowledged_at is null) = (acknowledged_by is null)", name="ck_handoff_ack"),
                      CheckConstraint("acknowledged_by is null or acknowledged_by <> created_by", name="ck_handoff_other_person"),
                      Index("ix_handoffs_location", "location_id", "id"))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    location_id: Mapped[str] = mapped_column(ForeignKey("locations.location_id"))
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    omitted: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    acknowledged_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    acknowledged_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    request_id: Mapped[str] = mapped_column(String(64))
    request_hash: Mapped[str] = mapped_column(String(64))
