import { useEffect, useState } from "react";
import { useApi } from "../useApi";
import type { Medication, Paged } from "../types";
import { PageHeader, qs } from "../components/Page";
import { DataTable } from "../components/DataTable";
import { ErrorBanner, Loading } from "../components/States";

const CATEGORIES = ["", "allergy", "analgesic", "antibiotic", "chronic", "gi", "respiratory", "specialty"];
const SIZE = 25;

export default function MedicationsPage() {
  const [q, setQ] = useState("");
  const [term, setTerm] = useState("");
  const [category, setCategory] = useState("");
  const [page, setPage] = useState(1);
  useEffect(() => { const t = setTimeout(() => { setTerm(q.trim()); setPage(1); }, 300); return () => clearTimeout(t); }, [q]);
  const { data, error, loading, reload } = useApi<Paged<Medication>>(`/medications${qs({ q: term, category, page, page_size: SIZE })}`);
  const pages = data ? Math.max(1, Math.ceil(data.total / SIZE)) : 1;
  return (
    <div className="page">
      <PageHeader title="Medication catalog">Synthetic catalog. Names are placeholders; no real products or clinical information.</PageHeader>
      <div className="toolbar">
        <div className="field"><label htmlFor="q">Search by name</label><input id="q" type="search" value={q} onChange={(e) => setQ(e.target.value)} maxLength={64} /></div>
        <div className="field"><label htmlFor="cat">Category</label>
          <select id="cat" value={category} onChange={(e) => { setCategory(e.target.value); setPage(1); }}>{CATEGORIES.map((c) => <option key={c} value={c}>{c || "All categories"}</option>)}</select></div>
      </div>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data && <Loading />}
      {data && (
        <>
          <p className="muted small" aria-live="polite">{data.total} medication{data.total === 1 ? "" : "s"}</p>
          <DataTable<Medication> caption="Medications" captionHidden rows={data.items} rowKey={(r) => r.med_id} empty="No medications match these filters." columns={[
            { key: "med_id", header: "ID" }, { key: "name", header: "Name" }, { key: "category", header: "Category" },
            { key: "shelf_life_days", header: "Shelf life (days)", numeric: true }, { key: "unit_cost", header: "Unit cost", numeric: true, render: (r) => r.unit_cost.toFixed(2) },
            { key: "supplier_id", header: "Supplier" },
          ]} />
          <Pager page={page} pages={pages} onPage={setPage} />
        </>
      )}
    </div>
  );
}

export function Pager({ page, pages, onPage }: { page: number; pages: number; onPage: (p: number) => void }) {
  if (pages <= 1) return null;
  return (
    <nav className="pager" aria-label="Pagination">
      <button type="button" className="btn btn-small" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
      <span>Page {page} of {pages}</span>
      <button type="button" className="btn btn-small" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button>
    </nav>
  );
}
