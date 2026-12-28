"""Deterministic operational risk calculations from data available on or before `as_of`.
No LLM is involved here. Every number the application shows or explains comes from these functions."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

HORIZON_DAYS = 7      # stockout look-ahead
EXPIRY_DAYS = 30      # expiry look-ahead


class FutureAccessError(ValueError):
    """Raised when code asks for data after the snapshot date (leakage guard)."""


DEFAULT_PARAMS = {"so_buffer_days": 0.0, "z": 4.5}


@dataclass
class Snapshot:
    ds: object
    as_of: pd.Timestamp
    params: Any = None

    def __post_init__(self):
        self.as_of = pd.Timestamp(self.as_of)
        self.params = {**DEFAULT_PARAMS, **(self.params or {})}
        d = self.ds
        self._demand = d.demand[d.demand.date <= self.as_of]
        self._inv_hist = d.inventory[d.inventory.date <= self.as_of]
        self._inv = self._inv_hist[self._inv_hist.date == self.as_of]
        self._series = {k: g.set_index("date").demanded for k, g in self._demand.groupby(["location_id", "med_id"])}
        lots = d.lots[d.lots.date <= self.as_of]
        self._lot_date = lots.date.max()
        self._lots = lots[lots.date == self._lot_date]
        po = d.purchase_orders[d.purchase_orders.order_date <= self.as_of].copy()
        received = po.receipt_date.notna() & (po.receipt_date <= self.as_of)
        po.loc[~received, "receipt_date"] = pd.NaT           # receipts after as_of are unknown today
        po.loc[~received, "qty_received"] = 0
        self._po = po
        done = po[po.receipt_date.notna()].assign(lead=lambda x: (x.receipt_date - x.order_date).dt.days)
        self._lead = done.groupby("supplier_id").lead
        self._catalog = d.catalog.set_index("med_id")

    def _guard(self, date: pd.Timestamp) -> None:
        if pd.Timestamp(date) > self.as_of:
            raise FutureAccessError(f"{date} is after snapshot {self.as_of.date()}")

    def forecast_daily(self, loc: str, med: str) -> float:
        s = self._series[(loc, med)]
        return float(s.iloc[-28:].mean())

    def on_hand(self, loc: str, med: str) -> int:
        r = self._inv[(self._inv.location_id == loc) & (self._inv.med_id == med)]
        return int(r.on_hand.iloc[0])

    def lead_stats(self, supplier: str) -> dict:
        g = self._lead.get_group(supplier) if supplier in self._lead.groups else pd.Series(dtype=float)
        if len(g) < 3:
            return {"p50": None, "p90": None, "n": int(len(g))}
        return {"p50": float(g.quantile(0.5)), "p90": float(g.quantile(0.9)), "n": int(len(g))}

    def pipeline(self, loc: str, med: str) -> list[dict]:
        p = self._po[(self._po.location_id == loc) & (self._po.med_id == med) & self._po.receipt_date.isna()]
        return [{"po_id": r.po_id, "qty_ordered": int(r.qty_ordered), "expected_date": r.expected_date.date().isoformat()} for r in p.itertuples()]

    def lots(self, loc: str, med: str) -> list[dict]:
        """Lots as of the last weekly snapshot on/before as_of, rolled forward by actual dispensing is NOT applied: snapshot day == as_of is required."""
        l = self._lots[(self._lots.location_id == loc) & (self._lots.med_id == med)]
        return [{"qty": int(r.qty), "expiry": r.expiry.date().isoformat()} for r in l.itertuples()]

    def missing(self, loc: str, med: str, needs: tuple[str, ...] = ("demand", "inventory")) -> list[str]:
        """Which of the records a calculation needs this series lacks. Callers leave such a series out and say so; it is unknown, never "not at risk"."""
        have = {"demand": (loc, med) in self._series, "inventory": bool(((self._inv.location_id == loc) & (self._inv.med_id == med)).any())}
        return [n for n in needs if not have[n]]

    # ---- risk flags -------------------------------------------------------------------------
    def stockout_risk(self, loc: str, med: str) -> dict:
        f = self.forecast_daily(loc, med); oh = self.on_hand(loc, med)
        sup = self._catalog.loc[med, "supplier_id"]; lead = self.lead_stats(sup)
        pending = self.pipeline(loc, med)
        arriving = sum(p["qty_ordered"] for p in pending if pd.Timestamp(p["expected_date"]) <= self.as_of + pd.Timedelta(days=HORIZON_DAYS))
        overdue = sum(1 for p in pending if pd.Timestamp(p["expected_date"]) < self.as_of)
        cover = oh / f if f > 0 else float("inf")
        waits = [(pd.Timestamp(p["expected_date"]) - self.as_of).days for p in pending if pd.Timestamp(p["expected_date"]) >= self.as_of]
        # time until stock can next be replenished: the soonest on-time order, else a new order's p90 lead time
        wait = max(1, min(waits)) if waits else (lead["p90"] or 5.0)
        projected = oh + arriving - f * HORIZON_DAYS
        if overdue: projected = oh - f * HORIZON_DAYS
        at_risk = bool(cover < wait + self.params["so_buffer_days"] and projected < f * self.params["so_buffer_days"] + 1e-9 or projected < 0)
        return {"loc": loc, "med": med, "on_hand": oh, "forecast_daily": round(f, 2), "days_of_cover": round(cover, 1) if np.isfinite(cover) else None,
                "pending_orders": len(pending), "overdue_orders": overdue, "lead_p90_days": lead["p90"], "projected_end_units": round(projected, 1),
                "at_risk": at_risk, "next_replenishment_days": wait, "source_id": f"risk:{loc}:{med}:{self.as_of.date()}"}

    def expiry_risk(self, loc: str, med: str) -> dict:
        f = self.forecast_daily(loc, med)
        lots = sorted(self.lots(loc, med), key=lambda x: x["expiry"]); expiring = 0.0
        cum_demand_before = 0.0
        # FEFO: lots consume earliest-expiring first; demand available up to a lot's expiry date is f * days_to_expiry (shared across lots)
        for lot in lots:
            days = (pd.Timestamp(lot["expiry"]) - self.as_of).days
            if days > EXPIRY_DAYS: break
            demand_until = f * max(days, 0)
            can_sell = max(0.0, demand_until - cum_demand_before)
            sell = min(lot["qty"], can_sell); cum_demand_before += sell
            expiring += lot["qty"] - sell
        return {"loc": loc, "med": med, "expiring_units_30d": int(round(expiring)), "lots_within_30d": sum(1 for l in lots if (pd.Timestamp(l["expiry"]) - self.as_of).days <= EXPIRY_DAYS),
                "at_risk": expiring >= 5, "source_id": f"expiry:{loc}:{med}:{self.as_of.date()}"}

    def anomalies(self, loc: str, med: str, lookback: int = 14) -> list[dict]:
        s = self._series[(loc, med)]
        base = s.iloc[-(lookback + 56):-lookback]; med_ = base.median()
        mad = max(float((base - base.median()).abs().median()) * 1.4826, float(np.sqrt(max(med_, 1.0))))  # Poisson-aware scale
        out = []
        for d, v in s.iloc[-lookback:].items():
            z = (v - med_) / mad
            if z > self.params["z"]: out.append({"date": d.date().isoformat(), "kind": "spike", "units": int(v), "baseline": round(float(med_), 1)})
            elif v == 0 and med_ >= 4: out.append({"date": d.date().isoformat(), "kind": "outage", "units": 0, "baseline": round(float(med_), 1)})
        return out

    def location_flags(self, loc: str) -> dict:
        meds = list(self._catalog.index)
        gone = [m for m in meds if self.missing(loc, m)]
        with_demand = [m for m in meds if not self.missing(loc, m, ("demand",))]
        so = [r for m in meds if m not in gone and (r := self.stockout_risk(loc, m))["at_risk"]]
        ex = [r for m in with_demand if (r := self.expiry_risk(loc, m))["at_risk"]]
        an = [{"loc": loc, "med": m, "events": a, "source_id": f"anomaly:{loc}:{m}:{self.as_of.date()}"} for m in with_demand if (a := self.anomalies(loc, m))]
        return {"as_of": self.as_of.date().isoformat(), "location": loc, "stockout": so, "expiry": ex, "anomaly": an, **({"unavailable": gone} if gone else {})}


def anomaly_isolation_forest(ds, as_of, loc: str, med: str, contamination: float = 0.02, lookback: int = 14) -> list[str]:
    """Comparison detector (unsupervised ML): IsolationForest on rolling features; used only for benchmarking."""
    s = ds.demand[(ds.demand.date <= as_of) & (ds.demand.location_id == loc) & (ds.demand.med_id == med)].set_index("date").demanded
    X = pd.DataFrame({"v": s, "ratio": s / (s.rolling(28, min_periods=7).median().shift(1).clip(lower=1)), "dow": s.index.dayofweek}).dropna()
    m = IsolationForest(n_estimators=100, contamination=contamination, random_state=0).fit(X.iloc[:-lookback])
    flag = m.predict(X.iloc[-lookback:]) == -1
    return [d.date().isoformat() for d in X.index[-lookback:][flag]]


def evaluate_risk(ds, as_ofs: list[pd.Timestamp], params: dict | None = None, with_iforest: bool = True) -> dict:
    """Score flags against simulated outcomes AFTER as_of (stockout within 7d, waste within 30d) and injected anomaly labels."""
    tp = fp = fn = 0; etp = efp = efn = 0; atp = afp = afn = 0; itp = ifp = ifn = 0
    so = ds.stockouts.groupby(["location_id", "med_id"]).date.apply(list).to_dict(); wa = ds.waste.groupby(["location_id", "med_id"]).date.apply(list).to_dict()
    labels = ds.truth["anomalies"]
    for as_of in as_ofs:
        snap = Snapshot(ds, as_of, params)
        for loc in ds.locations.location_id:
            fl = snap.location_flags(loc)
            flagged_so = {r["med"] for r in fl["stockout"]}; flagged_ex = {r["med"] for r in fl["expiry"]}
            for med in ds.catalog.med_id:
                h = as_of + pd.Timedelta(days=HORIZON_DAYS); e = as_of + pd.Timedelta(days=EXPIRY_DAYS)
                t_so = any(as_of < d <= h for d in so.get((loc, med), [])); t_ex = any(as_of < d <= e for d in wa.get((loc, med), []))
                tp += (med in flagged_so) and t_so; fp += (med in flagged_so) and not t_so; fn += (med not in flagged_so) and t_so
                etp += (med in flagged_ex) and t_ex; efp += (med in flagged_ex) and not t_ex; efn += (med not in flagged_ex) and t_ex
                win = {d for d in pd.date_range(as_of - pd.Timedelta(days=13), as_of).date.astype(str)}
                truth = set(labels[(labels.location_id == loc) & (labels.med_id == med)].date.dt.date.astype(str)) & win
                det = {e_["date"] for r in fl["anomaly"] if r["med"] == med for e_ in r["events"]}
                atp += len(det & truth); afp += len(det - truth); afn += len(truth - det)
                iso = set(anomaly_isolation_forest(ds, as_of, loc, med)) if with_iforest else set()
                itp += len(iso & truth); ifp += len(iso - truth); ifn += len(truth - iso)
    pr = lambda a, b, c: {"precision": a / max(a + b, 1), "recall": a / max(a + c, 1), "tp": a, "fp": b, "fn": c}  # noqa: E731
    return {"stockout_7d": pr(tp, fp, fn), "expiry_30d": pr(etp, efp, efn), "anomaly_robust_mad": pr(atp, afp, afn), "anomaly_isolation_forest": pr(itp, ifp, ifn)}
