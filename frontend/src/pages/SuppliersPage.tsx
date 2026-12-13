import { useApi } from "../useApi";
import { PageHeader } from "../components/Page";
import { DataTable } from "../components/DataTable";
import { Badge, ErrorBanner, Loading } from "../components/States";

interface Supplier { supplier_id: string; nominal_lead_days: number; lead_sd_days: number; observed_mean_lead_days: number | null; received_orders: number }

export default function SuppliersPage() {
  const { data, error, loading, reload } = useApi<{ items: Supplier[] }>("/suppliers");
  return (
    <div className="page">
      <PageHeader title="Suppliers and lead times">Nominal lead time from the supplier profile compared with the mean observed on received purchase orders.</PageHeader>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data && <Loading />}
      {data && (
        <DataTable<Supplier> caption="Supplier lead times" captionHidden rows={data.items} rowKey={(r) => r.supplier_id} empty="No suppliers." columns={[
          { key: "supplier_id", header: "Supplier" }, { key: "nominal_lead_days", header: "Nominal lead (days)", numeric: true }, { key: "lead_sd_days", header: "Std dev (days)", numeric: true },
          { key: "observed_mean_lead_days", header: "Observed mean (days)", numeric: true, render: (r) => r.observed_mean_lead_days ?? "—" },
          { key: "delta", header: "Difference", numeric: true, sortValue: (r) => (r.observed_mean_lead_days ?? r.nominal_lead_days) - r.nominal_lead_days,
            render: (r) => { if (r.observed_mean_lead_days === null) return "—"; const d = r.observed_mean_lead_days - r.nominal_lead_days; return d > r.lead_sd_days ? <Badge tone="warning">+{d.toFixed(2)}</Badge> : `${d >= 0 ? "+" : ""}${d.toFixed(2)}`; } },
          { key: "received_orders", header: "Orders received", numeric: true },
        ]} />
      )}
    </div>
  );
}
