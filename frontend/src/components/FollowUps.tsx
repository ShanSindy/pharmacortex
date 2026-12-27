import { Link } from "react-router";
import { OUTCOMES } from "./Resolutions";

export interface FollowUp { location_id: string; med_id: string; kind: string; task_id: number; state: string; owner: string | null; updated_at: string;
  resolution: string | null; data_moved_on: boolean; more_unfinished: number; more_outstanding: number; reopened: boolean }

/** The task's own state in words. There is no separate follow-up status. */
function label(f: FollowUp) {
  const older = f.more_outstanding ? ` (${f.more_outstanding} more ${f.more_outstanding === 1 ? "investigation" : "investigations"} still outstanding)` : "";
  if (f.kind === "inventory_discrepancy" && f.state === "done") {
    return (f.resolution ? `Discrepancy resolution recorded: ${OUTCOMES[f.resolution] ?? f.resolution}` : "Discrepancy: investigated, no resolution recorded") + older;
  }
  const day = f.updated_at.slice(0, 10);
  const state = f.state === "done" ? `Task completed ${day}` : f.state === "cancelled" ? `Task cancelled ${day}`
    : f.state === "in_progress" ? `In progress, ${f.owner}` : f.owner ? `Assigned to ${f.owner}` : "Open, unassigned";
  const more = f.more_unfinished ? ` (${f.more_unfinished} more unfinished)` : "";
  const again = f.reopened ? ", reopened" : "";
  return (f.kind === "inventory_discrepancy" ? `Discrepancy: ${state}` : state) + again + more + older;
}

export function FollowUps({ items, location, med, raise, checking, known }: { items: FollowUp[]; location: string; med: string; raise: string; checking: boolean; known: boolean }) {
  return (
    <span className="follow-up">
      {checking && <span className="muted small">Checking for tasks…</span>}
      {known && items.length === 0 && <span className="muted small">None in the last 30 days</span>}
      {items.map((f) => (
        <span key={f.task_id}>
          <Link to={`/tasks?task=${f.task_id}`} aria-label={`${label(f)} (task ${f.task_id}, ${med} at ${location})`}>{label(f)}</Link>
          {f.data_moved_on && <span className="muted small"> · newer data since it was raised</span>}
        </span>
      ))}
      <Link to={raise} aria-label={`Raise task for ${med} at ${location}`}>Raise task</Link>
    </span>
  );
}
