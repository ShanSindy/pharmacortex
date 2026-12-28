import { useEffect, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { ApiError } from "../api";
import { useSession } from "../session";
import { useApi } from "../useApi";
import { RoleHere } from "../components/TaskAccess";
import { LocationSelect, PageHeader, qs } from "../components/Page";
import { DataTable } from "../components/DataTable";
import { Badge, ErrorBanner, Loading } from "../components/States";
import { OUTCOMES, Resolutions, type Resolution } from "../components/Resolutions";

export const KINDS: Record<string, string> = {
  restock: "Restocking", supply_shortage: "Supply shortage", inventory_discrepancy: "Inventory discrepancy", equipment: "Equipment or operations",
  supplier_followup: "Supplier follow-up", expiry_review: "Expiry review", other: "Other",
};
const STATES: Record<string, string> = { open: "Open", in_progress: "In progress", done: "Done", cancelled: "Cancelled" };
const PRIORITIES: Record<string, string> = { urgent: "Urgent", high: "High", normal: "Normal" };
const DID: Record<string, string> = {
  create: "created the task", claim: "claimed it", assign: "assigned it", release: "released it", complete: "completed it", cancel: "cancelled it",
  reopen: "reopened it", resolve: "recorded a resolution", comment: "commented", escalate: "escalated it", acknowledge: "acknowledged the escalation", update: "changed its priority or due date",
};

export interface Task {
  id: number; version: number; location_id: string; med_id: string | null; kind: string; priority: string; title: string; state: string;
  owner: string | null; created_by: string; due_date: string | null; overdue: boolean; recommendation_id: number | null; po_id: string | null; source_data_date: string | null;
  escalation: { reason: string; by: string; at: string; acknowledged_by: string | null; acknowledged_at: string | null } | null;
}
interface Detail extends Task {
  data_as_of: string | null;
  resolutions?: Resolution[]; may_resolve?: boolean; stock_record?: { on_hand: number; as_of: string } | null;
  source: { kind: string; id: string | number; status?: string; as_of?: string; advised_qty?: number; order_date?: string; expected_date?: string; receipt_date?: string | null } | null;
  history: { at: string; by: string; action: string; from_state: string | null; to_state: string; owner: string | null; note: string | null; changes: string | null }[];
}
interface Access { username: string; admin: boolean; locations: string[]; supervises: string[] }

const when = (iso: string) => `${iso.slice(0, 16).replace("T", " ")} UTC`;
const unfinished = (t: Task) => t.state === "open" || t.state === "in_progress";
/** One id per filled-in form, so a double submission or a retry after a lost answer does not create a second task. */
const requestId = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;

export function escalationText(t: Task) {
  if (!t.escalation) return "—";
  if (t.escalation.acknowledged_by) return `Acknowledged by ${t.escalation.acknowledged_by}`;
  return unfinished(t) ? "Waiting for acknowledgement" : "Closed without acknowledgement";
}

/** The page and choices the reader is on, ignoring a jump within the page. */
const here = () => window.location.pathname + window.location.search;

function NewTaskForm({ access, initial, onDone, onCancel, onRefused }: { onRefused: () => void; access: Access; initial: URLSearchParams; onDone: (msg: string, id: number, from: string) => void; onCancel: () => void }) {
  const { client } = useSession();
  // read once: navigating while the form is open must not change or drop the link it was opened with
  const [from] = useState(() => {
    const rec = initial.get("recommendation") ?? "";
    const kind = initial.get("kind") ?? "";
    return { linked: /^[1-9][0-9]{0,8}$/.test(rec) ? rec : null, location: initial.get("location") ?? "", med: initial.get("med") ?? "", kind: Object.hasOwn(KINDS, kind) ? kind : null };
  });
  const linked = from.linked;
  const asked = from.location;
  const [rid] = useState(requestId);
  const [location, setLocation] = useState(access.locations.includes(asked) ? asked : access.locations[0]);
  const [kind, setKind] = useState(from.kind ?? (linked ? "restock" : "other"));
  const [priority, setPriority] = useState("normal");
  const [title, setTitle] = useState(linked ? `Restock ${from.med}`.trim() : from.kind && from.med ? `${KINDS[from.kind as keyof typeof KINDS]}: ${from.med}` : "");
  const [med, setMed] = useState(from.med);
  const [due, setDue] = useState("");
  const [po, setPo] = useState("");
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [invalid, setInvalid] = useState<"title" | "note" | null>(null);
  const about = (field: "title" | "note") => (invalid === field ? { "aria-invalid": true, "aria-describedby": "nt-error" } : {});
  const corrected = (field: "title" | "note") => { if (invalid === field) { setInvalid(null); setErr(null); } };
  const blocked = (!!linked || !!from.kind) && asked !== "" && !access.locations.includes(asked);

  const [saved, setSaved] = useState<{ id: number; existing: boolean } | null>(null);
  const item = med.trim().toUpperCase();
  // shown before saving, so work already under way is joined rather than raised again
  const open = useApi<{ items: Task[]; total: number }>(/^MED-\d{3}$/.test(item) && !blocked ? `/tasks${qs({ location, med: item, page_size: 5 })}` : null);

  async function send(e: FormEvent) {
    e.preventDefault();
    // a message about one field is tied to it and takes the reader there
    const wrong = (field: "title" | "note", message: string) => { setErr(message); setInvalid(field); document.getElementById(`nt-${field}`)?.focus(); };
    setInvalid(null);
    if (title.trim().length < 3) return wrong("title", "Give the task a title of at least 3 characters.");
    if (note.trim() && note.trim().length < 3) return wrong("note", "A note needs at least 3 characters.");
    setBusy(true); setErr(null);
    const sentFrom = here();      // the browser's address moves as soon as the reader navigates, before the next page has loaded
    try {
      const body: Record<string, unknown> = { request_id: rid, location_id: location, kind, priority, title: title.trim() };
      if (med.trim()) body.med_id = med.trim().toUpperCase();
      if (due) body.due_date = due;
      if (po.trim() && !linked) body.po_id = po.trim().toUpperCase();
      if (linked) body.recommendation_id = Number(linked);
      if (note.trim()) body.note = note.trim();
      const t = await client.post<Task & { duplicate?: boolean }>("/tasks", body);
      onDone(`Task ${t.id} ${t.duplicate ? "was already recorded" : "recorded"}. Nothing was ordered and no stock figure changed.`, t.id, sentFrom);
    } catch (x) {
      const earlier = x instanceof ApiError ? (x.detail as { task_id?: number; existing?: boolean } | undefined) : undefined;
      if (earlier?.task_id) setSaved({ id: earlier.task_id, existing: !!earlier.existing });
      if (refused(x)) onRefused();
      setErr(x instanceof ApiError ? x.message : "The task could not be saved.");
    } finally { setBusy(false); }
  }

  if (blocked) return (
    <div className="banner banner-error" role="alert">
      <span>You do not have task access at {asked}, so this follow-up cannot be raised by you.</span>
      <button type="button" className="btn btn-small" onClick={onCancel}>Close</button>
    </div>
  );
  return (
    <form className="card" onSubmit={send} aria-label="New task">
      <h2>New task</h2>
      <p className="muted small">Synthetic operational information only. Never enter patient names, identifiers or medication orders.</p>
      {linked && <p>Linked to recommendation {linked}. The task records who is following it up; it does not accept the recommendation or order anything.</p>}
      {err && <div id="nt-error" className="banner banner-error" role="alert">{err}</div>}
      {saved && <button type="button" className="btn" onClick={() => onDone(saved.existing ? `Task ${saved.id} was already following this up; nothing new was recorded.` : `Task ${saved.id} is the one recorded earlier; your later edits were not saved to it.`, saved.id, here())}>Open task {saved.id}</button>}
      {/* only an answer about exactly this item and location: an earlier answer stays in state while another is asked for */}
      {/^MED-\d{3}$/.test(item) && !open.loading && !open.error && !!open.data?.total && open.data.items.every((t) => t.location_id === location && t.med_id === item) && (
        <p role="status">Unfinished at {location} for {item}: {open.data.items.map((t) => `task ${t.id} (${KINDS[t.kind as keyof typeof KINDS] ?? t.kind})`).join(", ")}{open.data.total > open.data.items.length ? ` and ${open.data.total - open.data.items.length} more` : ""}. Add to one of these if it is the same work.</p>
      )}
      <div className="toolbar">
        <div className="field"><label htmlFor="nt-loc">Task location</label>
          <select id="nt-loc" value={location} onChange={(e) => setLocation(e.target.value)} disabled={!!linked}>{access.locations.map((l) => <option key={l}>{l}</option>)}</select></div>
        <div className="field"><label htmlFor="nt-kind">Type</label>
          <select id="nt-kind" value={kind} onChange={(e) => setKind(e.target.value)}>{Object.entries(KINDS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
        <div className="field"><label htmlFor="nt-pri">Priority</label>
          <select id="nt-pri" value={priority} onChange={(e) => setPriority(e.target.value)}>{Object.entries(PRIORITIES).reverse().map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
        <div className="field"><label htmlFor="nt-due">Due date (optional)</label><input id="nt-due" type="date" value={due} onChange={(e) => setDue(e.target.value)} /></div>
        <div className="field"><label htmlFor="nt-med">Medication id (optional)</label><input id="nt-med" value={med} onChange={(e) => setMed(e.target.value)} maxLength={16} disabled={!!linked} placeholder="MED-001" /></div>
        {!linked && <div className="field"><label htmlFor="nt-po">Order number (optional)</label><input id="nt-po" value={po} onChange={(e) => setPo(e.target.value)} maxLength={16} placeholder="PO-000001" /></div>}
      </div>
      <div className="field"><label htmlFor="nt-title">Title</label>
        <input id="nt-title" value={title} onChange={(e) => { setTitle(e.target.value); corrected("title"); }} maxLength={120} {...about("title")} /></div>
      <div className="field"><label htmlFor="nt-note">Note (optional)</label>
        <textarea id="nt-note" value={note} onChange={(e) => { setNote(e.target.value); corrected("note"); }} maxLength={500} rows={2} {...about("note")} /></div>
      <div className="actions">
        <button type="submit" className="btn btn-primary" disabled={busy}>Save task</button>
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={onCancel}>Cancel</button>
      </div>
    </form>
  );
}

/** The server refused a change as not this person's to make (a task outside their locations answers as missing): what the page offers may be out of date. */
const refused = (x: unknown) => x instanceof ApiError && (x.status === 403 || x.status === 404);

function SourceRecord({ t }: { t: Detail }) {
  const s = t.source;
  if (!s) return null;
  return (
    <p>
      {s.kind === "recommendation"
        ? <>Recommendation {s.id} (data as of {s.as_of}): {s.advised_qty} units advised, decision <strong>{s.status}</strong>.</>
        : <>Order {s.id}: ordered {s.order_date}, expected {s.expected_date}, {s.receipt_date ? `receipt recorded ${s.receipt_date}` : "no receipt recorded"}.</>}
      {" "}<span className="muted small">Raised on data of {t.source_data_date ?? "an unknown date"}; current data date {t.data_as_of ?? "unknown"}. Completing this task changes neither.</span>
    </p>
  );
}

function TaskDetail({ id, access, onChanged, onClose, onRefused }: { id: number; access: Access; onChanged: () => void; onClose: () => void; onRefused: () => void }) {
  const { client } = useSession();
  const { data: t, error, loading, reload } = useApi<Detail>(`/tasks/${id}`);
  const involved = !!t && (access.admin || access.supervises.includes(t.location_id) || t.owner === access.username || t.created_by === access.username);
  const assignees = useApi<{ items: string[] }>(involved && t && unfinished(t) ? `/tasks/assignees${qs({ location: t.location_id })}` : null);
  const [note, setNote] = useState("");
  const [owner, setOwner] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  const shown = t?.id === id;
  // the panel opens above the table, and the pressed button often disappears after an action: keep the focus on the panel
  useEffect(() => { if (shown) heading.current?.focus(); }, [shown, t?.history.length]);

  async function act(action: string, extra: Record<string, string> = {}) {
    if (!t) return;
    const text = note.trim();
    if (["cancel", "reopen", "comment", "escalate"].includes(action) && text.length < 3) { setErr("Write a note of at least 3 characters first."); return; }
    setBusy(true); setErr(null); setDone("");
    try {
      await client.post(`/tasks/${t.id}/actions`, { action, version: t.version, ...(text.length >= 3 ? { note: text } : {}), ...extra });
      setNote(""); setOwner(""); setDone("Change saved.");
    } catch (x) {
      setErr(x instanceof ApiError ? x.message : "The change could not be saved.");
      if (refused(x)) onRefused();
    } finally { setBusy(false); reload(); onChanged(); }
  }

  if (error) return <><ErrorBanner message={error} onRetry={reload} /><button type="button" className="btn btn-small" onClick={onClose}>Close task</button></>;
  if (!t || t.id !== id) return <Loading label="Loading task" />;
  // what was read before may be on screen while it is read again: a change sent from it would be refused as out of date
  const button = (action: string, label: string, primary = false) =>
    <button type="button" className={`btn${primary ? " btn-primary" : ""}`} disabled={busy || loading} onClick={() => act(action)}>{label}</button>;
  const open = unfinished(t);
  return (
    <section className="card" aria-label={`Task ${t.id}`}>
      <h2 ref={heading} tabIndex={-1}>Task {t.id}: {t.title}</h2>
      <p role="status" className="muted small">{done}</p>
      <dl className="kv-row">
        <div><dt>State</dt><dd>{STATES[t.state]}</dd></div>
        <div><dt>Location</dt><dd>{t.location_id}</dd></div>
        <div><dt>Type</dt><dd>{KINDS[t.kind]}</dd></div>
        <div><dt>Priority</dt><dd>{PRIORITIES[t.priority]}</dd></div>
        <div><dt>Owner</dt><dd>{t.owner ?? "none"}</dd></div>
        <div><dt>Due</dt><dd>{t.due_date ?? "no date"}{t.overdue && " (overdue)"}</dd></div>
        {t.med_id && <div><dt>Medication</dt><dd>{t.med_id}</dd></div>}
      </dl>
      {t.escalation && <p><Badge tone={t.escalation.acknowledged_by ? "info" : "warning"}>Escalated</Badge> by {t.escalation.by} on {when(t.escalation.at)}: {t.escalation.reason}. {escalationText(t)}.</p>}
      <SourceRecord t={t} />
      {t.kind === "inventory_discrepancy" && <Resolutions task={t} resolutions={t.resolutions ?? []} stockNow={t.stock_record ?? null} mayResolve={!!t.may_resolve} stale={loading}
        onChanged={() => { reload(); onChanged(); }} onRefused={onRefused} />}
      <h3>History</h3>
      <ol>
        {t.history.map((e, i) => (
          <li key={i}>{when(e.at)}: {e.by} {DID[e.action] ?? e.action}{e.from_state && e.from_state !== e.to_state ? ` (${STATES[e.from_state]} to ${STATES[e.to_state]})` : ""}
            {e.action === "assign" && ` to ${e.owner}`}{e.changes && ` (${e.action === "resolve" ? OUTCOMES[e.changes] ?? e.changes : e.changes})`}{e.note && `: ${e.note}`}</li>
        ))}
      </ol>
      {err && <div className="banner banner-error" role="alert">{err}</div>}
      <label htmlFor="task-note">Note (required to comment, escalate, cancel or reopen)</label>
      <textarea id="task-note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} rows={2} />
      <div className="actions">
        {t.state === "open" && (!t.owner || t.owner === access.username) && button("claim", "Claim", true)}
        {t.state === "in_progress" && involved && button("complete", "Complete", true)}
        {open && t.owner && involved && button("release", "Release")}
        {button("comment", "Comment")}
        {open && (!t.escalation || t.escalation.acknowledged_by) && button("escalate", "Escalate")}
        {open && t.escalation && !t.escalation.acknowledged_by && t.escalation.by !== access.username && button("acknowledge", "Acknowledge escalation")}
        {open && involved && button("cancel", "Cancel task")}
        {!open && involved && (t.may_resolve || !t.resolutions?.some((r) => r.current)) && button("reopen", "Reopen")}
        <button type="button" className="btn btn-ghost" onClick={onClose}>Close panel</button>
      </div>
      {open && involved && assignees.data && (
        <div className="toolbar">
          <div className="field"><label htmlFor="task-owner">Assign to</label>
            <select id="task-owner" value={owner} onChange={(e) => setOwner(e.target.value)}>
              <option value="">Choose a person</option>{assignees.data.items.map((u) => <option key={u}>{u}</option>)}
            </select></div>
          <button type="button" className="btn" disabled={busy || loading || !owner} onClick={() => act("assign", { owner })}>Assign</button>
        </div>
      )}
    </section>
  );
}

export default function TasksPage() {
  const [params, setParams] = useSearchParams();
  const [loc, setLoc] = useState(params.get("location") ?? "");
  const [state, setState] = useState("unfinished");
  const [mine, setMine] = useState(false);
  const [unowned, setUnowned] = useState(params.get("unowned") === "1");
  const [overdue, setOverdue] = useState(params.get("overdue") === "1");
  const [escalated, setEscalated] = useState(params.get("escalated") === "1");
  const [page, setPage] = useState(1);
  const [creating, setCreating] = useState(!!params.get("recommendation") || !!params.get("kind"));      // opened from the evidence that prompts it
  // the open task is named in the address, so a link, a reload and the panel agree
  const active = /^[1-9]\d{0,8}$/.test(params.get("task") ?? "") ? Number(params.get("task")) : null;
  const onPage = useRef(true);      // a save that answers after the reader has left must not bring them back
  useEffect(() => { onPage.current = true; return () => { onPage.current = false; }; }, []);
  const [path] = useState(() => window.location.pathname);
  const left = () => !onPage.current || window.location.pathname !== path;      // gone elsewhere, even while the next page is still loading
  const show = (id: number | null, drop: string[] = []) => {
    if (left()) return;
    const next = new URLSearchParams(params);
    for (const key of ["task", ...drop]) next.delete(key);
    if (id !== null) next.set("task", String(id));
    setParams(next, { replace: true });
  };
  const [msg, setMsg] = useState<string | null>(null);
  const size = 25;
  const access = useApi<Access>("/tasks/access");
  const nowhere = access.data?.locations.length === 0;
  // a location the reader does not belong to is never asked for: the filter falls back to their own locations
  const place = access.data?.locations.includes(loc) ? loc : "";
  const { data, error, loading, reload } = useApi<{ items: Task[]; total: number; locations: string[]; today: string; data_as_of: string | null }>(
    access.data && !nowhere ? `/tasks${qs({ location: place, state, mine: mine ? "true" : "", unowned: unowned ? "true" : "", overdue: overdue ? "true" : "", escalated: escalated ? "true" : "", page, page_size: size })}` : null);
  // membership can be withdrawn while the page is open: a refusal, or a different scope in an answer, drops what was read and asks again
  const { cache } = useSession();
  const scope = data?.locations.join();
  const mine_ = access.data?.locations.join();
  const reloadAccess = access.reload;
  useEffect(() => {
    if (mine_ !== undefined && (error || (scope !== undefined && scope !== mine_))) reloadAccess();
  }, [error, scope, mine_, reloadAccess]);
  const known = useRef(mine_);
  useEffect(() => {
    if (known.current !== undefined && known.current !== mine_) { cache.clear(); if (!left()) setParams((p) => { p.delete("task"); return p; }, { replace: true }); setCreating(false); setPage(1); setMsg("Your task-team access changed, so the page was read again."); reload(); }
    known.current = mine_;
  }, [mine_, cache, reload, setParams]);
  const filtered = !!(place || mine || unowned || overdue || escalated || state !== "unfinished");
  const pages = data ? Math.max(1, Math.ceil(data.total / size)) : 1;
  const set = <T,>(f: (v: T) => void) => (v: T) => { f(v); setPage(1); };
  const leaveForm = () => { setCreating(false); if (params.get("recommendation") || params.get("kind")) show(active, ["recommendation", "kind"]); };

  return (
    <div className="page">
      <PageHeader title="Operational tasks">Who is following up on what. A task never orders, receives or adjusts stock, and it contains no patient information.</PageHeader>
      <div className="toolbar">
        <LocationSelect value={place} onChange={set(setLoc)} only={access.data?.locations ?? []} />
        <div className="field"><label htmlFor="t-state">Show</label>
          <select id="t-state" value={state} onChange={(e) => set(setState)(e.target.value)}>
            <option value="unfinished">Unfinished</option>{Object.entries(STATES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}<option value="all">All</option>
          </select></div>
        <label className="check"><input type="checkbox" checked={mine} onChange={(e) => set(setMine)(e.target.checked)} /> Only mine</label>
        <label className="check"><input type="checkbox" checked={unowned} onChange={(e) => set(setUnowned)(e.target.checked)} /> No owner</label>
        <label className="check"><input type="checkbox" checked={overdue} onChange={(e) => set(setOverdue)(e.target.checked)} /> Overdue</label>
        <label className="check"><input type="checkbox" checked={escalated} onChange={(e) => set(setEscalated)(e.target.checked)} /> Escalation waiting</label>
        {access.data && access.data.locations.length > 0 && <button type="button" className="btn btn-primary" onClick={() => { setMsg(null); setCreating(true); }}>New task</button>}
      </div>
      <RoleHere access={access.error ? undefined : access.data} location={place} />
      {nowhere && <p className="muted">You are not a member of any location's task team, so no tasks are shown to you. An administrator grants membership.</p>}
      {access.error && <ErrorBanner message={access.error} onRetry={access.reload} />}
      {msg && <div className="banner banner-ok" role="status">{msg}</div>}
      {creating && access.data && access.data.locations.length > 0 && <NewTaskForm access={access.data} initial={params} onRefused={reloadAccess} onCancel={leaveForm} onDone={(m, id, from) => { setCreating(false); if (here() === from) show(id, ["recommendation", "kind"]); setMsg(m); reload(); }} />}
      {active !== null && access.data && <TaskDetail key={active} id={active} access={access.data} onChanged={reload} onRefused={reloadAccess} onClose={() => show(null)} />}
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data && <Loading />}
      {data && !error && !nowhere && scope === mine_ && (
        <>
          <p className="muted small">Overdue is judged against today, {data.today} (UTC). Inventory figures elsewhere are as of the data date, {data.data_as_of ?? "unknown"}.</p>
          <DataTable<Task> caption="Tasks" captionHidden stack rows={data.items} rowKey={(t) => String(t.id)}
            empty={filtered ? "No recorded tasks match these filters." : "No unfinished tasks are recorded. This does not mean there is nothing to do."}
            columns={[
              { key: "priority", header: "Priority", sortValue: (t) => ({ urgent: 0, high: 1, normal: 2 })[t.priority] ?? 3,
                render: (t) => <Badge tone={t.priority === "urgent" ? "critical" : t.priority === "high" ? "warning" : "neutral"}>{PRIORITIES[t.priority]}</Badge> },
              { key: "title", header: "Task", render: (t) => <button type="button" className="btn btn-small" onClick={() => show(t.id)} aria-label={`Open task ${t.id}: ${t.title}`}>{t.title}</button> },
              { key: "location_id", header: "Location" },
              { key: "kind", header: "Type", render: (t) => KINDS[t.kind] },
              { key: "state", header: "State", render: (t) => STATES[t.state] },
              { key: "owner", header: "Owner", render: (t) => t.owner ?? "none" },
              { key: "due_date", header: "Due", sortValue: (t) => t.due_date ?? "9999", render: (t) => t.overdue ? <Badge tone="critical">Overdue {t.due_date}</Badge> : t.due_date ?? "no date" },
              { key: "escalation", header: "Escalation", sortValue: (t) => escalationText(t), render: (t) => escalationText(t) },
            ]} />
          {pages > 1 && (
            <nav className="toolbar" aria-label="Task pages">
              <button type="button" className="btn btn-small" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous page</button>
              <span>Page {page} of {pages} ({data.total} tasks)</span>
              <button type="button" className="btn btn-small" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next page</button>
            </nav>
          )}
        </>
      )}
    </div>
  );
}
