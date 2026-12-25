"""Data access: SQL -> the analytical Dataset used by the forecasting and risk code (DB is the source of truth)."""
from __future__ import annotations

import datetime as dt
import zlib
from typing import Any

import pandas as pd
from sqlalchemy import func, insert, select, text
from sqlalchemy.orm import Session

from ..synth import Dataset
from . import models as m

CHUNK = 5000
REGISTRATION_LOCK_CLASS = 0x4D56   # first key of the advisory lock taken while a model version number is allocated


def lock_model_registration(session: Session, name: str) -> None:
    """Serialize version allocation for one model name until the transaction ends. Row locks cannot do this: a name with no versions
    yet has no row to lock. The second key is derived from the name with CRC-32 (stable across PostgreSQL versions); a collision between
    two names only makes them wait for each other. Registration takes no other lock, so no lock ordering issue arises."""
    key = zlib.crc32(name.encode()) - 2**31   # int4 range
    session.execute(text("select pg_advisory_xact_lock(:c, :k)"), {"c": REGISTRATION_LOCK_CLASS, "k": key})


def next_model_version(session: Session, name: str) -> int:
    """Next version number for `name`, allocated under the registration lock; the caller must insert and commit in the same transaction."""
    lock_model_registration(session, name)
    return (session.scalar(select(func.max(m.ModelVersion.version)).where(m.ModelVersion.name == name)) or 0) + 1


def _bulk(session: Session, model: Any, rows: list[dict]) -> None:
    for i in range(0, len(rows), CHUNK):
        session.execute(insert(model), rows[i:i + CHUNK])


def clear_data(session: Session) -> None:
    session.execute(text("lock table tasks, handoffs in exclusive mode"))   # waits for changes in progress, and none can start, until the reseed commits
    for t in ("handoffs", "tasks", "recommendations", "waste_events", "stockout_events", "purchase_orders", "lots", "inventory_balance", "demand_daily", "medications", "suppliers", "locations"):
        session.execute(text(f"delete from {t}"))


def import_dataset(session: Session, ds: Dataset) -> dict[str, int]:
    """Replace operational data with a synthetic dataset (single transaction)."""
    clear_data(session)
    _bulk(session, m.Location, [{"location_id": r.location_id, "name": r.name} for r in ds.locations.itertuples()])
    _bulk(session, m.Supplier, [{"supplier_id": r.supplier_id, "lead_mean": r.lead_mean, "lead_sd": r.lead_sd} for r in ds.suppliers.itertuples()])
    _bulk(session, m.Medication, [{"med_id": r.med_id, "name": r.name, "category": r._3, "shelf_life_days": int(r.shelf_life_days), "unit_cost": float(r.unit_cost),
                                   "supplier_id": r.supplier_id} for r in ds.catalog.itertuples()])
    _bulk(session, m.DemandDaily, [{"date": r.date.date(), "location_id": r.location_id, "med_id": r.med_id, "demanded": int(r.demanded), "dispensed": int(r.dispensed)} for r in ds.demand.itertuples()])
    _bulk(session, m.InventoryBalance, [{"date": r.date.date(), "location_id": r.location_id, "med_id": r.med_id, "on_hand": int(r.on_hand)} for r in ds.inventory.itertuples()])
    _bulk(session, m.Lot, [{"snapshot_date": r.date.date(), "location_id": r.location_id, "med_id": r.med_id, "qty": int(r.qty), "expiry": r.expiry.date()} for r in ds.lots.itertuples()])
    po = ds.purchase_orders
    _bulk(session, m.PurchaseOrder, [{"po_id": str(r.po_id), "location_id": r.location_id, "med_id": r.med_id, "supplier_id": r.supplier_id, "order_date": pd.Timestamp(r.order_date).date(),
                                      "expected_date": pd.Timestamp(r.expected_date).date(), "receipt_date": None if pd.isna(r.receipt_date) else pd.Timestamp(r.receipt_date).date(),
                                      "qty_ordered": int(r.qty_ordered), "qty_received": int(r.qty_received)} for r in po.itertuples()])
    _bulk(session, m.StockoutEvent, [{"date": r.date.date(), "location_id": r.location_id, "med_id": r.med_id, "shortfall": int(r.shortfall)} for r in ds.stockouts.itertuples()])
    _bulk(session, m.WasteEvent, [{"date": r.date.date(), "location_id": r.location_id, "med_id": r.med_id, "qty": int(r.qty)} for r in ds.waste.itertuples()])
    return {"demand_rows": len(ds.demand), "lots_rows": len(ds.lots), "purchase_orders": len(po)}


def load_dataset(session: Session) -> Dataset:
    conn = session.connection()
    q = lambda sql: pd.read_sql(text(sql), conn)  # noqa: E731
    d = lambda df, *cols: df.assign(**{c: pd.to_datetime(df[c]) for c in cols})  # noqa: E731
    cat = q("select m.med_id, m.name, m.category as class, m.shelf_life_days, m.unit_cost, m.supplier_id from medications m order by m.med_id")
    po = d(q("select * from purchase_orders order by po_id"), "order_date", "expected_date", "receipt_date")
    return Dataset(cat, q("select location_id, name from locations order by 1"), q("select * from suppliers order by 1"),
                   d(q("select * from demand_daily order by date"), "date"), d(q("select * from inventory_balance order by date"), "date"),
                   d(q("select snapshot_date as date, location_id, med_id, qty, expiry from lots"), "date", "expiry"), po,
                   d(q("select * from stockout_events"), "date"), d(q("select date, location_id, med_id, qty from waste_events"), "date"), {})


def data_signature(session: Session) -> tuple:
    """A cheap summary of the loaded data, to notice that the database changed since a process read it: a reload gets new lot ids, and most corrections change a total.
    An edit that leaves every one of these unchanged is not detected."""
    return tuple(session.execute(select(
        select(func.max(m.InventoryBalance.date)).scalar_subquery(), select(func.sum(m.InventoryBalance.on_hand)).scalar_subquery(),
        select(func.count()).select_from(m.DemandDaily).scalar_subquery(), select(func.sum(m.DemandDaily.demanded)).scalar_subquery(),
        select(func.max(m.Lot.id)).scalar_subquery(), select(func.sum(m.Lot.qty)).scalar_subquery(),
        select(func.count()).select_from(m.PurchaseOrder).scalar_subquery(), select(func.sum(m.PurchaseOrder.qty_received)).scalar_subquery())).one())


def data_as_of(session: Session) -> dt.date | None:
    return session.scalar(select(m.InventoryBalance.date).order_by(m.InventoryBalance.date.desc()).limit(1))
