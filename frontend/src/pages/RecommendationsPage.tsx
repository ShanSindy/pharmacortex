import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { ApiError } from "../api";
import { useSession } from "../session";
import { canAct } from "../nav";
import { useApi } from "../useApi";
import type { Recommendation } from "../types";
import { LocationSelect, PageHeader, qs } from "../components/Page";
import { DataTable } from "../components/DataTable";
import { Badge, ErrorBanner, Loading } from "../components/States";
import { ExplanationPanel, explanationOf } from "../components/ExplanationPanel";
import { ReadinessPanel, readinessKey, readinessSummary } from "../components/ReadinessPanel";

const when = (iso?: string | null) => (iso ? `${iso.slice(0, 16).replace("T", " ")} UTC` : "\u2014");
const tone = (s: string) => (s === "accepted" ? "ok" : s === "rejected" ? "critical" : "warning");

function ReviewForm({ rec, onDone, onCancel, onConflict }: { rec: Recommendation; onDone: (msg: string) => void; onCancel: () => void; onConflict: (msg: string) => void }) {
  const { client } = useSession();
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function send(decision: "accepted" | "rejected", e?: FormEvent) {
    e?.preventDefault();
    if (note.trim().length < 3) { setErr("Add a review note of at least 3 characters."); return; }
    setBusy(true); setErr(null);
    try {
      const r = await client.post<{ note: string }>(`/recommendations/${rec.id}/review`, { decision, note: note.trim() });
      onDone(r.note);
    } catch (x) {
      if (x instanceof ApiError && x.status === 409) { onConflict("This recommendation was already reviewed by someone else. The list has been refreshed; your note was not saved."); return; }
      setErr(x instanceof ApiError ? x.message : "Review failed.");
    } finally { setBusy(false); }
  }
  const explanation = explanationOf(rec.rationale);
  return (
    <form className="card review" onSubmit={(e) => send("accepted", e)} aria-label={`Review ${rec.med_id} at ${rec.location_id}`}>
      <h2>Review {rec.med_id} at {rec.location_id}</h2>
      <p>Advised quantity <strong className="num">{rec.advised_qty}</strong> units (data as of {rec.as_of}). Your decision is recorded for audit; nothing is ordered.</p>
      <ReadinessPanel readiness={rec.readiness} />
      {explanation ? <ExplanationPanel explanation={explanation} /> : rec.rationale && <details><summary>Deterministic rationale</summary><dl className="kv">{Object.entries(rec.rationale).map(([k, v]) => <div key={k}><dt>{k.replace(/_/g, " ")}</dt><dd className="num">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd></div>)}</dl></details>}
      {err && <div className="banner banner-error" role="alert">{err}</div>}
      <label htmlFor="note">Review note (required)</label>
      <textarea id="note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} rows={3} aria-invalid={!!err} />
      <div className="actions">
        <button type="submit" className="btn btn-primary" disabled={busy}>Accept</button>
        <button type="button" className="btn btn-danger" disabled={busy} onClick={() => send("rejected")}>Reject</button>
        <button type="button" className="btn btn-ghost" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

/** An estimate, never an observed fact; no figure when the data behind it does not support one. */
function stockoutText(r: Recommendation) {
  const p = r.current_stockout_p_7d;
  if (p === null || p === undefined) {
    if (r.status !== "pending") return "—";
    return r.current_stockout_evidence === "no_recent_demand" ? "no recent demand" : "not available";
  }
  const pct = p < 0.01 ? "<1%" : p > 0.99 ? ">99%" : `${Math.round(p * 100)}%`;     // a simulation cannot show certainty
  return r.current_stockout_evidence === "ready" ? pct : `${pct} (data warnings)`;
}

export default function RecommendationsPage() {
  const { user, client } = useSession();
  const [status, setStatus] = useState("pending");
  const [loc, setLoc] = useState("");
  const [rd, setRd] = useState("");
  const path = `/recommendations${qs({ status })}`;
  const { data, error, loading, reload } = useApi<{ items: Recommendation[]; estimate_data_date?: string }>(path);
  const [active, setActive] = useState<Recommendation | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [genErr, setGenErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const analyst = canAct(user?.role, "analyst");
  const rows = (data?.items ?? []).filter((r) => (!loc || r.location_id === loc) && (!rd || readinessKey(r.readiness) === rd));

  async function generate() {
    setBusy(true); setGenErr(null); setMsg(null);
    try {
      const r = await client.post<{ created: number; skipped?: number }>(`/recommendations/generate${qs({ location: loc })}`);
      setMsg(`${r.created} new advisory recommendation${r.created === 1 ? "" : "s"} created for review.` + (r.skipped ? ` ${r.skipped} series lack records and were not assessed.` : "")); reload();
    } catch (x) { setGenErr(x instanceof ApiError ? x.message : "Generation failed."); } finally { setBusy(false); }
  }

  return (
    <div className="page">
      <PageHeader title="Replenishment recommendations">Deterministic reorder-point recommendations. Advisory only: an analyst records a decision, and the system never places orders.</PageHeader>
      <div className="toolbar">
        <div className="field"><label htmlFor="st">Status</label>
          <select id="st" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="pending">Pending review</option><option value="accepted">Accepted</option><option value="rejected">Rejected</option><option value="">All</option>
          </select></div>
        <LocationSelect value={loc} onChange={setLoc} />
        <div className="field"><label htmlFor="rd">Data readiness</label>
          <select id="rd" value={rd} onChange={(e) => setRd(e.target.value)}>
            <option value="">All</option><option value="not_ready">Not ready</option><option value="ready_with_warnings">Ready with limitations</option><option value="ready">Ready</option>
            <option value="not_assessed">Not assessed</option><option value="no_evidence">No readiness evidence</option><option value="unreadable">Readiness unreadable</option>
          </select></div>
        {analyst && <button type="button" className="btn btn-primary" onClick={generate} disabled={busy}>{busy ? "Generating…" : "Generate recommendations"}</button>}
      </div>
      {msg && <div className="banner banner-ok" role="status">{msg}</div>}
      {genErr && <ErrorBanner message={genErr} />}
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data && <Loading />}
      {active && <ReviewForm rec={active} onCancel={() => setActive(null)} onDone={(m) => { setActive(null); setMsg(m); reload(); }} onConflict={(m) => { setActive(null); setMsg(null); setGenErr(m); reload(); }} />}
      {data?.estimate_data_date && <p className="muted small">Stockout risk is a model estimate from data up to {data.estimate_data_date}, not an observed fact. It is not part of the stored recommendation.</p>}
      {data && (
        <DataTable<Recommendation> caption="Recommendations" captionHidden rows={rows} rowKey={(r) => String(r.id)}
          empty={rd || loc ? "No recommendations match these filters." : status === "pending" ? (analyst ? "Nothing waiting for review. Generate recommendations to create new ones." : "Nothing waiting for review.") : "No recommendations match."}
          columns={[
            { key: "med_id", header: "Medication" }, { key: "location_id", header: "Location" },
            { key: "advised_qty", header: "Advised qty", numeric: true }, { key: "as_of", header: "As of" },
            { key: "current_stockout_p_7d", header: "Stockout risk estimate (7 days)", numeric: true, sortValue: (r) => r.current_stockout_p_7d ?? -1,
              render: (r) => stockoutText(r) },
            { key: "readiness", header: "Readiness", render: (r) => { const s = readinessSummary(r.readiness); return <Badge tone={s.tone}>{s.text}</Badge>; } },
            { key: "created_at", header: "Created", render: (r) => when(r.created_at) },
            // a row still waiting for review has no reviewer: when every listed row is waiting, those columns say nothing
            ...(status === "pending" && rows.every((r) => r.status === "pending") ? [] : [
              { key: "status", header: "Status", render: (r: Recommendation) => <Badge tone={tone(r.status)}>{r.status}</Badge> },
              { key: "reviewed_by", header: "Reviewer", render: (r: Recommendation) => r.reviewed_by ? <span title={r.review_note ?? ""}>{r.reviewed_by}</span> : "—" },
              { key: "reviewed_at", header: "Reviewed", render: (r: Recommendation) => when(r.reviewed_at) },
              { key: "review_note", header: "Review note", render: (r: Recommendation) => r.review_note ?? "—" },
            ]),
            { key: "task", header: "Follow-up", render: (r: Recommendation) => <Link to={`/tasks${qs({ location: r.location_id, recommendation: r.id, med: r.med_id })}`} aria-label={`Raise task for ${r.med_id} at ${r.location_id}`}>Raise task</Link> },
            ...(analyst ? [{ key: "act", header: "Action", render: (r: Recommendation) => r.status === "pending"
              ? <button type="button" className="btn btn-small" aria-label={`Review ${r.med_id} at ${r.location_id}`} onClick={() => { setMsg(null); setActive(r); }}>Review</button> : "—" }] : []),
          ]} />
      )}
    </div>
  );
}
