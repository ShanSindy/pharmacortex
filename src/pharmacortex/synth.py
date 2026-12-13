"""Synthetic pharmacy data generator (seeded, deterministic). Not real data; no patient-level records.

Simulates 3 locations x 30 medications over 730 days: seasonal/weekly demand, supplier lead-time variability,
supply disruptions, an (s, S) reorder policy, FEFO lots with expiry, stockouts (lost sales), waste, and labelled
injected demand anomalies. Ground truth is returned separately and never given to forecasting/risk code."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

START = pd.Timestamp("2025-01-01")
DAYS = 730
CLASSES = {  # class -> (winter amplitude, base-demand range)
    "chronic": (0.0, (14, 40)), "antibiotic": (0.25, (6, 18)), "respiratory": (0.8, (5, 25)),
    "analgesic": (0.1, (10, 30)), "allergy": (-0.5, (4, 14)), "gi": (0.05, (5, 15)),
}


@dataclass
class Dataset:
    catalog: pd.DataFrame
    locations: pd.DataFrame
    suppliers: pd.DataFrame
    demand: pd.DataFrame            # date, location_id, med_id, demanded, dispensed
    inventory: pd.DataFrame         # date, location_id, med_id, on_hand (end of day)
    lots: pd.DataFrame              # end-of-day lot snapshots: date, location_id, med_id, qty, expiry
    purchase_orders: pd.DataFrame   # po_id, location_id, med_id, supplier_id, order_date, expected_date, receipt_date, qty_ordered, qty_received
    stockouts: pd.DataFrame         # date, location_id, med_id, shortfall
    waste: pd.DataFrame             # date, location_id, med_id, qty
    truth: dict = field(default_factory=dict)  # anomaly labels, disruption windows (evaluation only)


def _catalog(rng: np.random.Generator, n: int = 30) -> pd.DataFrame:
    rows = []
    names = list(CLASSES)
    for i in range(n):
        cls = names[i % len(names)]
        lo, hi = CLASSES[cls][1]
        rows.append({"med_id": f"MED-{i + 1:03d}", "name": f"Synthetic {cls.title()} {i + 1:02d}", "class": cls,
                     "base_daily": float(rng.uniform(lo, hi)), "winter_amp": CLASSES[cls][0],
                     "trend_per_year": float(rng.normal(0.03, 0.04)), "shelf_life_days": int(rng.choice([60, 90, 120, 240, 365])),
                     "unit_cost": round(float(rng.uniform(0.4, 25)), 2), "supplier_id": f"SUP-{int(rng.integers(1, 5))}"})
    return pd.DataFrame(rows)


def _slow_movers(seed: int, start_index: int, n: int) -> pd.DataFrame:
    """Intermittent, lumpy specialty items. Own RNG stream so core series are unchanged when n changes."""
    g = np.random.default_rng([seed, 991])
    rows = [{"med_id": f"MED-{start_index + i + 1:03d}", "name": f"Synthetic Specialty {i + 1:02d}", "class": "specialty",
             "base_daily": float(g.uniform(0.15, 1.2)), "winter_amp": 0.0, "trend_per_year": float(g.normal(0.0, 0.05)),
             "shelf_life_days": int(g.choice([90, 120, 240])), "unit_cost": round(float(g.uniform(20, 180)), 2),
             "supplier_id": f"SUP-{int(g.integers(1, 5))}"} for i in range(n)]
    return pd.DataFrame(rows)


def generate(seed: int = 2026, n_meds: int = 30, days: int = DAYS, slow_movers: int = 0) -> Dataset:
    """slow_movers: extra intermittent/lumpy 'specialty' items appended after the core catalog (v2 dataset profile)."""
    rng = np.random.default_rng(seed)
    catalog = _catalog(rng, n_meds)
    if slow_movers:
        catalog = pd.concat([catalog, _slow_movers(seed, n_meds, slow_movers)], ignore_index=True)
    true_means: dict = {}
    policy: dict = {}
    locations = pd.DataFrame({"location_id": ["LOC-A", "LOC-B", "LOC-C"], "name": ["Synthetic Central", "Synthetic Eastside", "Synthetic Rural"],
                              "scale": [1.0, 0.7, 0.35]})
    suppliers = pd.DataFrame({"supplier_id": [f"SUP-{i}" for i in range(1, 5)], "lead_mean": [2.0, 3.0, 4.5, 6.0], "lead_sd": [0.5, 1.0, 1.5, 2.5]})
    dates = pd.date_range(START, periods=days)
    # supply disruptions: per supplier, 2 windows of 10-18 days with 3x lead time and 60% fill rate
    disruptions = []
    for sid in suppliers.supplier_id:
        for _ in range(2):
            s = int(rng.integers(60, days - 40)); disruptions.append({"supplier_id": sid, "start": dates[s], "end": dates[min(days - 1, s + int(rng.integers(10, 18)))]})
    disruptions = pd.DataFrame(disruptions)
    dow_f = np.array([1.15, 1.1, 1.05, 1.0, 1.0, 0.7, 0.55])  # Mon..Sun

    demand_rows: list = []; inv_rows: list = []; lot_rows: list = []; po_rows: list = []; so_rows: list = []; waste_rows: list = []; anomalies: list = []
    doy = dates.dayofyear.to_numpy(); dow = dates.day_of_week.to_numpy()
    po_id = 0
    for _, m in catalog.iterrows():
        sup = suppliers.set_index("supplier_id").loc[m.supplier_id]
        for _, loc in locations.iterrows():
            season = 1 + m.winter_amp * np.cos(2 * np.pi * (doy - 20) / 365.25)  # winter peak
            mean = m.base_daily * loc.scale * np.clip(season, 0.2, None) * dow_f[dow] * (1 + m.trend_per_year * np.arange(days) / 365)
            mean = np.clip(mean, 0.05, None)
            true_means[(loc.location_id, m.med_id)] = mean.copy()
            if m["class"] == "specialty":  # gamma-mixed Poisson: bursty orders, many zero days
                demanded = rng.poisson(mean * rng.gamma(0.4, 1 / 0.4, size=days)).astype(float)
            else:
                demanded = rng.poisson(mean).astype(float)
            # injected anomalies (~1.2% of days): spikes (x3-5) and zero-outage days (data/dispensing outage)
            label = np.zeros(days, dtype=object); label[:] = ""
            for d in rng.choice(np.arange(45, days), size=max(1, int(days * 0.012)), replace=False):
                if rng.random() < 0.7:
                    demanded[d] = max(demanded[d] * rng.uniform(3, 5), mean[d] + 8); label[d] = "spike"
                else:
                    demanded[d] = 0; label[d] = "outage"
            # inventory simulation (s, S) with FEFO lots
            lead_m = sup.lead_mean; s_lvl = mean[:30].mean() * (lead_m + 4 + 2 * sup.lead_sd) ; S_lvl = s_lvl + mean[:30].mean() * 12
            policy[(loc.location_id, m.med_id)] = (float(s_lvl), float(S_lvl))
            lots: deque = deque([[int(S_lvl), dates[0] + pd.Timedelta(days=int(m.shelf_life_days * rng.uniform(0.35, 0.9)))]])
            pending: list = []  # (arrival_date, qty, po_id)
            for t, day in enumerate(dates):
                # receipts
                for p in [p for p in pending if p[0] <= day]:
                    pending.remove(p)
                    qty = p[1]; lots.append([qty, day + pd.Timedelta(days=int(m.shelf_life_days * rng.uniform(0.35, 0.9)))])
                    po_rows[p[2]]["receipt_date"] = day; po_rows[p[2]]["qty_received"] = qty
                # expiry
                kept: deque = deque()
                for q, e in lots:
                    if e <= day and q > 0: waste_rows.append((day, loc.location_id, m.med_id, q))
                    elif q > 0: kept.append([q, e])
                lots = deque(sorted(kept, key=lambda x: x[1]))
                # dispense FEFO
                need = int(demanded[t]); got = 0
                for lot in lots:
                    take = min(lot[0], need - got); lot[0] -= take; got += take
                    if got >= need: break
                lots = deque([l for l in lots if l[0] > 0])
                if got < need: so_rows.append((day, loc.location_id, m.med_id, need - got))
                on_hand = sum(q for q, _ in lots); position = on_hand + sum(p[1] for p in pending)
                if position <= s_lvl:
                    disr = disruptions[(disruptions.supplier_id == m.supplier_id) & (disruptions.start <= day) & (disruptions.end >= day)]
                    f = 3.0 if len(disr) else 1.0
                    lead = max(1, int(round(rng.normal(lead_m * f, sup.lead_sd * f))))
                    qty = int(S_lvl - position); fill = 0.6 if len(disr) else 1.0
                    arrive = day + pd.Timedelta(days=lead)
                    po_rows.append({"po_id": f"PO-{po_id:06d}", "location_id": loc.location_id, "med_id": m.med_id, "supplier_id": m.supplier_id,
                                    "order_date": day, "expected_date": day + pd.Timedelta(days=int(round(lead_m))), "receipt_date": pd.NaT,
                                    "qty_ordered": qty, "qty_received": 0})
                    pending.append((arrive, int(qty * fill), len(po_rows) - 1)); po_id += 1
                demand_rows.append((day, loc.location_id, m.med_id, int(demanded[t]), got))
                inv_rows.append((day, loc.location_id, m.med_id, on_hand))
                if t % 7 == 6 or t == days - 1:
                    for q, e in lots: lot_rows.append((day, loc.location_id, m.med_id, q, e))
            for d in np.nonzero(label)[0]:
                anomalies.append({"date": dates[d], "location_id": loc.location_id, "med_id": m.med_id, "kind": label[d]})
    cols = lambda r, c: pd.DataFrame(r, columns=c)  # noqa: E731
    return Dataset(catalog, locations, suppliers, cols(demand_rows, ["date", "location_id", "med_id", "demanded", "dispensed"]),
                   cols(inv_rows, ["date", "location_id", "med_id", "on_hand"]), cols(lot_rows, ["date", "location_id", "med_id", "qty", "expiry"]),
                   pd.DataFrame(po_rows), cols(so_rows, ["date", "location_id", "med_id", "shortfall"]), cols(waste_rows, ["date", "location_id", "med_id", "qty"]),
                   {"anomalies": pd.DataFrame(anomalies), "disruptions": disruptions, "seed": seed, "demand_mean": true_means, "policy": policy})


def split_dates(days: int = DAYS, train: float = 0.70, val: float = 0.15):
    """Chronological split boundaries (first day of val, first day of test)."""
    return START + pd.Timedelta(days=int(days * train)), START + pd.Timedelta(days=int(days * (train + val)))
