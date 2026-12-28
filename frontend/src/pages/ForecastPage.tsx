import { useState } from "react";
import { useApi } from "../useApi";
import type { Medication, Paged } from "../types";
import { LocationSelect, PageHeader } from "../components/Page";
import { ForecastChart } from "../components/ForecastChart";
import { STATE_LABEL } from "../components/NotAssessedNotice";
import { Badge, ErrorBanner, Loading } from "../components/States";

interface Forecast { location_id: string; med_id: string; category: string; as_of: string; horizon_days: number; unit: string; computed?: boolean; state?: string; reason?: string | null; forecast: number | null; interval_80: [number, number] | null;
  method: string; model_version_id: number | null; model_fingerprint: string; history: { date: string; units: number | null }[]; limitations: string[]; source_id: string }

export default function ForecastPage() {
  const [loc, setLoc] = useState("LOC-A");
  const [med, setMed] = useState("MED-001");
  const meds = useApi<Paged<Medication>>("/medications?page_size=200");
  const fc = useApi<Forecast>(loc && med ? `/forecast/${encodeURIComponent(loc)}/${encodeURIComponent(med)}` : null);
  const f = fc.data;
  const ev = useApi<{ interval_confirmation?: { seeds: number[]; nominal: number; variants: Record<string, { coverage: number; by_class: Record<string, { coverage: number }> }> } | null }>("/evaluation/summary");
  const conf = ev.data?.interval_confirmation;
  const nominal = conf?.nominal ?? 0.8;
  const classCov = f ? conf?.variants.B_train_plus_validation?.by_class[f.category]?.coverage : undefined;
  return (
    <div className="page">
      <PageHeader title="Demand history and forecast" asOf={f?.as_of}>Daily demand for the last 90 days and the deterministic forecast for the next 7 days with an 80% prediction interval.</PageHeader>
      <div className="toolbar">
        <LocationSelect value={loc} onChange={setLoc} allowAll={false} />
        <div className="field"><label htmlFor="med">Medication</label>
          <select id="med" value={med} onChange={(e) => setMed(e.target.value)}>
            {meds.data?.items.map((m) => <option key={m.med_id} value={m.med_id}>{m.med_id} · {m.name}</option>) ?? <option value={med}>{med}</option>}
          </select></div>
      </div>
      {fc.error && <ErrorBanner message={fc.error} onRetry={fc.reload} />}
      {fc.loading && !f && <Loading label="Loading forecast" />}
      {f && (
        <section className="card" aria-labelledby="fc-h">
          <h2 id="fc-h">{f.med_id} at {f.location_id} <span className="muted">({f.category})</span></h2>
          {f.forecast === null && (
            <p role="status"><Badge tone="warning">No forecast</Badge> <strong>{STATE_LABEL[f.state ?? ""] ?? "Not assessed"}</strong>: {f.reason}. This is not a forecast of zero demand.</p>
          )}
          <dl className="kv kv-row">
            <div><dt>Forecast (mean per day, next {f.horizon_days} days)</dt><dd className="num big">{f.forecast ?? "—"}</dd></div>
            <div><dt>80% interval</dt><dd className="num">{f.interval_80 ? `${f.interval_80[0]} – ${f.interval_80[1]}` : "—"}</dd></div>
            <div><dt>Method</dt><dd><code>{f.method}</code></dd></div>
            <div><dt>Model</dt><dd>{f.model_version_id ? `version #${f.model_version_id}` : <Badge tone="neutral">built-in fallback</Badge>} <code>{f.model_fingerprint.length > 16 ? f.model_fingerprint.slice(0, 12) + "…" : f.model_fingerprint}</code></dd></div>
          </dl>
          <ForecastChart history={f.history} forecast={f.forecast} interval={f.interval_80} horizonDays={f.horizon_days} unit="units per day" />
          <div className="limits">
            <h3>Uncertainty and limitations</h3>
            <ul>{f.limitations.map((l) => <li key={l}>{l}</li>)}{f && f.model_version_id === null && (
              <li className="under-item"><strong>Built-in fallback:</strong> no trained router is active, so these interval bounds are fixed (±1.3·√forecast) and not calibrated. Treat them as indicative only.</li>
            )}
            {f && f.model_version_id !== null && classCov !== undefined && (
              <li className={classCov < nominal - 0.05 ? "under-item" : undefined}>
                Measured coverage of the nominal {Math.round(nominal * 100)}% interval for <strong>{f.category}</strong> items on fresh evaluation seeds: <strong className="num">{(classCov * 100).toFixed(1)}%</strong>
                {classCov < nominal - 0.05 ? " — the interval is too narrow for this category; expect more outcomes outside it." : classCov > nominal + 0.05 ? " — the interval is wider than needed for this category." : "."}
              </li>
            )}</ul>
            <p className="muted small">Source <code>{f.source_id}</code></p>
          </div>
        </section>
      )}
    </div>
  );
}
