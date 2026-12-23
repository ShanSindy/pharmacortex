import { useState } from "react";
import { useApi } from "../useApi";
import type { ExpiryRisk, StockoutRisk, UnavailableSeries } from "../types";
import { LocationSelect, PageHeader, qs } from "../components/Page";
import { DataTable } from "../components/DataTable";
import { BarCell } from "../components/BarCell";
import { Badge, ErrorBanner, Loading } from "../components/States";

export default function RisksPage() {
  const [loc, setLoc] = useState("");
  const [onlyAlerts, setOnlyAlerts] = useState(false);
  const so = useApi<{ as_of: string; threshold: number; items: StockoutRisk[]; unavailable?: UnavailableSeries[] }>(`/risks/stockout${qs({ location: loc, limit: 100 })}`);
  const ex = useApi<{ as_of: string; items: ExpiryRisk[] }>(`/risks/expiry${qs({ location: loc })}`);
  const th = so.data?.threshold ?? 0;
  const rows = (so.data?.items ?? []).filter((r) => !onlyAlerts || r.alert);
  const gone = so.data?.unavailable ?? [];
  return (
    <div className="page">
      <PageHeader title="Stockout and expiry risk" asOf={so.data?.as_of}>
        Stockout: estimated probability that a series runs out within 7 days (simulation using the forecast, on-hand stock and open orders).
        On the test window about 1 in 4–5 alerts preceded a real stockout; see Models and evaluation.
      </PageHeader>
      <div className="toolbar">
        <LocationSelect value={loc} onChange={setLoc} />
        <label className="check"><input type="checkbox" checked={onlyAlerts} onChange={(e) => setOnlyAlerts(e.target.checked)} /> Only alerts</label>
      </div>
      {gone.length > 0 && (
        <p role="status" className="card">
          {gone.length} series could not be assessed, so their risk is unknown, not low:{" "}
          {gone.map((u) => `${u.med_id} at ${u.location_id} (no ${u.missing.join(" or ")} records)`).join(", ")}.
        </p>
      )}
      <section className="card" aria-labelledby="so-h">
        <h2 id="so-h">Stockout risk, next 7 days</h2>
        {so.error && <ErrorBanner message={so.error} onRetry={so.reload} />}
        {so.loading && !so.data && <Loading />}
        {so.data && (
          <>
            <p className="muted small">Alert threshold {(th * 100).toFixed(0)}% (chosen on validation data). The marker on each bar shows the threshold.</p>
            <DataTable<StockoutRisk> caption="Stockout risk ranking" captionHidden rows={rows} rowKey={(r) => r.source_id} empty="No series match." columns={[
              { key: "med_id", header: "Medication" }, { key: "location_id", header: "Location" },
              { key: "p_stockout_7d", header: "P(stockout 7d)", numeric: true, render: (r) => <BarCell value={r.p_stockout_7d} threshold={th} /> },
              { key: "alert", header: "Alert", sortValue: (r) => (r.alert ? 1 : 0), render: (r) => (r.alert ? <Badge tone="critical">alert</Badge> : <span className="muted">—</span>) },
              { key: "on_hand", header: "On hand", numeric: true }, { key: "forecast_daily", header: "Forecast / day", numeric: true },
              { key: "pending_orders", header: "Open orders", numeric: true },
            ]} />
          </>
        )}
      </section>
      <section className="card" aria-labelledby="ex-h">
        <h2 id="ex-h">Expiry risk, next 30 days</h2>
        <p className="muted small">Units expected to expire before they can be dispensed at the forecast demand rate (first-expiry-first-out).</p>
        {ex.error && <ErrorBanner message={ex.error} onRetry={ex.reload} />}
        {ex.loading && !ex.data && <Loading />}
        {ex.data && (
          <DataTable<ExpiryRisk> caption="Expiry risk" captionHidden rows={ex.data.items} rowKey={(r) => r.source_id} empty="No series expected to waste 5 or more units in the next 30 days." columns={[
            { key: "med", header: "Medication" }, { key: "loc", header: "Location" }, { key: "expiring_units_30d", header: "Units likely to expire", numeric: true }, { key: "lots_within_30d", header: "Lots expiring", numeric: true },
          ]} />
        )}
      </section>
    </div>
  );
}
