import { useEffect, useRef, useState } from "react";
import { useApi } from "../useApi";
import type { Paged } from "../types";
import { LocationSelect, PageHeader, qs } from "../components/Page";
import { DataTable } from "../components/DataTable";
import { Badge, ErrorBanner, Loading } from "../components/States";
import { Pager } from "./MedicationsPage";

interface Balance { date: string; location_id: string; med_id: string; on_hand: number }
interface Lot { location_id: string; med_id: string; qty: number; expiry: string; days_to_expiry: number | null }
interface Movement { date: string; kind: string; qty: number; po_id?: string }
const SIZE = 50;

export default function InventoryPage() {
  const [loc, setLoc] = useState("");
  const [page, setPage] = useState(1);
  const [days, setDays] = useState(30);
  const [series, setSeries] = useState<{ loc: string; med: string } | null>(null);
  const bal = useApi<Paged<Balance> & { as_of: string }>(`/inventory/balances${qs({ location: loc, page, page_size: SIZE })}`);
  const lots = useApi<{ snapshot_date: string; items: Lot[] }>(`/lots/expiring${qs({ days, location: loc })}`);
  const mov = useApi<{ items: Movement[] }>(series ? `/inventory/movements${qs({ location: series.loc, med: series.med, days: 30 })}` : null);
  const pages = bal.data ? Math.max(1, Math.ceil(bal.data.total / SIZE)) : 1;
  // the movements open below both tables, out of sight of the button that asked for them: go there
  const movements = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (series) movements.current?.focus(); }, [series]);
  return (
    <div className="page">
      <PageHeader title="Inventory and lot expiry" asOf={bal.data?.as_of}>On-hand balances at the latest data date and lots approaching expiry.</PageHeader>
      <div className="toolbar"><LocationSelect value={loc} onChange={(v) => { setLoc(v); setPage(1); }} /></div>
      <div className="grid-2">
        <section className="card" aria-labelledby="bal-h">
          <h2 id="bal-h">On-hand balances</h2>
          {bal.error && <ErrorBanner message={bal.error} onRetry={bal.reload} />}
          {bal.loading && !bal.data && <Loading />}
          {bal.data && (
            <>
              <DataTable<Balance> caption="On-hand balances" captionHidden rows={bal.data.items} rowKey={(r) => r.location_id + r.med_id} columns={[
                { key: "location_id", header: "Location" }, { key: "med_id", header: "Medication" },
                { key: "on_hand", header: "On hand", numeric: true, render: (r) => r.on_hand === 0 ? <Badge tone="critical">0</Badge> : r.on_hand },
                { key: "mv", header: "Movements", render: (r) => <button type="button" className="btn btn-small" onClick={() => setSeries({ loc: r.location_id, med: r.med_id })} aria-label={`Show movements for ${r.med_id} at ${r.location_id}`}>Show</button> },
              ]} />
              <Pager page={page} pages={pages} onPage={setPage} />
            </>
          )}
        </section>
        <section className="card" aria-labelledby="lot-h">
          <h2 id="lot-h">Lots expiring</h2>
          <div className="field inline"><label htmlFor="days">Within</label>
            <select id="days" value={days} onChange={(e) => setDays(Number(e.target.value))}>{[14, 30, 60, 90].map((d) => <option key={d} value={d}>{d} days</option>)}</select></div>
          {lots.error && <ErrorBanner message={lots.error} onRetry={lots.reload} />}
          {lots.loading && !lots.data && <Loading />}
          {lots.data && (
            <DataTable<Lot> caption={`Lots expiring within ${days} days`} captionHidden rows={lots.data.items} rowKey={(r) => r.location_id + r.med_id + r.expiry + r.qty} empty={`No lots expire within ${days} days.`} columns={[
              { key: "location_id", header: "Location" }, { key: "med_id", header: "Medication" }, { key: "qty", header: "Qty", numeric: true },
              { key: "expiry", header: "Expiry" },
              { key: "days_to_expiry", header: "Days left", numeric: true, render: (r) => (r.days_to_expiry ?? 99) <= 14 ? <Badge tone="warning">{r.days_to_expiry}</Badge> : r.days_to_expiry },
            ]} />
          )}
        </section>
      </div>
      {series && (
        <section className="card" aria-labelledby="mv-h">
          <h2 id="mv-h" ref={movements} tabIndex={-1}>Movements: {series.med} at {series.loc} (last 30 days)</h2>
          {mov.error && <ErrorBanner message={mov.error} onRetry={mov.reload} />}
          {mov.loading && !mov.data && <Loading />}
          {mov.data && (
            <DataTable<Movement> caption="Stock movements" captionHidden rows={mov.data.items} rowKey={(r) => r.date + r.kind + r.qty + (r.po_id ?? "")} empty="No movements in this window." columns={[
              { key: "date", header: "Date" }, { key: "kind", header: "Type", render: (r) => r.kind.replace("_", " ") }, { key: "qty", header: "Quantity", numeric: true }, { key: "po_id", header: "Order", render: (r) => r.po_id ?? "—" },
            ]} />
          )}
        </section>
      )}
    </div>
  );
}
