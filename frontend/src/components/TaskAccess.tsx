import type { Access } from "../useMembership";

/** Authority over tasks is granted per location and is separate from the account role, so both are shown and neither stands in for the other. */
export function TaskAccess({ access }: { access: Access }) {
  return (
    <section className="my-access small" aria-label="Your task access">
      <p className="muted">Your task access</p>
      {access.admin ? <p>Every location, as administrator</p>
        : access.locations.length === 0 ? <p>In no location's task team</p>
          : <ul>{access.locations.map((l) => <li key={l}>{l}: {access.supervises?.includes(l) ? "task supervisor" : "task team member"}</li>)}</ul>}
    </section>
  );
}

export function RoleHere({ access, location }: { access: Access | null | undefined; location: string }) {
  if (!access || !location || !access.locations.includes(location)) return null;
  const role = access.admin ? "an administrator" : access.supervises?.includes(location) ? "the task supervisor" : "a task team member";
  return <p className="muted small">At {location} you are {role}.</p>;
}
