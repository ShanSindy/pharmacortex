import { useId, useMemo, useState } from "react";

interface Props {
  history: { date: string; units: number | null }[];   // null = no record for that day (unknown, not zero)
  forecast: number | null;   // null = could not be computed; nothing is drawn
  interval: [number, number] | null;
  horizonDays: number;
  unit: string;
}

const W = 720, H = 240, PAD = { l: 44, r: 96, t: 16, b: 28 };

/** Observed daily demand (indigo line) plus the forecast mean for the next horizon (orange) with its 80% interval band.
 * One y-axis; keyboard and pointer tooltip; text description and a data-table alternative. */
export function ForecastChart({ history, forecast, interval, horizonDays, unit }: Props) {
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const descId = useId();
  const n = history.length;
  const { x, y, yTicks, maxY } = useMemo(() => {
    const maxY = Math.max(1, ...history.map((h) => h.units ?? 0), interval?.[1] ?? 0) * 1.1;
    const span = n + horizonDays;
    const x = (i: number) => PAD.l + (i / Math.max(span - 1, 1)) * (W - PAD.l - PAD.r);
    const y = (v: number) => H - PAD.b - (v / maxY) * (H - PAD.t - PAD.b);
    const step = maxY > 50 ? 20 : maxY > 20 ? 10 : maxY > 8 ? 5 : 2;
    const yTicks: number[] = [];
    for (let v = 0; v <= maxY; v += step) yTicks.push(v);
    return { x, y, yTicks, maxY };
  }, [history, interval, n, horizonDays]);

  let pen = false;   // a day with no record breaks the line instead of being drawn as zero
  const line = history.map((h, i) => { if (h.units === null) { pen = false; return ""; } const seg = `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(h.units).toFixed(1)}`; pen = true; return seg; }).join(" ");
  const fx0 = x(n), fx1 = x(n + horizonDays - 1);
  const shown = forecast !== null && interval !== null;
  const label = shown ? `Daily demand for the last ${n} days and forecast ${forecast} ${unit} for the next ${horizonDays} days, 80% interval ${interval[0]} to ${interval[1]}.`
    : `Daily demand for the last ${n} days. No forecast could be computed.`;
  const hp = hover !== null ? history[hover] : null;

  return (
    <figure className="chart">
      <ul className="legend" aria-hidden="true">
        <li><svg width="20" height="10"><line x1="0" x2="20" y1="5" y2="5" className="sw-observed" /></svg>Observed daily demand</li>
        {shown && <li><svg width="20" height="10"><line x1="0" x2="20" y1="5" y2="5" className="sw-forecast" /></svg>Forecast mean</li>}
        {shown && <li><svg width="20" height="10"><rect x="0" y="0" width="20" height="10" className="band" /></svg>80% interval</li>}
      </ul>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} aria-describedby={descId} className="chart-svg"
        onMouseLeave={() => setHover(null)}
        onMouseMove={(e) => {
          const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
          const px = ((e.clientX - r.left) / r.width) * W;
          const i = Math.round(((px - PAD.l) / (W - PAD.l - PAD.r)) * (n + horizonDays - 1));
          setHover(i >= 0 && i < n ? i : null);
        }}>
        {yTicks.map((t) => (
          <g key={t}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y(t)} y2={y(t)} className="grid" />
            <text x={PAD.l - 6} y={y(t) + 4} textAnchor="end" className="axis-label">{t}</text>
          </g>
        ))}
        <text x={PAD.l} y={H - 8} className="axis-label">{history[0]?.date}</text>
        <text x={x(n - 1)} y={H - 8} textAnchor="end" className="axis-label">{history[n - 1]?.date}</text>
        {shown && <>
        <rect x={fx0} width={Math.max(fx1 - fx0, 2)} y={y(interval[1])} height={Math.max(y(interval[0]) - y(interval[1]), 1)} className="band" />
        <line x1={fx0} x2={fx1} y1={y(interval[1])} y2={y(interval[1])} className="band-edge" />
        <line x1={fx0} x2={fx1} y1={y(interval[0])} y2={y(interval[0])} className="band-edge" />
        </>}
        <path d={line} className="series-observed" fill="none" />
        {shown && <>
        <line x1={fx0} x2={fx1} y1={y(forecast)} y2={y(forecast)} className="series-forecast" />
        <text x={fx1 + 6} y={y(forecast) + 4} className="direct-label">Forecast {forecast}</text>
        </>}
        {hp && hover !== null && (   // crosshair always; the dot only where a value was recorded
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={PAD.t} y2={H - PAD.b} className="crosshair" />
            {hp.units !== null && <circle cx={x(hover)} cy={y(hp.units)} r={4} className="dot" />}
          </g>
        )}
        <desc>{`Maximum of the vertical axis is ${Math.round(maxY)} ${unit}.`}</desc>
      </svg>
      <p id={descId} className="chart-caption muted small">
        {shown ? `Observed daily demand (line) and the forecast mean over the next ${horizonDays} days with its 80% prediction interval (shaded band, ${interval[0]}–${interval[1]} ${unit}).` : "Observed daily demand (line). No forecast could be computed, so none is drawn."}
      </p>
      <div className="chart-tooltip" aria-live="polite">{hp ? `${hp.date}: ${hp.units === null ? "no record (unknown, not zero)" : `${hp.units} units`}` : "\u00a0"}</div>
      <button type="button" className="btn btn-small" aria-expanded={table} onClick={() => setTable((t) => !t)}>{table ? "Hide data table" : "Show data table"}</button>
      {table && (
        <div className="table-wrap" tabIndex={0}>
          <table className="table"><caption className="visually-hidden">Demand data</caption>
            <thead><tr><th scope="col">Date</th><th scope="col" className="num">Units</th></tr></thead>
            <tbody>
              {history.map((h) => <tr key={h.date}><td>{h.date}</td><td className="num">{h.units ?? "no record"}</td></tr>)}
              <tr><td>Next {horizonDays} days (forecast mean, 80% interval)</td><td className="num">{shown ? `${forecast} (${interval[0]}–${interval[1]})` : "not computed"}</td></tr>
            </tbody>
          </table>
        </div>
      )}
    </figure>
  );
}
