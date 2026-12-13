"""Data access: SQL -> the analytical Dataset used by the forecasting and risk code (DB is the source of truth)."""
from __future__ import annotations

import datetime as dt
from typing import Any

import pandas as pd
from sqlalchemy import insert, select, text
from sqlalchemy.orm import Session

from ..synth import Dataset
from . import models as m

CHUNK = 5000


def _bulk(session: Session, model: Any, rows: list[dict]) -> None:
    for i in range(0, len(rows), CHUNK):
        session.execute(insert(model), rows[i:i + CHUNK])


def clear_data(session: Session) -> None:
    for t in ("recommendations", "waste_events", "stockout_events", "purchase_orders", "lots", "inventory_balance", "demand_daily", "medications", "suppliers", "locations"):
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


def data_as_of(session: Session) -> dt.date | None:
    return session.scalar(select(m.InventoryBalance.date).order_by(m.InventoryBalance.date.desc()).limit(1))
