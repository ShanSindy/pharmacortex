import type { UnavailableSeries } from "../types";

/** Series a list cannot cover. Their absence from the list says nothing about them. */
export function UnavailableNotice({ items, unknown }: { items: UnavailableSeries[]; unknown: string }) {
  if (items.length === 0) return null;
  return (
    <p role="status" className="card">
      {items.length} series could not be assessed, so {unknown}:{" "}
      {items.map((u) => `${u.med_id} at ${u.location_id} (no ${u.missing.join(" or ")} records)`).join(", ")}.
    </p>
  );
}
