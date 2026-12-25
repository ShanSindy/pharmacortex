import { Link } from "react-router";
import { useApi } from "../useApi";
import { DataTable } from "./DataTable";
import { pct, type Report } from "./MonitoringPanel";
import { ErrorBanner, Loading } from "./States";

type Pattern = NonNullable<Report["by_pattern"]>[string] & { pattern: string };

/** The monitoring report's latest window, on its own request so that it never delays the rest of the overview. No verdict: the figures and what they leave out. */
export function ForecastReliability() {
  const { data, error, loading, reload } = useApi<Report>("/monitoring/forecast");
  const latest = data?.windows[data.windows.length - 1];
  return (
    <section className="card" aria-labelledby="fr">
      <h2 id="fr">Forecast reliability</h2>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data && <Loading />}
      {data && !latest && <p className="muted">{data.note}</p>}
      {data && latest && (
        <>
          <p>Forecasts for {latest.first_target_day} to {latest.last_target_day}, against the demand recorded afterwards: error <strong className="num">{pct(latest.active.wape)}</strong>, a plain 28-day average on the same series {pct(latest.reference.wape)}. The 80% interval held {pct(latest.active.interval_coverage)} of the time; bias {pct(latest.active.bias)} (above zero is over-forecasting).</p>
          <p className="muted small">{latest.active.n} forecasts scored; {latest.active.excluded ?? 0} left out for incomplete records; {latest.active.unforecastable ?? 0} with no forecast to score. Error is the weighted absolute percentage error. Nothing here is judged good or bad.</p>
          {data.by_pattern && Object.keys(data.by_pattern).length > 0 && (
            <DataTable<Pattern> caption="Forecast error by demand pattern, all windows together" rows={Object.entries(data.by_pattern).map(([pattern, v]) => ({ pattern, ...v }))} rowKey={(x) => x.pattern} columns={[
              { key: "pattern", header: "Demand pattern" }, { key: "series", header: "Series", numeric: true },
              { key: "wape", header: "Error", numeric: true, sortValue: (x) => x.active.wape ?? -1, render: (x) => pct(x.active.wape) },
              { key: "ref", header: "28-day average error", numeric: true, sortValue: (x) => x.reference.wape ?? -1, render: (x) => pct(x.reference.wape) },
            ]} />
          )}
        </>
      )}
      <p><Link to="/models">Full forecast monitoring</Link></p>
    </section>
  );
}
