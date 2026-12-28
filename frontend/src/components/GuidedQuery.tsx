import { useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { ApiError } from "../api";
import { useSession } from "../session";
import { useApi } from "../useApi";
import { DataTable } from "./DataTable";
import { LocationSelect, qs } from "./Page";
import { ErrorBanner } from "./States";

const PERIODS = ["30", "90", "180"];
interface Category { category: string; label: string; filters: string[] }
type Row = Record<string, string | number | null>;
export interface QueryResult {
  category: string; label: string; as_of: string; location_id: string | null; med_id: string | null; supplier_id: string | null; days: number | null; cover_days?: number | null;
  summary: string[];
  tables: { title: string; columns: { key: string; label: string; numeric: boolean }[]; rows: Row[] }[];
  completeness: { of: string; total: number; assessed: number; unassessed: number; complete: boolean; unknown: { id: string; reason: string }[] } | null;
  limitations: string[];
  evidence: string[];
}

/** Percentages arrive as text ("<1%", "12.5%"); sort them as numbers, not letter by letter. */
export const sortKey = (v: string | number | null): string | number => {
  const m = typeof v === "string" ? /^([<>]?)(\d+(?:\.\d+)?)%$/.exec(v) : null;
  return m ? Number(m[2]) + (m[1] === "<" ? -0.5 : m[1] === ">" ? 0.5 : 0) : (v as string | number);
};

function Result({ r }: { r: QueryResult }) {
  const c = r.completeness;
  const scope = [r.location_id, r.med_id, r.supplier_id, r.days ? `last ${r.days} days` : null, r.cover_days ? `cover threshold ${r.cover_days} days` : null].filter(Boolean).join(" · ");
  return (
    <section className="card" aria-label="Query result">
      <h3>{r.label}</h3>
      <p className="muted small">{scope ? `${scope}. ` : ""}Data as of {r.as_of}. Prepared by the application from records; no language model.</p>
      {r.summary.map((s) => <p key={s}>{s}</p>)}
      {c && !c.complete && (
        <details>
          <summary>{c.unassessed} of {c.total} {c.of} could not be assessed, or have gaps</summary>
          <ul>{c.unknown.map((u) => <li key={`${u.id}:${u.reason}`}>{u.id}: {u.reason}</li>)}</ul>
        </details>
      )}
      {r.tables.map((t) => (
        <div key={t.title}>
          <h4>{t.title}</h4>
          <DataTable<Row> caption={t.title} captionHidden rows={t.rows.map((row, i) => ({ ...row, _row: i }))} rowKey={(row) => String(row._row)} empty="No rows."
            columns={t.columns.map((col) => ({ key: col.key, header: col.label, numeric: col.numeric, render: (row: Row) => row[col.key] ?? "—", sortValue: (row: Row) => sortKey(row[col.key]) }))} />
        </div>
      ))}
      <ul className="muted small">{r.limitations.map((l) => <li key={l}>{l}</li>)}</ul>
      {r.evidence.length > 0 && (
        <details>
          <summary>Evidence references ({r.evidence.length})</summary>
          <p className="small">{r.evidence.join(", ")}</p>
        </details>
      )}
    </section>
  );
}

export function GuidedQuery() {
  const { client } = useSession();
  const cats = useApi<{ items: Category[] }>("/assistant/categories");
  const meds = useApi<{ items: { med_id: string; name: string }[] }>("/medications?page_size=200");
  const sups = useApi<{ items: { supplier_id: string }[] }>("/suppliers");
  const [params] = useSearchParams();                       // a link may choose the form's category, location and period; the user still presses Show
  const [category, setCategory] = useState(params.get("lookup") ?? "inventory");
  const [loc, setLoc] = useState(params.get("location") ?? "");
  const [med, setMed] = useState("");
  const [sup, setSup] = useState("");
  const [days, setDays] = useState(PERIODS.includes(params.get("days") ?? "") ? params.get("days")! : "90");
  const [cover, setCover] = useState("30");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [result, setResult] = useState<QueryResult | null>(null);
  const filters = cats.data?.items.find((c) => c.category === category)?.filters ?? [];

  async function run(e: FormEvent) {
    e.preventDefault();
    if (filters.includes("location_id") && !loc) { setErr("Choose a location."); return; }
    setBusy(true); setErr(null); setResult(null);
    const used = (name: string, value: string) => (filters.includes(name) ? value : undefined);
    try {
      setResult(await client.get<QueryResult>(`/assistant/query${qs({ category, location_id: used("location_id", loc), med_id: used("med_id", med), supplier_id: used("supplier_id", sup), days: used("days", days), cover_days: used("cover_days", cover) })}`));
    } catch (x) { setErr(x instanceof ApiError ? x.message : "The query failed."); } finally { setBusy(false); }
  }

  return (
    <section aria-labelledby="gq">
      <h2 id="gq">Guided lookups</h2>
      <p className="muted small">Choose what to look up. The application selects the records and writes the answer; nothing you type is interpreted.</p>
      <form className="card" onSubmit={run} aria-busy={busy}>
        <div className="toolbar">
          <div className="field"><label htmlFor="gq-cat">Category</label>
            <select id="gq-cat" value={category} onChange={(e) => { setCategory(e.target.value); setResult(null); setErr(null); }}>
              {cats.data?.items.map((c) => <option key={c.category} value={c.category}>{c.label}</option>)}
            </select></div>
          {filters.includes("location_id") && <LocationSelect value={loc} onChange={setLoc} id="gq-loc" allLabel="Choose a location" />}
          {filters.includes("med_id") && (
            <div className="field"><label htmlFor="gq-med">Medication</label>
              <select id="gq-med" value={med} onChange={(e) => setMed(e.target.value)}>
                <option value="">All medications</option>
                {meds.data?.items.map((m) => <option key={m.med_id} value={m.med_id}>{m.med_id} · {m.name}</option>)}
              </select></div>
          )}
          {filters.includes("supplier_id") && (
            <div className="field"><label htmlFor="gq-sup">Supplier</label>
              <select id="gq-sup" value={sup} onChange={(e) => setSup(e.target.value)}>
                <option value="">All suppliers</option>
                {sups.data?.items.map((s) => <option key={s.supplier_id} value={s.supplier_id}>{s.supplier_id}</option>)}
              </select></div>
          )}
          {filters.includes("days") && (
            <div className="field"><label htmlFor="gq-days">Period</label>
              <select id="gq-days" value={days} onChange={(e) => setDays(e.target.value)}>
                {PERIODS.map((d) => <option key={d} value={d}>Last {d} days</option>)}
              </select></div>
          )}
          {filters.includes("cover_days") && (
            <div className="field"><label htmlFor="gq-cover">List cover above</label>
              <select id="gq-cover" value={cover} onChange={(e) => { setCover(e.target.value); setResult(null); }}>
                {["14", "30", "60", "90", "180"].map((d) => <option key={d} value={d}>{d} days</option>)}
              </select></div>
          )}
          <button type="submit" className="btn btn-primary" disabled={busy || !cats.data}>{busy ? "Working…" : "Show"}</button>
        </div>
      </form>
      {(err ?? cats.error ?? meds.error ?? sups.error) && <ErrorBanner message={(err ?? cats.error ?? meds.error ?? sups.error)!} />}
      {busy && <p className="state state-loading" role="status"><span className="spinner" aria-hidden="true" />Reading records…</p>}
      {result && <Result r={result} />}
    </section>
  );
}
