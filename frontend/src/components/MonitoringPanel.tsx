import { useApi } from "../useApi";
import { DataTable } from "./DataTable";
import { ErrorBanner, Loading } from "./States";

interface Score { n: number; wape: number | null; bias: number | null; interval_coverage?: number | null; excluded?: number; unforecastable?: number }
interface Window { first_target_day: string; last_target_day: string; data: { completeness: number | null; missing_series_days: number; input_completeness?: number | null }; active: Score; reference: Score }
interface Report {
  as_of: string; model: { model_version_id: number | null; fingerprint: string }; reference_method: string; window_days: number; windows: Window[];
  demand_level: { series_compared: number; ratio_quartiles: number[] | null; meaning: string }; limitations: string[]; note: string | null;
}

const pct = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${(v * 100).toFixed(1)}%`);

/** Report only: past windows of the active configuration's forecasts. No thresholds, colours or verdicts, so nothing here reads as an alert. */
export function MonitoringPanel() {
  const { data, error, loading, reload } = useApi<Report>("/monitoring/forecast");
  const q = data?.demand_level.ratio_quartiles;
  return (
    <section className="card" aria-labelledby="mon-h">
      <h2 id="mon-h">Forecast monitoring (report only)</h2>
      <p className="muted small">What the currently active configuration would have forecast, recomputed for past {data?.window_days ?? 28}-day windows and compared with the demand recorded afterwards, beside a plain 28-day average on the same series. Error is the weighted absolute percentage error; bias above zero means over-forecasting.</p>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data && <Loading />}
      {data && data.windows.length === 0 && <p className="muted">{data.note}</p>}
      {data && data.windows.length > 0 && (
        <DataTable<Window> caption="Forecast error and data completeness by window" captionHidden rows={data.windows} rowKey={(r) => r.last_target_day} columns={[
          { key: "last_target_day", header: "Window ending" },
          { key: "completeness", header: "Demand records present", numeric: true, sortValue: (r) => r.data.completeness ?? -1, render: (r) => pct(r.data.completeness) },
          { key: "inputs", header: "Records present before window", numeric: true, sortValue: (r) => r.data.input_completeness ?? -1, render: (r) => pct(r.data.input_completeness) },
          { key: "wape", header: "Active model error", numeric: true, sortValue: (r) => r.active.wape ?? -1, render: (r) => pct(r.active.wape) },
          { key: "ref", header: "28-day average error", numeric: true, sortValue: (r) => r.reference.wape ?? -1, render: (r) => pct(r.reference.wape) },
          { key: "bias", header: "Bias", numeric: true, sortValue: (r) => r.active.bias ?? 0, render: (r) => pct(r.active.bias) },
          { key: "cov", header: "80% interval held", numeric: true, sortValue: (r) => r.active.interval_coverage ?? -1, render: (r) => pct(r.active.interval_coverage) },
          { key: "excluded", header: "Excluded (incomplete)", numeric: true, sortValue: (r) => r.active.excluded ?? 0, render: (r) => String(r.active.excluded ?? 0) },
          { key: "unforecastable", header: "Not scored (model or average had no forecast)", numeric: true, sortValue: (r) => r.active.unforecastable ?? 0, render: (r) => String(r.active.unforecastable ?? 0) },
        ]} />
      )}
      {data && q && <p className="muted small">Demand level: last 28 days against the 182 days before, weekday by weekday, per series ({data.demand_level.series_compared} series): median {q[1].toFixed(2)}, middle half {q[0].toFixed(2)} to {q[2].toFixed(2)}.</p>}
      {data && <ul className="muted small">{data.limitations.map((l) => <li key={l}>{l}</li>)}</ul>}
    </section>
  );
}
