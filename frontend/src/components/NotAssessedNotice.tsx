import type { Unassessed } from "../types";

export const STATE_LABEL: Record<string, string> = {
  missing_data: "Missing data", insufficient_history: "Not enough history", stale_data: "Out of date",
  incomplete_data: "Incomplete records", not_applicable: "Not applicable", not_assessed: "Not assessed",
};

const name = (u: Unassessed) => `${u.med_id} at ${u.location_id}`;

/** Items a list cannot give a figure for. Their absence from the list says nothing about them. */
export function NotAssessedNotice({ items, total, unknown }: { items: Unassessed[]; total?: number; unknown: string }) {
  if (items.length === 0) return null;
  const first = items.filter((u) => u.check_first);
  return (
    <div role="status" className="card">
      <p><strong>{items.length}{total ? ` of ${total}` : ""} items could not be assessed</strong>, so {unknown}.</p>
      {first.length > 0 && <p>Check these first. The records are not good enough for a figure, but they may be at risk: {first.map(name).join(", ")}.</p>}
      <details>
        <summary>Show items and reasons</summary>
        <ul>{items.map((u) => <li key={name(u)}>{name(u)}: <strong>{STATE_LABEL[u.state] ?? u.state}</strong>. {u.reason}</li>)}</ul>
      </details>
    </div>
  );
}
