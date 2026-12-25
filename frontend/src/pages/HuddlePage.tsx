import { useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { ApiError } from "../api";
import { useSession } from "../session";
import { useApi } from "../useApi";
import { LocationSelect, PageHeader, qs } from "../components/Page";
import { ErrorBanner, Loading } from "../components/States";
import type { Task } from "./TasksPage";

interface Item { task_id: number; title: string; state: string; priority: string; owner: string | null; due_date: string | null; escalation_waiting: boolean }
interface Handoff { id: number; location_id: string; note: string | null; items: Item[]; omitted: number; created_by: string; created_at: string; acknowledged_by: string | null; acknowledged_at: string | null }
interface Access { username: string; admin: boolean; locations: string[] }

const when = (iso: string) => `${iso.slice(0, 16).replace("T", " ")} UTC`;
const requestId = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
const SHOWN = 5;

function TaskSummary({ title, filter, query, location, none }: { title: string; filter: Record<string, string>; query: string; location: string; none: string }) {
  const { data: answer, error, reload } = useApi<{ items: Task[]; total: number; today: string }>(`/tasks${qs({ ...filter, location, page_size: SHOWN })}`);
  const data = error ? undefined : answer;      // a failed refresh must not leave an older zero on screen
  return (
    <section className="card" aria-label={title}>
      <h2>{title}{data ? ` (${data.total})` : ""}</h2>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {!data && !error && <Loading />}
      {data && data.total === 0 && <p className="muted">{none} among recorded tasks.</p>}
      {data && query === "overdue" && <p className="muted small">Judged against today, {data.today} (UTC).</p>}
      {data && data.total > 0 && (
        <>
          <ul>{data.items.map((t) => <li key={t.id}>{t.location_id}: {t.title} <span className="muted small">({t.owner ?? "no owner"}{t.due_date && `, due ${t.due_date}`})</span></li>)}</ul>
          <Link to={`/tasks${qs({ location, ...(query ? { [query]: "1" } : {}) })}`}>{!query ? "Open the task list" : data.total > SHOWN ? `See all ${data.total} in tasks` : "Open in tasks"}</Link>
        </>
      )}
    </section>
  );
}

function HandoffEntry({ h, access, onAcknowledge, busy }: { h: Handoff; access: Access | null; onAcknowledge: (id: number) => void; busy: boolean }) {
  const mayAcknowledge = !h.acknowledged_by && !!access && access.locations.includes(h.location_id) && h.created_by !== access.username;
  return (
    <li>
      <p><strong>{h.location_id}</strong>, {when(h.created_at)} by {h.created_by}. {h.acknowledged_by ? `Acknowledged by ${h.acknowledged_by} on ${when(h.acknowledged_at ?? "")}.` : "Not yet acknowledged."}</p>
      {h.note && <p style={{ whiteSpace: "pre-wrap" }}>{h.note}</p>}
      <details>
        <summary>{h.items.length + h.omitted} unfinished tasks in handoff {h.id}</summary>
        <ul>{h.items.map((i) => (
          <li key={i.task_id}>{i.title} <span className="muted small">({i.priority}, {i.state === "in_progress" ? "in progress" : i.state}, {i.owner ?? "no owner"}{i.due_date && `, due ${i.due_date}`}{i.escalation_waiting && ", escalation waiting"})</span></li>
        ))}</ul>
        {h.omitted > 0 && <p className="muted">{h.omitted} more were not copied into this handoff.</p>}
      </details>
      {mayAcknowledge && <button type="button" className="btn btn-small" disabled={busy} onClick={() => onAcknowledge(h.id)}>Acknowledge handoff {h.id}</button>}
    </li>
  );
}

function Handoffs({ location, access }: { location: string; access: Access | null }) {
  const { client } = useSession();
  const [page, setPage] = useState(1);
  const { data, error, reload } = useApi<{ items: Handoff[]; total: number }>(`/handoffs${qs({ location, page, page_size: SHOWN })}`);
  const [note, setNote] = useState("");
  const [rid, setRid] = useState(requestId);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const pages = data ? Math.max(1, Math.ceil(data.total / SHOWN)) : 1;
  const waiting = useApi<{ total: number }>(`/handoffs${qs({ location, pending: "true", page_size: 1 })}`);
  const status = useRef<HTMLParagraphElement>(null);
  const mayWrite = !!location && !!access && access.locations.includes(location);

  async function run(work: () => Promise<string>) {
    setBusy(true); setErr(null); setMsg("");
    try { setMsg(await work()); } catch (x) { setErr(x instanceof ApiError ? x.message : "The change could not be saved."); }
    finally { setBusy(false); reload(); waiting.reload(); status.current?.focus(); }
  }
  function record(e: FormEvent) {
    e.preventDefault();
    const text = note.trim();
    if (text && text.length < 3) { setErr("A note needs at least 3 characters."); return; }
    void run(async () => {
      try {
        const made = await client.post<Handoff & { duplicate?: boolean }>("/handoffs", { request_id: rid, location_id: location, ...(text ? { note: text } : {}) });
        setRid(requestId()); setPage(1);
        if (made.duplicate) return `Handoff ${made.id} was already recorded on ${when(made.created_at)}; nothing new was copied. Press Record again for a new one.`;
        setNote("");
        return "Handoff recorded.";
      } catch (x) {
        if (x instanceof ApiError && (x.detail as { handoff_id?: number } | undefined)?.handoff_id) setRid(requestId());
        throw x;
      }
    });
  }
  const acknowledge = (id: number) => void run(async () => { await client.post(`/handoffs/${id}/acknowledge`, {}); return `Handoff ${id} acknowledged.`; });

  return (
    <section className="card" aria-label="Shift handoffs">
      <h2>Shift handoffs</h2>
      <p className="muted small">A handoff lists a location's unfinished tasks as they stood when it was written. It is not updated afterwards. Acknowledging it records only that it was read.</p>
      {err && <div className="banner banner-error" role="alert">{err}</div>}
      <p role="status" ref={status} tabIndex={-1}>{msg}</p>
      {waiting.data && !waiting.error && waiting.data.total > 0 && <p><strong>{waiting.data.total} not yet acknowledged</strong>, including any on older pages.</p>}
      {mayWrite ? (
        <form onSubmit={record} aria-label={`New handoff for ${location}`}>
          <label htmlFor="handoff-note">Note (optional)</label>
          <textarea id="handoff-note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} rows={2} />
          <p className="muted small">Operational information only. Never enter patient names, identifiers or medication orders.</p>
          <div className="actions"><button type="submit" className="btn btn-primary" disabled={busy}>Record handoff</button></div>
        </form>
      ) : access && <p className="muted small">{location ? `Writing a handoff needs task access at ${location}.` : "Choose a location to write a handoff."}</p>}
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {!data && !error && <Loading />}
      {data && !error && data.total === 0 && <p className="muted">No handoff is recorded{location ? ` for ${location}` : ""}.</p>}
      {data && data.total > 0 && <ul>{data.items.map((h) => <HandoffEntry key={h.id} h={h} access={access} busy={busy} onAcknowledge={acknowledge} />)}</ul>}
      {pages > 1 && (
        <nav className="toolbar" aria-label="Handoff pages">
          <button type="button" className="btn btn-small" disabled={page <= 1} onClick={() => setPage(page - 1)}>Newer</button>
          <span>Page {page} of {pages}</span>
          <button type="button" className="btn btn-small" disabled={page >= pages} onClick={() => setPage(page + 1)}>Older</button>
        </nav>
      )}
    </section>
  );
}

export default function HuddlePage() {
  const [params] = useSearchParams();
  const [location, setLocation] = useState(params.get("location") ?? "");
  const access = useApi<Access>("/tasks/access");
  return (
    <div className="page">
      <PageHeader title="Daily huddle">Escalations, overdue and urgent work and shift handoffs. Only what people have recorded appears here; stock figures are on the <Link to="/">overview</Link>.</PageHeader>
      <div className="toolbar"><LocationSelect value={location} onChange={setLocation} /></div>
      {access.error && <ErrorBanner message={access.error} onRetry={access.reload} />}
      <TaskSummary key={`escalated:${location}`} title="Escalations waiting" filter={{ escalated: "true" }} query="escalated" location={location} none="No escalation is waiting" />
      <TaskSummary key={`overdue:${location}`} title="Overdue tasks" filter={{ overdue: "true" }} query="overdue" location={location} none="Nothing is overdue" />
      <TaskSummary key={`urgent:${location}`} title="Urgent tasks" filter={{ priority: "urgent" }} query="" location={location} none="No unfinished urgent task" />
      <Handoffs key={location} location={location} access={access.data ?? null} />
    </div>
  );
}
