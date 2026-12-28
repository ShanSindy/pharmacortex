import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { ApiError } from "../api";
import { useSession } from "../session";
import { useMembership, useScoped, type Access, type Membership } from "../useMembership";
import { RoleHere } from "../components/TaskAccess";
import { LocationSelect, PageHeader, qs } from "../components/Page";
import { ErrorBanner, Loading } from "../components/States";
import { DataTable } from "../components/DataTable";
import type { Task } from "./TasksPage";

interface Item { task_id: number; title: string; state: string; priority: string; owner: string | null; due_date: string | null; escalation_waiting: boolean }
interface Handoff { id: number; location_id: string; note: string | null; items: Item[]; omitted: number; created_by: string; created_at: string; acknowledged_by: string | null; acknowledged_at: string | null }

const when = (iso: string) => `${iso.slice(0, 16).replace("T", " ")} UTC`;
const requestId = () => globalThis.crypto?.randomUUID?.() ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
const SHOWN = 5;

function TaskSummary({ title, filter, query, location, none, who }: { title: string; filter: Record<string, string>; query: string; location: string; none: string; who: Membership }) {
  // a failed or out-of-scope answer is not shown, so an older zero cannot stay on screen
  const { data, error, reload } = useScoped<{ items: Task[]; total: number; locations: string[]; today: string }>(`/tasks${qs({ ...filter, location, page_size: SHOWN })}`, who);
  return (
    <section className="card" aria-label={title}>
      <h2>{title}{data ? ` (${data.total})` : ""}</h2>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {!data && !error && <Loading />}
      {data && data.total === 0 && <p className="muted">{none} among recorded tasks.</p>}
      {data && query === "overdue" && <p className="muted small">Judged against today, {data.today} (UTC).</p>}
      {data && data.total > 0 && (
        <>
          <ul>{data.items.map((t) => <li key={t.id}>{t.location_id}: <Link to={`/tasks?task=${t.id}`}>{t.title}</Link> <span className="muted small">({t.owner ?? "no owner"}{t.due_date && `, due ${t.due_date}`})</span></li>)}</ul>
          <Link to={`/tasks${qs({ location, ...(query ? { [query]: "1" } : {}) })}`}>{!query ? "Open the task list" : data.total > SHOWN ? `See all ${data.total} in tasks` : "Open in tasks"}</Link>
        </>
      )}
    </section>
  );
}

interface Work {
  location_id: string;
  now: { unfinished: number; unowned: number; overdue: number; escalations_waiting: number; discrepancies_unfinished: number };
  period: { raised: number; completed: number; cancelled: number; reopened: number; median_days_to_complete: number | null; handoffs_written: number; handoffs_unacknowledged: number };
  discrepancy: { open: number; in_progress: number; awaiting_resolution: number; record_wrong_not_checked: number; investigations_completed: number; resolutions_recorded: number;
    resolutions_inconclusive: number; reopenings: number; median_days_to_resolution: number | null };
}

/** One sortable numeric column of the discrepancy counts. */
const found = (key: Exclude<keyof Work["discrepancy"], "median_days_to_resolution">, header: string) =>
  ({ key, header, numeric: true, sortValue: (w: Work) => w.discrepancy[key], render: (w: Work) => w.discrepancy[key] });

/** Counts per location, never per person. */
function TeamWork({ location, who }: { location: string; who: Membership }) {
  const { data, error, reload } = useScoped<{ days: number; locations: string[]; items: Work[] }>(`/tasks/summary${qs({ location })}`, who);
  return (
    <section className="card" aria-label="Recorded work by location">
      <h2>Recorded work by location</h2>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {!data && !error && <Loading />}
      {data && !error && (
        <>
          <p className="muted small">Tables headed "now" are as recorded now, however old the work; the others count the last {data.days} days. These count records that people made, not work done off the record, and are not a measure of safety or of anyone's performance.</p>
          <DataTable caption="Open work now" rows={data.items} rowKey={(w) => w.location_id} columns={[
            { key: "location_id", header: "Location", render: (w) => w.location_id },
            { key: "unfinished", header: "Unfinished", numeric: true, sortValue: (w: Work) => w.now.unfinished, render: (w) => w.now.unfinished },
            { key: "unowned", header: "No owner", numeric: true, sortValue: (w: Work) => w.now.unowned, render: (w) => w.now.unowned },
            { key: "overdue", header: "Overdue", numeric: true, sortValue: (w: Work) => w.now.overdue, render: (w) => w.now.overdue },
            { key: "escalations", header: "Escalations waiting", numeric: true, sortValue: (w: Work) => w.now.escalations_waiting, render: (w) => w.now.escalations_waiting },
            { key: "discrepancies", header: "Discrepancy follow-ups", numeric: true, sortValue: (w: Work) => w.now.discrepancies_unfinished, render: (w) => w.now.discrepancies_unfinished },
          ]} />
          <DataTable caption={`Last ${data.days} days`} rows={data.items} rowKey={(w) => w.location_id} columns={[
            { key: "location_id", header: "Location", render: (w) => w.location_id },
            { key: "raised", header: "Raised", numeric: true, sortValue: (w: Work) => w.period.raised, render: (w) => w.period.raised },
            { key: "completed", header: "Completions", numeric: true, sortValue: (w: Work) => w.period.completed, render: (w) => w.period.completed },
            { key: "reopened", header: "Reopenings", numeric: true, sortValue: (w: Work) => w.period.reopened, render: (w) => w.period.reopened },
            { key: "cancelled", header: "Cancellations", numeric: true, sortValue: (w: Work) => w.period.cancelled, render: (w) => w.period.cancelled },
            { key: "median", header: "Median days from raising to completion", numeric: true, sortValue: (w: Work) => w.period.median_days_to_complete,
              render: (w) => w.period.median_days_to_complete === 0 ? "less than 0.1" : w.period.median_days_to_complete ?? "No completed task to measure" },
            { key: "handoffs", header: "Handoffs written (not acknowledged)", numeric: true, sortValue: (w: Work) => w.period.handoffs_written, render: (w) => `${w.period.handoffs_written} (${w.period.handoffs_unacknowledged})` },
          ]} />
          <DataTable caption="Discrepancy investigations now" rows={data.items} rowKey={(w) => w.location_id} columns={[
            { key: "location_id", header: "Location", render: (w) => w.location_id },
            found("open", "Not finished"), found("in_progress", "Of those, in progress"), found("awaiting_resolution", "Completed, no resolution recorded"),
            found("record_wrong_not_checked", "Record found wrong, no correction checked"),
          ]} />
          <DataTable caption={`Discrepancy investigations, last ${data.days} days`} rows={data.items} rowKey={(w) => w.location_id} columns={[
            { key: "location_id", header: "Location", render: (w) => w.location_id },
            found("investigations_completed", "Investigation completions"), found("resolutions_recorded", "Standing resolutions recorded"),
            found("resolutions_inconclusive", "Of those, inconclusive"), found("reopenings", "Reopenings"),
            { key: "resolved_after", header: "Median days from raising to the standing resolution", numeric: true, sortValue: (w: Work) => w.discrepancy.median_days_to_resolution,
              render: (w) => w.discrepancy.median_days_to_resolution === 0 ? "less than 0.1" : w.discrepancy.median_days_to_resolution ?? "No resolution to measure" },
          ]} />
          <p className="muted small">A recorded resolution is what someone concluded. It may be inconclusive, or a record found wrong and not yet corrected.</p>
        </>
      )}
    </section>
  );
}

interface Changed { id: number; title: string; state: string; priority: string; owner: string | null; due_date: string | null; overdue?: boolean; reopened?: boolean; escalation_waiting?: boolean; was?: { owner?: string | null; priority?: string; state?: string; due_date?: string | null; escalation_waiting?: boolean } }
interface Changes {
  location_id: string; locations: string[];
  handoff: { id: number; created_at: string; created_by: string; acknowledged_by: string | null; omitted: number } | null;
  finished: { total: number; items: Changed[] }; added: { total: number; items: Changed[] }; carried: { total: number; changed?: number; items: Changed[] }; unlisted: { total: number; items: Changed[] };
}
const GROUPS = [["finished", "Finished or cancelled since"], ["added", "New since and still open"], ["carried", "Still open from the handoff"], ["unlisted", "Open but not listed in it"]] as const;

const stateName = (s: string) => (s === "in_progress" ? "in progress" : s);

/** How a task carried over differs from the copy in the handoff, in words; empty when it does not. */
function differences(i: Changed): string {
  const was = i.was ?? {};
  return [
    i.overdue && "overdue",
    i.reopened && (i.state === "done" || i.state === "cancelled" ? "reopened, then closed again" : "reopened since"),
    was.priority !== undefined && `priority now ${i.priority}, was ${was.priority}`,
    was.owner !== undefined && (was.owner === null ? "had no owner" : `owner was ${was.owner}`),
    was.state !== undefined && `was ${stateName(was.state)}`,
    was.due_date !== undefined && (was.due_date === null ? "had no due date" : `due date was ${was.due_date}`),
    was.escalation_waiting !== undefined && (i.escalation_waiting ? "escalation raised since" : "escalation no longer waiting"),
  ].filter(Boolean).join("; ");
}

function SinceHandoff({ location, who }: { location: string; who: Membership }) {
  const { data, error, reload } = useScoped<Changes>(`/handoffs/since${qs({ location })}`, who);
  const title = `Since the last handoff at ${location}`;
  const h = data?.handoff;
  return (
    <section className="card" aria-label={title}>
      <h2>{title}</h2>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {!data && !error && <Loading />}
      {data && !h && <p className="muted">Nothing to compare with: no handoff is recorded here.</p>}
      {data && h && (
        <>
          <p className="muted small">Compared with handoff {h.id}, written {when(h.created_at)} by {h.created_by}, {h.acknowledged_by ? `acknowledged by ${h.acknowledged_by}` : "not yet acknowledged"}. Recorded tasks only, as they are now; stock risks are not compared.</p>
          {h.omitted > 0 && <p className="muted small">That handoff could not list {h.omitted} of the tasks then open; some of them may appear as not listed.</p>}
          {GROUPS.filter(([key]) => key !== "unlisted" || data[key].total > 0).map(([key, label]) => (
            <div key={key}>
              <h3>{label} ({data[key].total}){key === "carried" && !!data.carried.changed && `, ${data.carried.changed} changed`}</h3>
              {key === "carried" && data.carried.changed === 0 && data.carried.total > 0 && <p className="muted small">None differs now from the handoff in owner, priority, state, due date or waiting escalation.</p>}
              {key === "unlisted" && <p className="muted small">The handoff holds no copy of these, so how they changed is not known.</p>}
              {data[key].total > 0 && (
                <ul>
                  {data[key].items.map((i) => <li key={i.id}><Link to={`/tasks?task=${i.id}`}>{i.title}</Link> <span className="muted small">({stateName(i.state)}, {i.owner ?? "no owner"}{i.due_date && `, due ${i.due_date}`})</span>{differences(i) && <span className="small"> — {differences(i)}</span>}</li>)}
                  {/* the task list opens on unfinished work, so it is offered only where the rest are unfinished */}
                  {data[key].total > data[key].items.length && <li>{data[key].total - data[key].items.length} more{key === "finished" ? " not shown" : <>: <Link to={`/tasks${qs({ location })}`}>open the task list</Link></>}</li>}
                </ul>
              )}
            </div>
          ))}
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
          <li key={i.task_id}><Link to={`/tasks?task=${i.task_id}`}>{i.title}</Link> <span className="muted small">({i.priority}, {i.state === "in_progress" ? "in progress" : i.state}, {i.owner ?? "no owner"}{i.due_date && `, due ${i.due_date}`}{i.escalation_waiting && ", escalation waiting"})</span></li>
        ))}</ul>
        {h.omitted > 0 && <p className="muted">{h.omitted} more were not copied into this handoff.</p>}
      </details>
      {mayAcknowledge && <button type="button" className="btn btn-small" disabled={busy} onClick={() => onAcknowledge(h.id)}>Acknowledge handoff {h.id}</button>}
    </li>
  );
}

function Handoffs({ location, who, onChanged }: { location: string; who: Membership; onChanged: () => void }) {
  const access = who.data;
  const { client } = useSession();
  const [page, setPage] = useState(1);
  const { data, error, reload } = useScoped<{ items: Handoff[]; total: number; locations: string[] }>(`/handoffs${qs({ location, page, page_size: SHOWN })}`, who);
  const [note, setNote] = useState("");
  const [rid, setRid] = useState(requestId);
  const [err, setErr] = useState<string | null>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const pages = data ? Math.max(1, Math.ceil(data.total / SHOWN)) : 1;
  const waiting = useScoped<{ total: number; locations: string[] }>(`/handoffs${qs({ location, pending: "true", page_size: 1 })}`, who);
  const status = useRef<HTMLParagraphElement>(null);
  const alert = useRef<HTMLDivElement>(null);
  useEffect(() => { if (err) alert.current?.focus(); }, [err]);      // once per new error, so typing is not interrupted
  const mayWrite = !!location && !!access && access.locations.includes(location);

  async function run(work: () => Promise<string>) {
    setBusy(true); setErr(null); setMsg("");
    try { setMsg(await work()); status.current?.focus(); } catch (x) { setErr(x instanceof ApiError ? x.message : "The change could not be saved."); }
    finally { setBusy(false); reload(); waiting.reload(); onChanged(); }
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
      {err && <div className="banner banner-error" role="alert" tabIndex={-1} ref={alert}>{err}</div>}
      <p role="status" ref={status} tabIndex={-1}>{msg}</p>
      {waiting.error && <p className="muted">The count of unacknowledged handoffs is unavailable; some may be on older pages.</p>}
      {waiting.data && waiting.data.total > 0 && <p><strong>{waiting.data.total} not yet acknowledged</strong>, including any on older pages.</p>}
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
      {data && data.total === 0 && <p className="muted">No handoff is recorded{location ? ` for ${location}` : ""}.</p>}
      {data && data.total > 0 && <ul>{data.items.map((h) => <HandoffEntry key={h.id} h={h} access={access} busy={busy} onAcknowledge={acknowledge} />)}</ul>}
      {(pages > 1 || page > 1) && (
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
  const [chosen, setLocation] = useState(params.get("location") ?? "");
  const [round, setRound] = useState(0);      // a new or acknowledged handoff changes what is compared
  const who = useMembership();
  const locations = who.data?.locations ?? [];
  const location = locations.includes(chosen) ? chosen : "";
  const key = `${location}:${who.mine}`;
  return (
    <div className="page">
      <PageHeader title="Daily huddle">Escalations, overdue and urgent work and shift handoffs for your locations. Only what people have recorded appears here; stock figures are on the <Link to="/">overview</Link>.</PageHeader>
      {who.error && <ErrorBanner message={who.error} onRetry={who.reload} />}
      {!who.data && !who.error && <Loading />}
      {who.data && locations.length === 0 && <p className="muted">You are not a member of any location's task team, so no tasks or handoffs are shown to you. An administrator grants membership.</p>}
      {who.data && locations.length > 0 && (
        <>
          <div className="toolbar"><LocationSelect value={location} onChange={setLocation} only={locations} allLabel="All my locations" /></div>
          <RoleHere access={who.error ? undefined : who.data} location={location} />
          <div className="grid-2">
            <TaskSummary key={`escalated:${key}`} who={who} title="Escalations waiting" filter={{ escalated: "true" }} query="escalated" location={location} none="No escalation is waiting" />
            <TaskSummary key={`overdue:${key}`} who={who} title="Overdue tasks" filter={{ overdue: "true" }} query="overdue" location={location} none="Nothing is overdue" />
            <TaskSummary key={`urgent:${key}`} who={who} title="Urgent tasks" filter={{ priority: "urgent" }} query="" location={location} none="No unfinished urgent task" />
            <TaskSummary key={`unowned:${key}`} who={who} title="Unfinished tasks with no owner" filter={{ unowned: "true" }} query="unowned" location={location} none="No unfinished task is without an owner" />
          </div>
          {(location ? [location] : locations).map((l) => <SinceHandoff key={`since:${l}:${who.mine}:${round}`} location={l} who={who} />)}
          <TeamWork key={`work:${key}:${round}`} who={who} location={location} />
          <Handoffs key={key} location={location} who={who} onChanged={() => setRound((r) => r + 1)} />
        </>
      )}
    </div>
  );
}
