import { useApi } from "../useApi";
import { DataTable } from "./DataTable";
import { ErrorBanner, Loading } from "./States";

interface Score {
  n: number; wape: number | null; bias: number | null; interval_coverage?: number | null; interval_width?: number | null; interval_score?: number | null; mae?: number | null;
  median_scaled_error?: number | null; scaled_undefined?: number; excluded?: number; unforecastable?: number;
}
interface SeriesError { location_id: string; med_id: string; n: number; scaled_mae: number; reference_scaled_mae: number }
interface SeriesSummary { scored: number; scale_undefined: number; no_scored_forecast: number; scaled_mae_quartiles: number[] | null; above_reference: number; largest_scaled_error: SeriesError[]; meaning: string }
interface Window { first_target_day: string; last_target_day: string; data: { completeness: number | null; missing_series_days: number; input_completeness?: number | null }; active: Score; reference: Score; by_class?: Record<string, Score> }
export interface Report {
  as_of: string; model: { model_version_id: number | null; fingerprint: string }; reference_method: string; window_days: number; windows: Window[];
  demand_level: { series_compared: number; ratio_quartiles: number[] | null; meaning: string }; limitations: string[]; note: string | null;
  by_class: Record<string, { active: Score; reference: Score }>; by_pattern?: Record<string, { series: number; medications: number; active: Score; reference: Score }>; series: SeriesSummary | null;
}

export const pct = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${(v * 100).toFixed(1)}%`);
const num = (v: number | null | undefined) => (v === null || v === undefined ? "—" : v.toFixed(2));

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
          { key: "n", header: "Forecasts scored", numeric: true, sortValue: (r) => r.active.n, render: (r) => String(r.active.n) },
          { key: "wape", header: "Active model error", numeric: true, sortValue: (r) => r.active.wape ?? -1, render: (r) => pct(r.active.wape) },
          { key: "ref", header: "28-day average error", numeric: true, sortValue: (r) => r.reference.wape ?? -1, render: (r) => pct(r.reference.wape) },
          { key: "bias", header: "Bias", numeric: true, sortValue: (r) => r.active.bias ?? 0, render: (r) => pct(r.active.bias) },
          { key: "cov", header: "80% interval held", numeric: true, sortValue: (r) => r.active.interval_coverage ?? -1, render: (r) => pct(r.active.interval_coverage) },
          { key: "width", header: "Interval width (units per day)", numeric: true, sortValue: (r) => r.active.interval_width ?? -1, render: (r) => num(r.active.interval_width) },
          { key: "score", header: "Interval score (lower is better at similar demand)", numeric: true, sortValue: (r) => r.active.interval_score ?? -1, render: (r) => num(r.active.interval_score) },
          { key: "scaled", header: "Median scaled error", numeric: true, sortValue: (r) => r.active.median_scaled_error ?? -1, render: (r) => num(r.active.median_scaled_error) },
          { key: "excluded", header: "Excluded (incomplete)", numeric: true, sortValue: (r) => r.active.excluded ?? 0, render: (r) => String(r.active.excluded ?? 0) },
          { key: "unforecastable", header: "Not scored (model or average had no forecast)", numeric: true, sortValue: (r) => r.active.unforecastable ?? 0, render: (r) => String(r.active.unforecastable ?? 0) },
        ]} />
      )}
      {data && Object.keys(data.by_class ?? {}).length > 0 && (
        <>
          <h3>By medication group, all windows together</h3>
          <DataTable<{ group: string; active: Score; reference: Score }> caption="Forecast error and interval results by medication group" captionHidden
            rows={Object.entries(data.by_class).map(([group, v]) => ({ group, ...v }))} rowKey={(r) => r.group} columns={[
              { key: "group", header: "Group" },
              { key: "n", header: "Forecasts scored", numeric: true, sortValue: (r) => r.active.n, render: (r) => String(r.active.n) },
              { key: "wape", header: "Active model error", numeric: true, sortValue: (r) => r.active.wape ?? -1, render: (r) => pct(r.active.wape) },
              { key: "bias", header: "Bias", numeric: true, sortValue: (r) => r.active.bias ?? 0, render: (r) => pct(r.active.bias) },
              { key: "cov", header: "80% interval held", numeric: true, sortValue: (r) => r.active.interval_coverage ?? -1, render: (r) => pct(r.active.interval_coverage) },
              { key: "width", header: "Interval width (units per day)", numeric: true, sortValue: (r) => r.active.interval_width ?? -1, render: (r) => num(r.active.interval_width) },
              { key: "score", header: "Interval score", numeric: true, sortValue: (r) => r.active.interval_score ?? -1, render: (r) => num(r.active.interval_score) },
              { key: "ref", header: "28-day average error", numeric: true, sortValue: (r) => r.reference.wape ?? -1, render: (r) => pct(r.reference.wape) },
              { key: "excluded", header: "Excluded (incomplete)", numeric: true, sortValue: (r) => r.active.excluded ?? 0, render: (r) => String(r.active.excluded ?? 0) },
              { key: "unforecastable", header: "Not scored", numeric: true, sortValue: (r) => r.active.unforecastable ?? 0, render: (r) => String(r.active.unforecastable ?? 0) },
            ]} />
          <h3>By medication group and window</h3>
          <p className="muted small">A figure for all windows together can hide one group getting worse. Each window holds few forecast dates, so differences are noisy.</p>
          <DataTable<{ group: string; end: string; active: Score }> caption="Forecast error and interval results by group and window" captionHidden
            rows={data.windows.flatMap((w) => Object.entries(w.by_class ?? {}).map(([group, active]) => ({ group, end: w.last_target_day, active })))} rowKey={(r) => `${r.group}:${r.end}`} columns={[
              { key: "group", header: "Group" },
              { key: "end", header: "Window ending" },
              { key: "n", header: "Forecasts scored", numeric: true, sortValue: (r) => r.active.n, render: (r) => String(r.active.n) },
              { key: "wape", header: "Active model error", numeric: true, sortValue: (r) => r.active.wape ?? -1, render: (r) => pct(r.active.wape) },
              { key: "bias", header: "Bias", numeric: true, sortValue: (r) => r.active.bias ?? 0, render: (r) => pct(r.active.bias) },
              { key: "cov", header: "80% interval held", numeric: true, sortValue: (r) => r.active.interval_coverage ?? -1, render: (r) => pct(r.active.interval_coverage) },
              { key: "excluded", header: "Excluded (incomplete)", numeric: true, sortValue: (r) => r.active.excluded ?? 0, render: (r) => String(r.active.excluded ?? 0) },
            ]} />
        </>
      )}
      {data && Object.keys(data.by_pattern ?? {}).length > 0 && (
        <>
          <h3>By demand pattern, all windows together</h3>
          <p className="muted small">Smooth: demand most days, similar sizes. Erratic: most days, very different sizes. Intermittent: many days with none. Lumpy: many days with none and very different sizes.</p>
          <DataTable<{ pattern: string; series: number; medications: number; active: Score; reference: Score }> caption="Forecast error and interval results by demand pattern" captionHidden
            rows={Object.entries(data.by_pattern!).map(([pattern, v]) => ({ pattern, ...v }))} rowKey={(r) => r.pattern} columns={[
              { key: "pattern", header: "Pattern" },
              { key: "series", header: "Series", numeric: true },
              { key: "medications", header: "Medications", numeric: true },
              { key: "n", header: "Forecasts scored", numeric: true, sortValue: (r) => r.active.n, render: (r) => String(r.active.n) },
              { key: "wape", header: "Active model error", numeric: true, sortValue: (r) => r.active.wape ?? -1, render: (r) => pct(r.active.wape) },
              { key: "ref", header: "28-day average error", numeric: true, sortValue: (r) => r.reference.wape ?? -1, render: (r) => pct(r.reference.wape) },
              { key: "bias", header: "Bias", numeric: true, sortValue: (r) => r.active.bias ?? 0, render: (r) => pct(r.active.bias) },
              { key: "cov", header: "80% interval held", numeric: true, sortValue: (r) => r.active.interval_coverage ?? -1, render: (r) => pct(r.active.interval_coverage) },
              { key: "mae", header: "Average miss (units per day)", numeric: true, sortValue: (r) => r.active.mae ?? -1, render: (r) => num(r.active.mae) },
              { key: "excluded", header: "Excluded (incomplete)", numeric: true, sortValue: (r) => r.active.excluded ?? 0, render: (r) => String(r.active.excluded ?? 0) },
              { key: "unforecastable", header: "Not scored", numeric: true, sortValue: (r) => r.active.unforecastable ?? 0, render: (r) => String(r.active.unforecastable ?? 0) },
            ]} />
        </>
      )}
      {data?.series && (
        <>
          <h3>Series with the largest scaled error</h3>
          <p className="muted small">Scaled error is {data.series.meaning}. Median over {data.series.scored} series: {num(data.series.scaled_mae_quartiles?.[1])}. Scale not computable for {data.series.scale_undefined} series; no scored forecast for {data.series.no_scored_forecast}. A place on this list is not a verdict: some series are always last.</p>
          <DataTable<SeriesError> caption="Series with the largest scaled forecast error" captionHidden rows={data.series.largest_scaled_error} rowKey={(r) => `${r.location_id}:${r.med_id}`} columns={[
            { key: "location_id", header: "Location" },
            { key: "med_id", header: "Medication" },
            { key: "n", header: "Forecasts scored", numeric: true },
            { key: "scaled_mae", header: "Active model", numeric: true, render: (r) => num(r.scaled_mae) },
            { key: "reference_scaled_mae", header: "28-day average", numeric: true, render: (r) => num(r.reference_scaled_mae) },
          ]} />
        </>
      )}
      {data && q && <p className="muted small">Demand level: last 28 days against the 182 days before, weekday by weekday, per series ({data.demand_level.series_compared} series): median {q[1].toFixed(2)}, middle half {q[0].toFixed(2)} to {q[2].toFixed(2)}.</p>}
      {data && <ul className="muted small">{data.limitations.map((l) => <li key={l}>{l}</li>)}</ul>}
    </section>
  );
}
