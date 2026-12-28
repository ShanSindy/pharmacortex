import { Link } from "react-router";
import { useApi } from "../useApi";
import { useMembership, useScoped } from "../useMembership";
import type { ExpiryRisk, Overview, RecordAttention, ReviewQueue, StockoutRisk } from "../types";
import { PageHeader, Stat } from "../components/Page";
import { DataTable } from "../components/DataTable";
import { BarCell } from "../components/BarCell";
import { ForecastReliability } from "../components/ForecastReliability";
import { sortKey } from "../components/GuidedQuery";
import { Badge, ErrorBanner, Loading } from "../components/States";

const QUEUE_LABEL: Record<string, string> = { ready: "Ready", ready_with_warnings: "Ready with limitations", not_ready: "Not ready", not_assessed: "Not assessed", no_evidence: "No readiness evidence", unreadable: "Readiness unreadable" };
const QUEUE_TONE: Record<string, "ok" | "warning" | "critical" | "neutral"> = { ready: "ok", ready_with_warnings: "warning", not_ready: "critical", not_assessed: "warning", no_evidence: "neutral", unreadable: "warning" };

function ReviewQueueCard({ q }: { q: ReviewQueue }) {
  const rows = Object.entries(q.by_readiness).filter(([, n]) => n > 0);
  return (
    <section className="card" aria-labelledby="rq">
      <h2 id="rq">Recommendations waiting for review</h2>
      {q.pending === 0 ? <p>Nothing is waiting for review.</p> : (
        <>
          <p><strong className="num">{q.pending}</strong>{q.truncated ? "+" : ""} pending, grouped by the data-readiness evidence stored when each was created. Readiness is a report on the inputs; every recommendation still needs a person's review.</p>
          <ul className="plain">{rows.map(([k, n]) => <li key={k}><Badge tone={QUEUE_TONE[k] ?? "neutral"}>{QUEUE_LABEL[k] ?? k}</Badge> <span className="num">{n}</span></li>)}</ul>
          {q.by_readiness.no_evidence > 0 && <p className="muted small">Recommendations without readiness evidence were created before it was stored; they are not assumed to be ready.</p>}
        </>
      )}
      <p><Link to="/recommendations">Open the review queue</Link></p>
    </section>
  );
}

const lookup = (category: string, location?: string, days?: number) => `/assistant?lookup=${category}${location ? `&location=${location}` : ""}${days ? `&days=${days}` : ""}`;

type LocationRecords = RecordAttention["locations"][number];
type SupplierRecords = RecordAttention["suppliers"][number];

function Records({ r }: { r: RecordAttention }) {
  const d = r.dates;
  const counted = (n: number, of: number, category: string, location: string, what: string) => of === 0 ? "—"
    : <Link to={lookup(category, location)} aria-label={`${location}: ${what}, ${n} of ${of}`}>{n} of {of}</Link>;
  return (
    <section className="card" aria-labelledby="records">
      <h2 id="records">Records, waste and suppliers</h2>
      <p>Newest records at any location: stock {d.inventory ?? "none"}; demand {d.latest_demand ?? "none"}; lot count {d.lot_snapshot ?? "never"}; purchase order {d.latest_order ?? "none"}.</p>
      <p className="muted small">Figures a record gap affects are left out elsewhere, not treated as zero. No level here is judged good or bad.</p>
      <DataTable<LocationRecords> caption={`Records and recorded waste by location; waste over ${r.window_days.waste} days`} rows={r.locations} rowKey={(x) => x.location_id} empty="No locations."
        columns={[
          { key: "location_id", header: "Location" },
          { key: "with_record_gaps", header: "Medications with a record gap", numeric: true, render: (x) => counted(x.with_record_gaps, r.medications, "completeness", x.location_id, "medications with a record gap"), sortValue: (x) => x.with_record_gaps },
          { key: "stock_without_lot_record", header: "Stock not covered by lot records, today or when counted", numeric: true, sortValue: (x) => x.stock_without_lot_record,
            render: (x) => counted(x.stock_without_lot_record, x.lots_checked, "completeness", x.location_id, "stock not covered by lot records") },
          { key: "waste_units", header: "Recorded expiry waste, units", numeric: true, sortValue: (x) => x.waste_units,
            render: (x) => <Link to={lookup("waste", x.location_id, r.window_days.waste)} aria-label={`${x.location_id}: recorded expiry waste, ${x.waste_units || "none recorded"}`}>{x.waste_units || "none recorded"}</Link> },
          { key: "waste_cost", header: "At catalogue price", numeric: true },
        ]} />
      <DataTable<SupplierRecords> caption={`Orders that fell due in the last ${r.window_days.supplier} days, all locations`} rows={r.suppliers} rowKey={(x) => x.supplier_id} empty="No suppliers."
        columns={[
          { key: "supplier_id", header: "Supplier" }, { key: "due", header: "Due", numeric: true },
          { key: "on_time_share", header: "Received by expected date", numeric: true, render: (x) => x.on_time_share ?? "—", sortValue: (x) => sortKey(x.on_time_share) },
          { key: "not_received", header: "No receipt yet", numeric: true },
          { key: "fill", header: "Quantity received, of ordered on received orders", numeric: true, render: (x) => x.fill ?? "—", sortValue: (x) => sortKey(x.fill) },
        ]} />
      <ul className="muted small">{r.notes.map((n) => <li key={n}>{n}</li>)}</ul>
      <p><Link to={lookup("supplier", undefined, r.window_days.supplier)}>Supplier lead times</Link> · <Link to="/models">Forecast results against recorded demand</Link></p>
    </section>
  );
}

/** What people have recorded, as of now; kept apart from the model figures above it, which are as of the data date. */
function RecordedWork() {
  const who = useMembership();
  const escalated = useScoped<{ total: number; locations: string[] }>("/tasks?escalated=true&page_size=1", who);
  const overdue = useScoped<{ total: number; locations: string[] }>("/tasks?overdue=true&page_size=1", who);
  const unread = useScoped<{ total: number; locations: string[] }>("/handoffs?pending=true&page_size=1", who);
  const said = (r: typeof escalated) => (r.error || who.error ? "unavailable" : r.data ? r.data.total : "loading");
  const nowhere = who.data?.locations.length === 0;
  return (
    <section className="card" aria-labelledby="work">
      <h2 id="work">Recorded work</h2>
      {nowhere ? <p>You are not a member of any location's task team, so no recorded work is shown to you.</p> : (
        <>
          <ul className="plain">
            <li>Escalations waiting: <span className="num">{said(escalated)}</span></li>
            <li>Overdue tasks: <span className="num">{said(overdue)}</span></li>
            <li>Handoffs not yet acknowledged: <span className="num">{said(unread)}</span></li>
          </ul>
          <p className="muted small">{who.data ? `Counted in your locations only (${who.data.locations.join(", ")}), ` : "Counted "}as recorded now, not as of the data date. Work nobody has recorded is not counted.</p>
          <p><Link to="/huddle">Open the daily huddle</Link></p>
        </>
      )}
    </section>
  );
}

export function OverviewPage() {
  const { data, error, loading, reload } = useApi<Overview>("/overview");
  const soGaps = (data?.series ?? 0) - (data?.stockout_assessed ?? data?.series ?? 0);
  const exGaps = (data?.series ?? 0) - (data?.expiry_assessed ?? data?.series ?? 0);
  const anGaps = (data?.series ?? 0) - (data?.anomaly_assessed ?? data?.series ?? 0);
  return (
    <div className="page">
      <PageHeader title="Overview" asOf={data?.as_of}>Current alerts from the deterministic risk models. Probabilities are model estimates on synthetic data.</PageHeader>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data && <Loading />}
      {data && (
        <>
          {(soGaps > 0 || exGaps > 0 || anGaps > 0) && (
            <p role="status" className="card">
              {soGaps > 0 && `${soGaps} of ${data.series} items could not be assessed for stockout risk. `}
              {!!data.stockout_check_first && `Check ${data.stockout_check_first} of those first for stockout. `}
              {exGaps > 0 && `${exGaps} of ${data.series} items could not be assessed for expiry risk. `}
              {!!data.expiry_check_first && `Check ${data.expiry_check_first} of those first for expiry. `}
              {anGaps > 0 && `${anGaps} of ${data.series} items could not be checked for anomalies. `}
              The figures and lists below leave them out; their risk is unknown, not low. {(soGaps > 0 || exGaps > 0) && <Link to="/risks">See which</Link>}{anGaps > 0 && <> <Link to="/anomalies">See the anomaly gaps</Link></>}
            </p>
          )}
          <section className="stats" aria-label="Key figures">
            <Stat label="Stockout alerts" to="/risks?alerts=1" value={data.stockout_assessed === 0 ? "—" : data.stockout_alerts} hint={data.stockout_assessed === 0 ? "nothing could be assessed" : `7-day probability ≥ ${(data.stockout_alert_threshold * 100).toFixed(0)}%${soGaps ? `, among ${data.stockout_assessed} assessed` : ""}`} />
            <Stat label="Expiry alerts" to="/risks#expiry" value={data.expiry_assessed === 0 ? "—" : data.expiry_alerts} hint={data.expiry_assessed === 0 ? "nothing could be assessed" : `≥ 5 units likely to expire unsold in 30 days${exGaps ? `, among ${data.expiry_assessed} assessed` : ""}`} />
            <Stat label="Units at expiry risk" to="/risks#expiry" value={data.expiry_assessed === 0 ? "—" : data.expiring_units_30d} unit="units" hint={`next 30 days${exGaps ? ", assessed items only" : ""}${data.expiry_partial ? "; some figures are incomplete" : ""}`} />
            <Stat label="Series with anomalies" to="/anomalies" value={data.anomaly_assessed === 0 ? "—" : data.anomaly_series} hint={data.anomaly_assessed === 0 ? "nothing could be checked" : anGaps ? `last 14 days, among ${data.anomaly_assessed} checked` : "last 14 days"} />
            {data.review_queue && <Stat label="Pending review" to="/recommendations" value={data.review_queue.truncated ? `${data.review_queue.pending}+` : data.review_queue.pending} hint="advisory recommendations" />}
            {data.outstanding_orders && <Stat label="Open purchase orders" value={data.outstanding_orders.open_orders} hint={`${data.outstanding_orders.open_units} units; ${data.outstanding_orders.overdue_orders} past expected date`} />}
            <Stat label="Medications · locations" value={`${data.medications} · ${data.locations}`} />
          </section>
          <div className="grid-2">
            <RecordedWork />
            {data.review_queue && <ReviewQueueCard q={data.review_queue} />}
          </div>
          <div className="grid-2">
            <section className="card" aria-labelledby="top-so">
              <h2 id="top-so">Highest stockout risk</h2>
              <DataTable<StockoutRisk> caption="Highest stockout risk, next 7 days" captionHidden rows={data.top_stockout} rowKey={(r) => r.source_id} empty={soGaps ? "No assessed item is above the alert threshold." : "No series above the alert threshold."}
                columns={[
                  { key: "med_id", header: "Medication" }, { key: "location_id", header: "Location" },
                  { key: "p_stockout_7d", header: "P(stockout 7d)", numeric: true, render: (r) => <BarCell value={r.p_stockout_7d} threshold={data.stockout_alert_threshold} /> },
                  { key: "on_hand", header: "On hand", numeric: true }, { key: "pending_orders", header: "Open orders", numeric: true },
                ]} />
              <p><Link to="/risks">All risks</Link></p>
            </section>
            <section className="card" aria-labelledby="top-ex">
              <h2 id="top-ex">Highest expiry risk</h2>
              <DataTable<ExpiryRisk> caption="Highest expiry risk, next 30 days" captionHidden rows={data.top_expiry} rowKey={(r) => r.source_id} empty={exGaps ? "No assessed item is expected to waste 5 or more units." : "No series expected to waste 5 or more units in the next 30 days."}
                columns={[
                  { key: "med", header: "Medication" }, { key: "loc", header: "Location" },
                  { key: "expiring_units_30d", header: "Units likely to expire", numeric: true, render: (r) => <>{r.expiring_units_30d}{r.partial && <span className="muted small"> (some stock has no lot record)</span>}</> }, { key: "lots_within_30d", header: "Lots expiring", numeric: true },
                ]} />
              <p><Link to="/inventory">Inventory and lots</Link></p>
            </section>
          </div>
          {data.records && <Records r={data.records} />}
          <ForecastReliability />
          <p className="muted small"><Badge tone="info">Note</Badge> {data.note}</p>
        </>
      )}
    </div>
  );
}
