import { useState } from "react";
import { useApi } from "../useApi";
import { LocationSelect, PageHeader, qs } from "../components/Page";
import { DataTable } from "../components/DataTable";
import { Badge, ErrorBanner, Loading } from "../components/States";
import { UnavailableNotice } from "../components/UnavailableNotice";
import type { UnavailableSeries } from "../types";

interface Ev { date: string; kind: string; units: number; baseline: number }
interface Row { location_id: string; med_id: string; events: Ev[]; source_id: string }

export default function AnomaliesPage() {
  const [loc, setLoc] = useState("");
  const { data, error, loading, reload } = useApi<{ as_of: string; items: Row[]; unavailable?: UnavailableSeries[] }>(`/anomalies${qs({ location: loc })}`);
  const flat = (data?.items ?? []).flatMap((r) => r.events.map((e) => ({ ...e, location_id: r.location_id, med_id: r.med_id, key: `${r.source_id}:${e.date}:${e.kind}` })));
  const gone = (data?.unavailable ?? []).filter((u) => u.missing.includes("demand"));   // anomalies are computed from demand alone
  return (
    <div className="page">
      <PageHeader title="Demand anomalies" asOf={data?.as_of}>Unusual days in the last two weeks: spikes (robust z-score above threshold) and outages (zero demand where the baseline is high). Flags are for investigation, not conclusions.</PageHeader>
      <div className="toolbar"><LocationSelect value={loc} onChange={setLoc} /></div>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data && <Loading />}
      <UnavailableNotice items={gone} unknown="whether they had anomalies is unknown" />
      {data && (
        <DataTable caption="Anomalous demand days" captionHidden rows={flat} rowKey={(r) => r.key} empty="No anomalies in the last 14 days." columns={[
          { key: "date", header: "Date" }, { key: "med_id", header: "Medication" }, { key: "location_id", header: "Location" },
          { key: "kind", header: "Type", render: (r) => <Badge tone={r.kind === "outage" ? "warning" : "info"}>{r.kind}</Badge> },
          { key: "units", header: "Units", numeric: true }, { key: "baseline", header: "Baseline (median)", numeric: true },
        ]} />
      )}
    </div>
  );
}
