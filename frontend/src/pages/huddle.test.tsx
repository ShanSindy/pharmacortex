import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); });

const handoff = {
  id: 4, location_id: "LOC-A", note: "Fridge check open", omitted: 0, created_by: "someone", created_at: "2026-01-01T18:00:00+00:00", acknowledged_by: null, acknowledged_at: null,
  items: [{ task_id: 7, title: "Refill shelf", kind: "restock", state: "open", priority: "urgent", owner: null, due_date: "2026-01-01", escalation_waiting: false }],
};

function server(locations: string[], handoffs: unknown[] = [handoff], extra?: Handler): Handler {
  return (url, init) => {
    const done = extra?.(url, init);
    if (done) return done;
    const path = url.replace(/^\/api/, "").split("?")[0];
    if (path === "/tasks/access") return { status: 200, body: { username: "test", admin: false, locations } };
    if (path === "/tasks") return { status: 200, body: { items: [], total: 0, today: "2026-01-02", data_as_of: "2025-12-31" } };
    if (path === "/handoffs" && (init?.method ?? "GET") === "GET") return { status: 200, body: { items: handoffs, total: handoffs.length, page: 1, page_size: 5 } };
    if (path === "/locations") return { status: 200, body: { items: [{ location_id: "LOC-A", name: "Central" }] } };
    return undefined;
  };
}
const posted = (calls: { url: string; init?: RequestInit }[]) => calls.filter((c) => c.init?.method === "POST" && c.url.startsWith("/api/handoffs"));

describe("huddle page", () => {
  it("shows the handoff as it was recorded and offers no writes without task access", async () => {
    await signInAs("viewer", "/huddle", server([]));
    expect(await screen.findByText("Fridge check open")).toBeInTheDocument();
    expect(screen.getByText(/as they stood when it was written/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Acknowledge/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Record handoff" })).not.toBeInTheDocument();
  });

  it("does not report an all-clear when nothing is recorded", async () => {
    await signInAs("viewer", "/huddle", server([], []));
    expect(await screen.findByText(/No handoff is recorded/)).toBeInTheDocument();
    expect(await screen.findAllByText(/among recorded tasks/)).toHaveLength(3);
  });

  it("acknowledges another person's handoff and reports a refusal", async () => {
    const { user, calls } = await signInAs("viewer", "/huddle", server(["LOC-A"], [handoff], (url) =>
      url === "/api/handoffs/4/acknowledge" ? { status: 409, body: { error: { code: 409, message: "the handoff has already been acknowledged" } } } : undefined));
    await user.click(await screen.findByRole("button", { name: "Acknowledge handoff 4" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("already been acknowledged");
    expect(posted(calls)).toHaveLength(1);
  });

  it("records a handoff for the chosen location with one request id", async () => {
    const { user, calls } = await signInAs("viewer", "/huddle?location=LOC-A", server(["LOC-A"], [], (url, init) =>
      url === "/api/handoffs" && init?.method === "POST" ? { status: 200, body: handoff } : undefined));
    await user.type(await screen.findByLabelText("Note (optional)"), "All quiet");
    await user.click(screen.getByRole("button", { name: "Record handoff" }));
    await waitFor(() => expect(posted(calls)).toHaveLength(1));
    const body = JSON.parse(String(posted(calls)[0].init?.body));
    expect(body).toMatchObject({ location_id: "LOC-A", note: "All quiet" });
    expect(body.request_id.length).toBeGreaterThanOrEqual(8);
  });
});
