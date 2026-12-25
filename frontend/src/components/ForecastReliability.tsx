import { Link } from "react-router";
import { useApi } from "../useApi";
import { pct, type Report } from "./MonitoringPanel";
import { ErrorBanner, Loading } from "./States";

/** The monitoring report's latest window, on its own request so that it never delays the rest of the overview. It is a recomputation, not a track record, and says so. */
export function ForecastReliability() {
  const { data, error, loading, reload } = useApi<Report>("/monitoring/forecast");
  const latest = data?.windows[data.windows.length - 1];
  const left = latest && `${latest.active.excluded ?? 0} left out for incomplete records; ${latest.active.unforecastable ?? 0} not scored because the model or the average had no forecast`;
  return (
    <section className="card" aria-labelledby="fr">
      <h2 id="fr">Recent forecast results (recomputed)</h2>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data && <Loading />}
      {data && !latest && <p className="muted">{data.note}</p>}
      {data && latest && latest.active.n === 0 && <p>No forecast for {latest.first_target_day} to {latest.last_target_day} could be scored: {left}.</p>}
      {data && latest && latest.active.n > 0 && (
        <>
          <p>What the active configuration would have forecast for {latest.first_target_day} to {latest.last_target_day}, recomputed from today's data and compared with recorded demand: error <strong className="num">{latest.active.wape === null ? "undefined (no demand)" : pct(latest.active.wape)}</strong>, a plain 28-day average on the same series {latest.reference.wape === null ? "undefined" : pct(latest.reference.wape)}. The range labelled 80% contained the demand {pct(latest.active.interval_coverage)} of the time; bias {pct(latest.active.bias)} (above zero is over-forecasting).</p>
          <p className="muted small">{latest.active.n} forecasts scored; {left}. Error is the weighted absolute percentage error.</p>
          <p className="muted small">Not an out-of-sample result, few forecast dates, synthetic data: no guarantee of future accuracy. A share well above 80% means the range is wider than its label, not that the forecast is more reliable.</p>
        </>
      )}
      <p><Link to="/models">Full forecast monitoring</Link></p>
    </section>
  );
}
