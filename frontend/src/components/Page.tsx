import { Link } from "react-router";
import type { ReactNode } from "react";
import { useApi } from "../useApi";

export function PageHeader({ title, children, asOf }: { title: string; children?: ReactNode; asOf?: string | null }) {
  return (
    <header className="page-head">
      <h1>{title}</h1>
      {asOf && <p className="asof">Data as of <time dateTime={asOf}>{asOf}</time></p>}
      {children && <p className="lede">{children}</p>}
    </header>
  );
}

export interface Location { location_id: string; name: string }

export function LocationSelect({ value, onChange, allowAll = true, id = "loc", allLabel = "All locations", only }: { value: string; onChange: (v: string) => void; allowAll?: boolean; id?: string; allLabel?: string; only?: string[] }) {
  const { data } = useApi<{ items: Location[] }>("/locations");
  return (
    <div className="field">
      <label htmlFor={id}>Location</label>
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
        {allowAll && <option value="">{allLabel}</option>}
        {data?.items.filter((l) => !only || only.includes(l.location_id)).map((l) => <option key={l.location_id} value={l.location_id}>{l.location_id} · {l.name}</option>)}
      </select>
    </div>
  );
}

/** `to` leads to the records behind the figure. A figure that could not be worked out ("—") is not a link. */
export function Stat({ label, value, unit, hint, to }: { label: string; value: ReactNode; unit?: string; hint?: string; to?: string }) {
  return (
    <div className="stat" role="group" aria-label={label}>
      <span className="stat-label">{label}</span>
      <span className="stat-value num">{to && value !== "—" ? <Link to={to} aria-label={`${label}: ${String(value)}, view details`}>{value}</Link> : value}{unit && <span className="stat-unit"> {unit}</span>}</span>
      {hint && <span className="stat-hint">{hint}</span>}
    </div>
  );
}

export const qs = (o: Record<string, string | number | undefined | null>) => {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(o)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
};
