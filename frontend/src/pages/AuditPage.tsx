import { useState } from "react";
import { useApi } from "../useApi";
import { PageHeader, qs } from "../components/Page";
import { DataTable } from "../components/DataTable";
import { Badge, ErrorBanner, Loading } from "../components/States";

interface Entry { id: number; ts: string; username: string | null; action: string; entity: string | null; entity_id: string | null; outcome: string; detail: Record<string, unknown> | null }
const ACTIONS = ["", "login", "forbidden", "task.grant", "task.revoke", "assistant.ask", "recommendations.generate", "recommendation.review", "model.register", "model.promote", "model.rollback", "unhandled_error"];

export default function AuditPage() {
  const [action, setAction] = useState("");
  const { data, error, loading, reload } = useApi<{ items: Entry[] }>(`/audit${qs({ action, limit: 200 })}`);
  return (
    <div className="page">
      <PageHeader title="Audit log">Most recent 200 security and decision events. Passwords and tokens are never recorded.</PageHeader>
      <div className="toolbar">
        <div className="field"><label htmlFor="act">Action</label>
          <select id="act" value={action} onChange={(e) => setAction(e.target.value)}>{ACTIONS.map((a) => <option key={a} value={a}>{a || "All actions"}</option>)}</select></div>
        <button type="button" className="btn btn-small" onClick={reload}>Refresh</button>
      </div>
      {error && <ErrorBanner message={error} onRetry={reload} />}
      {loading && !data && <Loading />}
      {data && (
        <DataTable<Entry> caption="Audit events" captionHidden rows={data.items} rowKey={(r) => String(r.id)} empty="No audit events." columns={[
          { key: "ts", header: "Time (UTC)", render: (r) => <time dateTime={r.ts}>{r.ts.replace("T", " ").slice(0, 19)}</time> },
          { key: "username", header: "User", render: (r) => r.username ?? "—" }, { key: "action", header: "Action", render: (r) => <code>{r.action}</code> },
          { key: "outcome", header: "Outcome", render: (r) => <Badge tone={r.outcome === "ok" ? "ok" : r.outcome === "fallback" ? "neutral" : "critical"}>{r.outcome}</Badge> },
          { key: "entity", header: "Entity", render: (r) => (r.entity ? `${r.entity}${r.entity_id ? ` #${r.entity_id}` : ""}` : "—") },
          { key: "detail", header: "Detail", render: (r) => (r.detail && Object.keys(r.detail).length ? <code className="detail">{JSON.stringify(r.detail)}</code> : "—") },
        ]} />
      )}
    </div>
  );
}
