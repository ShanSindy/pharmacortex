import { Link } from "react-router";
import { useApi } from "../useApi";
import type { ExpiryRisk, Overview, StockoutRisk } from "../types";
import { PageHeader, Stat } from "../components/Page";
import { DataTable } from "../components/DataTable";
import { BarCell } from "../components/BarCell";
import { Badge, ErrorBanner, Loading } from "../components/States";

export function OverviewPage() {
  const { data, error, loading, reload } = useApi<Overview>("/overview");
  return (
    <div className="page">
      <PageHeader title="Overview" asOf={data?.as_of}>Current alerts from the deterministic risk models. Probabilities are model estimates on synthetic data.</PageHeader>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data && <Loading />}
      {data && (
        <>
          <section className="stats" aria-label="Key figures">
            <Stat label="Stockout alerts" value={data.stockout_alerts} hint={`7-day probability ≥ ${(data.stockout_alert_threshold * 100).toFixed(0)}%`} />
            <Stat label="Expiry alerts" value={data.expiry_alerts} hint="≥ 5 units likely to expire unsold in 30 days" />
            <Stat label="Units at expiry risk" value={data.expiring_units_30d} unit="units" hint="next 30 days" />
            <Stat label="Series with anomalies" value={data.anomaly_series} hint="last 14 days" />
            <Stat label="Medications · locations" value={`${data.medications} · ${data.locations}`} />
          </section>
          <div className="grid-2">
            <section className="card" aria-labelledby="top-so">
              <h2 id="top-so">Highest stockout risk</h2>
              <DataTable<StockoutRisk> caption="Highest stockout risk, next 7 days" captionHidden rows={data.top_stockout} rowKey={(r) => r.source_id} empty="No series above the alert threshold."
                columns={[
                  { key: "med_id", header: "Medication" }, { key: "location_id", header: "Location" },
                  { key: "p_stockout_7d", header: "P(stockout 7d)", numeric: true, render: (r) => <BarCell value={r.p_stockout_7d} threshold={data.stockout_alert_threshold} /> },
                  { key: "on_hand", header: "On hand", numeric: true }, { key: "pending_orders", header: "Open orders", numeric: true },
                ]} />
              <p><Link to="/risks">All risks</Link></p>
            </section>
            <section className="card" aria-labelledby="top-ex">
              <h2 id="top-ex">Highest expiry risk</h2>
              <DataTable<ExpiryRisk> caption="Highest expiry risk, next 30 days" captionHidden rows={data.top_expiry} rowKey={(r) => r.source_id} empty="No series expected to waste 5 or more units in the next 30 days."
                columns={[
                  { key: "med", header: "Medication" }, { key: "loc", header: "Location" },
                  { key: "expiring_units_30d", header: "Units likely to expire", numeric: true }, { key: "lots_within_30d", header: "Lots expiring", numeric: true },
                ]} />
              <p><Link to="/inventory">Inventory and lots</Link></p>
            </section>
          </div>
          <p className="muted small"><Badge tone="info">Note</Badge> {data.note}</p>
        </>
      )}
    </div>
  );
}
