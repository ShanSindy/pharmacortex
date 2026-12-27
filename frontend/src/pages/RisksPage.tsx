import { useEffect, useRef, useState } from "react";
import { useLocation, useSearchParams } from "react-router";
import { useApi } from "../useApi";
import type { ExpiryRisk, StockoutRisk, Unassessed } from "../types";
import { LocationSelect, PageHeader, qs } from "../components/Page";
import { DataTable, type Column } from "../components/DataTable";
import { BarCell } from "../components/BarCell";
import { Badge, ErrorBanner, Loading } from "../components/States";
import { NotAssessedNotice } from "../components/NotAssessedNotice";
import { FollowUps, type FollowUp } from "../components/FollowUps";

export default function RisksPage() {
  const [loc, setLoc] = useState("");
  const [params] = useSearchParams();
  const [onlyAlerts, setOnlyAlerts] = useState(params.get("alerts") === "1");
  const { hash } = useLocation();
  const expiryHeading = useRef<HTMLHeadingElement>(null);
  const so = useApi<{ as_of: string; threshold: number; items: StockoutRisk[]; unassessed?: Unassessed[]; series?: number; ranked?: number }>(`/risks/stockout${qs({ location: loc, limit: 1000 })}`);
  const ex = useApi<{ as_of: string; items: ExpiryRisk[]; unassessed?: Unassessed[]; series?: number }>(`/risks/expiry${qs({ location: loc })}`);
  const access = useApi<{ locations: string[] }>("/tasks/access");
  const mine = access.error ? [] : access.data?.locations ?? [];
  const followed = useApi<{ items: FollowUp[] }>("/tasks/follow-ups");
  /** Only for members of that location's task team; the server enforces it either way. Raising a task changes no stock figure and orders nothing. */
  function followUp<T>(kind: string, at: (r: T) => [string, string]): Column<T>[] {
    if (!mine.length) return [];
    return [{ key: "task", header: "Follow-up", render: (r) => {
      const [location, med] = at(r);
      if (!mine.includes(location)) return <span className="muted small">Not your location</span>;
      const found = (followed.data?.items ?? []).filter((f) => f.location_id === location && f.med_id === med && (f.kind === kind || f.kind === "inventory_discrepancy"));
      return <FollowUps known={!followed.loading && !followed.error && !!followed.data} checking={followed.loading && !followed.data} items={found} location={location} med={med} raise={`/tasks${qs({ location, med, kind })}`} />;
    } }];
  }
  const th = so.data?.threshold ?? 0;
  const rows = (so.data?.items ?? []).filter((r) => !onlyAlerts || r.alert);
  const gone = so.data?.unassessed ?? [];
  const exGone = ex.data?.unassessed ?? [];
  const settled = !!so.data && !!ex.data;       // focus once both tables have their rows, or the heading would move afterwards
  useEffect(() => { if (settled && hash === "#expiry") expiryHeading.current?.focus(); }, [settled, hash]);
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
      {mine.length > 0 && <p className="muted small">Follow-up shows the task recorded for an item at your locations. A completed task does not show that the risk or discrepancy has gone.</p>}
      {mine.length > 0 && followed.error && <ErrorBanner message={`Follow-up status could not be read: ${followed.error}`} onRetry={followed.reload} />}
      <section className="card" aria-labelledby="so-h">
        <h2 id="so-h">Stockout risk, next 7 days</h2>
        {so.error && <ErrorBanner message={so.error} onRetry={so.reload} />}
        {so.loading && !so.data && <Loading />}
        {so.data && (
          <>
            <NotAssessedNotice items={gone} total={so.data.series} unknown="their stockout risk is unknown, not low" />
            {(so.data.ranked ?? 0) > so.data.items.length && <p role="status">Showing the {so.data.items.length} highest of {so.data.ranked} assessed items. Choose a location to see the rest.</p>}
            <p className="muted small">Alert threshold {(th * 100).toFixed(0)}% (chosen on validation data). The marker on each bar shows the threshold.</p>
            <DataTable<StockoutRisk> stack caption="Stockout risk ranking" captionHidden rows={rows} rowKey={(r) => r.source_id} empty={gone.length ? "No assessed item matches. Items that could not be assessed are listed above." : "No series match."} columns={[
              { key: "med_id", header: "Medication" }, { key: "location_id", header: "Location" },
              { key: "p_stockout_7d", header: "P(stockout 7d)", numeric: true, render: (r) => <BarCell value={r.p_stockout_7d} threshold={th} /> },
              { key: "alert", header: "Alert", sortValue: (r) => (r.alert ? 1 : 0), render: (r) => (r.alert ? <Badge tone="critical">alert</Badge> : <span className="muted">—</span>) },
              { key: "on_hand", header: "On hand", numeric: true }, { key: "forecast_daily", header: "Forecast / day", numeric: true },
              { key: "pending_orders", header: "Open orders", numeric: true },
              ...followUp<StockoutRisk>("restock", (r) => [r.location_id, r.med_id]),
            ]} />
          </>
        )}
      </section>
      <section className="card" aria-labelledby="ex-h">
        <h2 id="ex-h" ref={expiryHeading} tabIndex={-1}>Expiry risk, next 30 days</h2>
        <p className="muted small">Units expected to expire before they can be dispensed at the forecast demand rate (first-expiry-first-out).</p>
        {ex.error && <ErrorBanner message={ex.error} onRetry={ex.reload} />}
        {ex.loading && !ex.data && <Loading />}
        {ex.data && <NotAssessedNotice items={exGone} total={ex.data.series} unknown="their expiry exposure is unknown, not zero" />}
        {ex.data && (
          <DataTable<ExpiryRisk> stack caption="Expiry risk" captionHidden rows={ex.data.items} rowKey={(r) => r.source_id} empty={exGone.length ? "No assessed item is expected to waste 5 or more units. Items that could not be assessed are listed above." : "No series expected to waste 5 or more units in the next 30 days."} columns={[
            { key: "med", header: "Medication" }, { key: "loc", header: "Location" }, { key: "expiring_units_30d", header: "Units likely to expire", numeric: true, render: (r) => <span>{r.expiring_units_30d}{r.partial && <span className="muted small"> (some stock has no lot record)</span>}</span> }, { key: "lots_within_30d", header: "Lots expiring", numeric: true },
            ...followUp<ExpiryRisk>("expiry_review", (r) => [r.loc, r.med]),
          ]} />
        )}
      </section>
    </div>
  );
}
