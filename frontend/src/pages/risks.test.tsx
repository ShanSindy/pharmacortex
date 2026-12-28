import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); });

const server = (locations: string[], followUps: unknown[] | "fail" = []): Handler => (url) => {
  const path = url.replace(/^\/api/, "").split("?")[0];
  if (path === "/tasks/follow-ups") return followUps === "fail" ? { status: 500, body: { error: { code: 500, message: "boom" } } } : { body: { items: followUps } };
  if (path === "/tasks/access") return { body: { username: "pat", admin: false, locations, supervises: [] } };
  if (path === "/risks/stockout") return { body: { as_of: "2025-12-31", threshold: 0.15, items: [
    { location_id: "LOC-A", med_id: "MED-001", p_stockout_7d: 0.4, on_hand: 1, forecast_daily: 1, pending_orders: 0, alert: true, source_id: "a" },
    { location_id: "LOC-B", med_id: "MED-002", p_stockout_7d: 0.3, on_hand: 1, forecast_daily: 1, pending_orders: 0, alert: true, source_id: "b" }] } };
  if (path === "/risks/expiry") return { body: { as_of: "2025-12-31", items: [{ loc: "LOC-A", med: "MED-003", expiring_units_30d: 9, lots_within_30d: 1, source_id: "c" }] } };
  return undefined;
};

describe("follow-up from a risk", () => {
  it("is offered only at the reader's own locations and carries the item", async () => {
    await signInAs("viewer", "/risks", server(["LOC-A"]));
    const link = await screen.findByRole("link", { name: "Raise task for MED-001 at LOC-A" });
    expect(link).toHaveAttribute("href", "/tasks?location=LOC-A&med=MED-001&kind=restock");
    expect(screen.getByRole("link", { name: "Raise task for MED-003 at LOC-A" })).toHaveAttribute("href", "/tasks?location=LOC-A&med=MED-003&kind=expiry_review");
    expect(screen.queryByRole("link", { name: "Raise task for MED-002 at LOC-B" })).not.toBeInTheDocument();
  });

  it("is not offered to someone in no task team", async () => {
    const { calls } = await signInAs("viewer", "/risks", server([]));
    await screen.findByText("MED-002");
    await waitFor(() => expect(calls.some((c) => c.url === "/api/tasks/access")).toBe(true));
    expect(screen.queryByRole("link", { name: /Raise task/ })).not.toBeInTheDocument();
  });

  const found = (over: Record<string, unknown>) => ({ location_id: "LOC-A", med_id: "MED-001", kind: "restock", task_id: 5, state: "open", owner: null,
    updated_at: "2025-12-30T10:00:00+00:00", resolution: null, data_moved_on: false, more_unfinished: 0, more_outstanding: 0, reopened: false, ...over });

  it.each([
    [{}, "Open, unassigned"],
    [{ owner: "pat" }, "Assigned to pat"],
    [{ state: "in_progress", owner: "pat" }, "In progress, pat"],
    [{ state: "done" }, "Task completed 2025-12-30"],
    [{ state: "cancelled" }, "Task cancelled 2025-12-30"],
    [{ kind: "inventory_discrepancy", state: "done" }, "Discrepancy: investigated, no resolution recorded"],
    [{ kind: "inventory_discrepancy", state: "done", resolution: "inconclusive" }, "Discrepancy resolution recorded: Inconclusive"],
    [{ more_unfinished: 2 }, "Open, unassigned (2 more unfinished)"],
    [{ kind: "inventory_discrepancy", reopened: true }, "Discrepancy: Open, unassigned, reopened"],
    [{ kind: "inventory_discrepancy", more_outstanding: 1 }, "Discrepancy: Open, unassigned (1 more investigation still outstanding)"],
  ])("shows the existing follow-up %j and links to the task", async (over, label) => {
    await signInAs("viewer", "/risks", server(["LOC-A"], [found(over)]));
    const link = await screen.findByRole("link", { name: `${label} (task 5, MED-001 at LOC-A)` });
    expect(link).toHaveAttribute("href", "/tasks?task=5");
    expect(screen.getByRole("link", { name: "Raise task for MED-001 at LOC-A" })).toBeInTheDocument();
    expect(screen.getByText(/completed task does not show that the risk/i)).toBeInTheDocument();
  });

  it("warns when the data has moved on, and keeps a follow-up to its own row", async () => {
    await signInAs("viewer", "/risks", server(["LOC-A"], [found({ data_moved_on: true }), found({ kind: "expiry_review", task_id: 6 }), found({ med_id: "MED-003", task_id: 7, kind: "restock" })]));
    await screen.findByRole("link", { name: /task 5,/ });
    expect(screen.getByText(/newer data since it was raised/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /task 6,/ })).not.toBeInTheDocument();      // an expiry review does not follow up a stockout row
    expect(screen.queryByRole("link", { name: /task 7,/ })).not.toBeInTheDocument();      // nor a restock an expiry row
  });

  it("does not look like there is no follow-up while it is still being read", async () => {
    const real = server(["LOC-A"]);
    await signInAs("viewer", "/risks", (url, init) => (url.includes("/tasks/follow-ups") ? new Promise(() => {}) as never : real(url, init)));
    await screen.findByRole("link", { name: "Raise task for MED-001 at LOC-A" });
    expect(screen.getAllByText("Checking for tasks…").length).toBeGreaterThan(0);
  });

  it("tells apart an item with nothing recorded from one at a location that is not the reader's", async () => {
    await signInAs("viewer", "/risks", server(["LOC-A"]));
    expect((await screen.findAllByText("None in the last 30 days")).length).toBeGreaterThan(0);
    expect(screen.getByText("Not your location")).toBeInTheDocument();
  });

  it("says when follow-up status could not be read, rather than showing none", async () => {
    await signInAs("viewer", "/risks", server(["LOC-A"], "fail"));
    expect(await screen.findByText(/Follow-up status could not be read/)).toBeInTheDocument();
  });
});
