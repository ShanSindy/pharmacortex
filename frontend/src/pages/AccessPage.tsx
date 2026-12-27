import { useEffect, useRef, useState } from "react";
import { useApi } from "../useApi";
import { useSession } from "../session";
import { ApiError } from "../api";
import { PageHeader } from "../components/Page";
import { DataTable, type Column } from "../components/DataTable";
import { Badge, ErrorBanner, Loading } from "../components/States";

type Level = "none" | "member" | "supervisor";
interface Person { username: string; role: string; active: boolean; grants: Record<string, Level> }
interface Listing { locations: string[]; users: Person[] }
// includes locations a reseed removed but someone still has a grant for, so that grant can be seen and removed
const columnsFor = (d: Listing) => [...new Set([...d.locations, ...d.users.flatMap((u) => Object.keys(u.grants))])].sort();
interface Entry { id: number; at: string; by: string | null; username: string; location_id: string; level: Level; previous: Level | null }
interface Result { changed: boolean; level: Level; username: string; location_id: string; unfinished_owned: number }

const LABEL: Record<Level, string> = { none: "No access", member: "Member", supervisor: "Supervisor" };

/** One person at one location. Nothing is sent until Save, and Save says what was on screen so a stale screen cannot overwrite a newer change. */
function Cell({ person, location, save }: { person: Person; location: string; save: (p: Person, location: string, level: Level, expected: Level) => Promise<void> }) {
  const current = person.grants[location] ?? "none";
  const [pick, setPick] = useState<Level>(current);
  const [busy, setBusy] = useState(false);
  const options = (Object.keys(LABEL) as Level[]).filter((l) => person.active || l === "none" || l === current);
  return (
    <span className="access-cell">
      <select aria-label={`Access for ${person.username} at ${location}`} value={pick} disabled={busy} onChange={(e) => setPick(e.target.value as Level)}>
        {options.map((l) => <option key={l} value={l}>{LABEL[l]}</option>)}
      </select>
      {pick !== current && (
        <button type="button" className="btn btn-small" disabled={busy} aria-label={`Save access for ${person.username} at ${location}`}
          onClick={async () => { setBusy(true); try { await save(person, location, pick, current); } finally { setBusy(false); } }}>Save</button>
      )}
    </span>
  );
}

export default function AccessPage() {
  const { client } = useSession();
  const list = useApi<Listing>("/admin/task-access");
  const history = useApi<{ items: Entry[] }>("/admin/task-access/history");
  const [notice, setNotice] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [round, setRound] = useState(0);        // counts finished attempts
  // only the control that was saved is redrawn from the server: redrawing the others would take focus and unsaved choices from someone working on them
  const [redraws, setRedraws] = useState<Record<string, number>>({});
  const said = useRef<HTMLElement | null>(null);
  const keep = (e: HTMLElement | null) => { said.current = e; };
  // the redraw removes the pressed button: leave keyboard focus on what was said about it, not at the top of the document
  useEffect(() => { if (round && document.activeElement === document.body) said.current?.focus(); }, [round]);

  async function save(person: Person, location: string, level: Level, expected: Level) {
    setNotice(null);
    setFailure(null);
    try {
      const r = await client.post<Result>("/admin/task-access", { username: person.username, location_id: location, level, expected });
      const left = r.level === "none" && r.unfinished_owned > 0 ? ` ${r.unfinished_owned} unfinished task(s) there still name them as owner; a supervisor should reassign them.` : "";
      setNotice(`${r.username} at ${r.location_id}: ${LABEL[r.level]}.${left}`);
    } catch (e) {
      setFailure(e instanceof ApiError ? e.message : "Unexpected error");
    }
    setRound((n) => n + 1);
    const cell = `${person.username} ${location}`;
    setRedraws((r) => ({ ...r, [cell]: (r[cell] ?? 0) + 1 }));
    list.reload();
    history.reload();
  }

  const columns: Column<Person>[] = [
    { key: "username", header: "User" },
    { key: "role", header: "Application role", render: (p) => <>{p.role}{!p.active && <> <Badge tone="warning">inactive: no access</Badge></>}</> },
    ...(list.data ? columnsFor(list.data) : []).map((location): Column<Person> => ({
      key: location, header: location, sortValue: (p) => p.grants[location] ?? "none",
      render: (p) => p.role === "admin" ? <span>All access (administrator)</span> : <Cell key={`${p.username}-${p.grants[location] ?? "none"}-${redraws[`${p.username} ${location}`] ?? 0}`} person={p} location={location} save={save} />,
    })),
  ];

  return (
    <div className="page">
      <PageHeader title="Team access">Who belongs to each location's task team. Members read and write that location's tasks and handoffs; supervisors can also manage other people's tasks there.
        This does not change anyone's application role, and accounts are not created here.</PageHeader>
      {notice && <p role="status" tabIndex={-1} ref={keep}>{notice}</p>}
      {failure && <div tabIndex={-1} ref={keep}><ErrorBanner message={failure} /></div>}
      {list.error && <ErrorBanner message={list.error} onRetry={list.reload} />}
      {list.loading && !list.data && <Loading />}
      {list.data && <DataTable<Person> caption="Task team access by location" rows={list.data.users} rowKey={(p) => p.username} empty="No users." columns={columns} />}
      <h2>Recent access changes</h2>
      {history.error && <ErrorBanner message={history.error} onRetry={history.reload} />}
      {history.data && (
        <DataTable<Entry> caption="Recent access changes" captionHidden rows={history.data.items} rowKey={(e) => String(e.id)} empty="No access changes are recorded." columns={[
          { key: "at", header: "Time (UTC)", render: (e) => <time dateTime={e.at}>{e.at.replace("T", " ").slice(0, 19)}</time> },
          { key: "by", header: "Changed by", render: (e) => e.by ?? "operator command" },
          { key: "username", header: "User" }, { key: "location_id", header: "Location" },
          { key: "level", header: "Access", render: (e) => `${e.previous ? `${LABEL[e.previous]} → ` : ""}${LABEL[e.level]}` },
        ]} />
      )}
    </div>
  );
}
