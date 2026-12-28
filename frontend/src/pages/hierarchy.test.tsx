import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); });

const on = (path: string, body: unknown): Handler => (url) => (url.replace(/^\/api/, "").split("?")[0] === path ? { status: 200, body } : undefined);
const all = (...hs: Handler[]): Handler => (url, init) => hs.reduce<ReturnType<Handler>>((acc, h) => acc ?? h(url, init), undefined);
const follows = (first: Element, second: Element) => !!(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING);

const detail = { id: 4, version: 1, location_id: "LOC-A", med_id: null, kind: "other", priority: "normal", title: "Check the shelf", state: "open", owner: null, created_by: "test", due_date: null,
  overdue: false, recommendation_id: null, po_id: null, source_data_date: null, escalation: null, data_as_of: null, source: null,
  history: [{ at: "2026-01-01T10:00:00", by: "test", action: "create", from_state: null, to_state: "open", owner: null, note: null, changes: null }] };
const tasks = all(
  on("/tasks/access", { username: "test", admin: false, locations: ["LOC-A"], supervises: [] }),
  on("/tasks/4", detail),
  on("/tasks", { items: [], total: 0, page: 1, page_size: 25, locations: ["LOC-A"], today: "2026-02-01", data_as_of: null }),
);

describe("page hierarchy", () => {
  it("closes the menu when a navigation link is chosen, including the page already open", async () => {
    const { user } = await signInAs("viewer");
    const menu = await screen.findByRole("button", { name: "Menu" });
    await user.click(menu);
    expect(menu).toHaveAttribute("aria-expanded", "true");
    await user.click(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Overview" }));
    expect(menu).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("main")).toHaveFocus();
  });

  it("puts what can be done with a task before its history", async () => {
    await signInAs("viewer", "/tasks?task=4", tasks);
    const panel = await screen.findByRole("region", { name: "Task 4" });
    expect(follows(within(panel).getByRole("button", { name: "Claim" }), within(panel).getByRole("heading", { name: "History" }))).toBe(true);
  });

  it("puts the highest risks above the record tables on the overview", async () => {
    const records = { dates: {}, window_days: { waste: 30, supplier: 90 }, medications: 1, locations: [], suppliers: [], notes: [] };
    await signInAs("viewer", "/", on("/overview", { as_of: "2026-12-31", medications: 36, locations: 3, stockout_alerts: 0, expiry_alerts: 0, anomaly_series: 0, expiring_units_30d: 0,
      stockout_alert_threshold: 0.15, note: "Synthetic data.", top_stockout: [], top_expiry: [], records }));
    const risk = await screen.findByRole("heading", { name: "Highest stockout risk" });
    expect(follows(risk, screen.getByRole("heading", { name: "Records, waste and suppliers" }))).toBe(true);
  });

  it("leaves the reviewer columns out while only unreviewed recommendations are listed, and shows them otherwise", async () => {
    const { user } = await signInAs("viewer", "/recommendations");
    const table = await screen.findByRole("table", { name: "Recommendations" });
    for (const name of [/^Status/, /^Reviewer/, /^Reviewed/, /^Review note/]) expect(within(table).queryByRole("columnheader", { name })).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Status"), "");
    await waitFor(() => expect(screen.getByRole("columnheader", { name: /^Review note/ })).toBeInTheDocument());
  });

  it("takes the reader to the movements they asked for", async () => {
    const inventory = all(
      on("/inventory/balances", { as_of: "2026-12-31", items: [{ date: "2026-12-31", location_id: "LOC-A", med_id: "MED-001", on_hand: 3 }], page: 1, page_size: 50, total: 1 }),
      on("/lots/expiring", { snapshot_date: "2026-12-31", items: [] }),
      on("/inventory/movements", { items: [] }),
    );
    const { user } = await signInAs("viewer", "/inventory", inventory);
    await user.click(await screen.findByRole("button", { name: "Show movements for MED-001 at LOC-A" }));
    expect(await screen.findByRole("heading", { name: /^Movements: MED-001 at LOC-A/ })).toHaveFocus();
  });

  it("shows an audit entry with nothing to add as a dash, not as empty braces", async () => {
    await signInAs("admin", "/audit", on("/audit", { items: [{ id: 1, ts: "2026-12-31T10:00:00", username: "pat", action: "login", entity: null, entity_id: null, outcome: "ok", detail: {} }] }));
    const table = await screen.findByRole("table", { name: "Audit events" });
    expect(within(table).queryByText("{}")).not.toBeInTheDocument();
  });

  it("states the known limitations before the figures they qualify", async () => {
    await signInAs("viewer", "/models", all(
      on("/models", { items: [] }),
      on("/evaluation/summary", { sources: [], limitations: ["Synthetic data only."], forecast: {}, stockout: {}, assistant: {} }),
    ));
    const limits = await screen.findByRole("heading", { name: /Known limitations/ });
    expect(follows(limits, screen.getByRole("heading", { name: "Model registry" }))).toBe(true);
  });

  it("leads the huddle with what is escalated and overdue, ahead of the handoff comparison", async () => {
    await signInAs("viewer", "/huddle", tasks);
    const escalations = await screen.findByRole("heading", { name: /^Escalations waiting/ });
    expect(follows(escalations, await screen.findByRole("heading", { name: /^Since the last handoff/ }))).toBe(true);
  });

  it("reads each models endpoint once: the figures arriving do not rebuild the panels above them", async () => {
    const { calls } = await signInAs("viewer", "/models", all(
      on("/models", { items: [] }),
      on("/evaluation/summary", { sources: [], limitations: ["Synthetic data only."], forecast: {}, stockout: {}, assistant: {} }),
    ));
    await screen.findByRole("heading", { name: /Known limitations/ });
    for (const path of ["/api/models", "/api/monitoring/forecast"]) expect(calls.filter((c) => c.url.split("?")[0] === path)).toHaveLength(1);
  });
});
