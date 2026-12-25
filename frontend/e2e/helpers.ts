import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, type Page } from "@playwright/test";

/** Demo credentials are generated locally into the git-ignored .local/secrets folder; they are never committed or printed. */
export function creds(): Record<string, string> {
  const f = process.env.PHARMACORTEX_DEMO_USERS ?? resolve(dirname(fileURLToPath(import.meta.url)), "../../.local/secrets/demo_users.json");
  return JSON.parse(readFileSync(f, "utf8"));
}

export type Role = "viewer" | "analyst" | "admin";

export async function signIn(page: Page, role: Role) {
  const u = `demo_${role}`;
  await page.goto("/");
  await page.getByLabel("Username").fill(u);
  await page.getByLabel("Password").fill(creds()[u]);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
}

export const PAGES: { label: string; path: string; heading: RegExp; role?: Role }[] = [
  { label: "Overview", path: "/", heading: /^Overview$/ },
  { label: "Medications", path: "/medications", heading: /Medication catalog/ },
  { label: "Inventory & lots", path: "/inventory", heading: /Inventory and lot expiry/ },
  { label: "Suppliers", path: "/suppliers", heading: /Suppliers and lead times/ },
  { label: "Demand & forecast", path: "/forecast", heading: /Demand history and forecast/ },
  { label: "Risks", path: "/risks", heading: /Stockout and expiry risk/ },
  { label: "Replenishment", path: "/recommendations", heading: /Replenishment recommendations/ },
  { label: "Anomalies", path: "/anomalies", heading: /Demand anomalies/ },
  { label: "Tasks", path: "/tasks", heading: /Operational tasks/ },
  { label: "Daily huddle", path: "/huddle", heading: /Daily huddle/ },
  { label: "Assistant", path: "/assistant", heading: /Operations assistant/ },
  { label: "Models & evaluation", path: "/models", heading: /Models and evaluation/ },
  { label: "Audit log", path: "/audit", heading: /Audit log/, role: "admin" },
];
