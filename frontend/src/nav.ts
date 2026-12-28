import type { Role } from "./session";

export interface NavItem { path: string; label: string; min: Role; group: string }
const RANK: Record<Role, number> = { viewer: 1, analyst: 2, admin: 3 };

/** In the order shown: grouped by the kind of work, the shift's own first. */
export const NAV: NavItem[] = [
  { path: "/", label: "Overview", min: "viewer", group: "Shift" },
  { path: "/huddle", label: "Daily huddle", min: "viewer", group: "Shift" },
  { path: "/tasks", label: "Tasks", min: "viewer", group: "Shift" },
  { path: "/inventory", label: "Inventory & lots", min: "viewer", group: "Stock" },
  { path: "/medications", label: "Medications", min: "viewer", group: "Stock" },
  { path: "/suppliers", label: "Suppliers", min: "viewer", group: "Stock" },
  { path: "/risks", label: "Risks", min: "viewer", group: "Planning" },
  { path: "/recommendations", label: "Replenishment", min: "viewer", group: "Planning" },
  { path: "/forecast", label: "Demand & forecast", min: "viewer", group: "Planning" },
  { path: "/anomalies", label: "Anomalies", min: "viewer", group: "Planning" },
  { path: "/assistant", label: "Assistant", min: "viewer", group: "Analysis" },
  { path: "/models", label: "Models & evaluation", min: "viewer", group: "Analysis" },
  { path: "/access", label: "Team access", min: "admin", group: "Administration" },
  { path: "/audit", label: "Audit log", min: "admin", group: "Administration" },
];

export const navFor = (role: Role) => NAV.filter((n) => RANK[role] >= RANK[n.min]);
export const canAct = (role: Role | undefined, min: Role) => !!role && RANK[role] >= RANK[min];
