import type { Role } from "./session";

export interface NavItem { path: string; label: string; min: Role }
const RANK: Record<Role, number> = { viewer: 1, analyst: 2, admin: 3 };

export const NAV: NavItem[] = [
  { path: "/", label: "Overview", min: "viewer" },
  { path: "/medications", label: "Medications", min: "viewer" },
  { path: "/inventory", label: "Inventory & lots", min: "viewer" },
  { path: "/suppliers", label: "Suppliers", min: "viewer" },
  { path: "/forecast", label: "Demand & forecast", min: "viewer" },
  { path: "/risks", label: "Risks", min: "viewer" },
  { path: "/recommendations", label: "Replenishment", min: "viewer" },
  { path: "/anomalies", label: "Anomalies", min: "viewer" },
  { path: "/tasks", label: "Tasks", min: "viewer" },
  { path: "/huddle", label: "Daily huddle", min: "viewer" },
  { path: "/assistant", label: "Assistant", min: "viewer" },
  { path: "/models", label: "Models & evaluation", min: "viewer" },
  { path: "/access", label: "Team access", min: "admin" },
  { path: "/audit", label: "Audit log", min: "admin" },
];

export const navFor = (role: Role) => NAV.filter((n) => RANK[role] >= RANK[n.min]);
export const canAct = (role: Role | undefined, min: Role) => !!role && RANK[role] >= RANK[min];
