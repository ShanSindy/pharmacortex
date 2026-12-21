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
