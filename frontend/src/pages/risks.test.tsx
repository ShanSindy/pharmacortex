import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); });

const server = (locations: string[]): Handler => (url) => {
  const path = url.replace(/^\/api/, "").split("?")[0];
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
});
