import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); });

const task = {
  id: 7, version: 3, location_id: "LOC-A", med_id: "MED-001", kind: "restock", priority: "urgent", title: "Refill shelf", state: "open", owner: null,
  created_by: "someone", due_date: "2026-01-01", overdue: true, recommendation_id: null, po_id: null, source_data_date: "2025-12-31", escalation: null,
};
const detail = { ...task, data_as_of: "2025-12-31", source: null, history: [{ at: "2026-01-01T08:00:00+00:00", by: "someone", action: "create", from_state: null, to_state: "open", owner: null, note: null }] };

function server(locations: string[], extra?: Handler): Handler {
  return (url, init) => {
    const done = extra?.(url, init);
    if (done) return done;
    const path = url.replace(/^\/api/, "").split("?")[0];
    if (path === "/tasks/access") return { status: 200, body: { username: "test", admin: false, locations } };
    if (path === "/tasks/assignees") return { status: 200, body: { items: ["test"] } };
    if (path === "/tasks/7") return { status: 200, body: detail };
    if (path === "/tasks" && (init?.method ?? "GET") === "GET") return { status: 200, body: { items: [task], total: 1, page: 1, page_size: 25, today: "2026-02-01", data_as_of: "2025-12-31" } };
    if (path === "/locations") return { status: 200, body: { items: [{ location_id: "LOC-A", name: "Central" }] } };
    return undefined;
  };
}
const posts = (calls: { url: string; init?: RequestInit }[]) => calls.filter((c) => c.init?.method === "POST" && c.url.startsWith("/api/tasks")).map((c) => ({ url: c.url, body: JSON.parse(String(c.init?.body)) }));

describe("tasks page", () => {
  it("shows both dates, marks overdue work and offers no write controls without task access", async () => {
    const { user } = await signInAs("viewer", "/tasks", server([]));
    expect(await screen.findByText("Overdue 2026-01-01")).toBeInTheDocument();
    expect(screen.getByText(/judged against today, 2026-02-01/)).toHaveTextContent("data date, 2025-12-31");
    expect(screen.queryByRole("button", { name: "New task" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Open task 7/ }));
    expect(await screen.findByText(/Changing it needs task access at LOC-A/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Claim" })).not.toBeInTheDocument();
  });

  it("claims with the version it read and reports a conflict without pretending success", async () => {
    const { user, calls } = await signInAs("viewer", "/tasks", server(["LOC-A"], (url) =>
      url === "/api/tasks/7/actions" ? { status: 409, body: { error: { code: 409, message: "the task changed since you read it; reload and try again" } } } : undefined));
    await user.click(await screen.findByRole("button", { name: /Open task 7/ }));
    await user.click(await screen.findByRole("button", { name: "Claim" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("changed since you read it");
    expect(posts(calls)[0].body).toEqual({ action: "claim", version: 3 });
  });

  it("only offers completion and cancellation to the owner, creator or an administrator", async () => {
    const { user } = await signInAs("viewer", "/tasks", server(["LOC-A"]));
    await user.click(await screen.findByRole("button", { name: /Open task 7/ }));
    await screen.findByRole("button", { name: "Claim" });
    expect(screen.queryByRole("button", { name: "Cancel task" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Escalate" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Write a note");
  });

  it("prefills a restock task from a recommendation and sends one request id", async () => {
    const { user, calls } = await signInAs("viewer", "/tasks?location=LOC-A&recommendation=12&med=MED-001", server(["LOC-A"], (url, init) =>
      url === "/api/tasks" && init?.method === "POST" ? { status: 200, body: { ...task, id: 7 } } : undefined));
    expect(await screen.findByLabelText("Title")).toHaveValue("Restock MED-001");
    await user.click(screen.getByRole("button", { name: "Save task" }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0].body).toMatchObject({ location_id: "LOC-A", recommendation_id: 12, med_id: "MED-001", kind: "restock" });
    expect(posts(calls)[0].body.request_id.length).toBeGreaterThanOrEqual(8);
    expect(await screen.findByText(/no stock figure changed/)).toBeInTheDocument();
  });

  it("does not claim there is nothing to do when the list is empty", async () => {
    await signInAs("viewer", "/tasks", server([], (url) => url.startsWith("/api/tasks?") ? { status: 200, body: { items: [], total: 0, today: "2026-02-01", data_as_of: null } } : undefined));
    expect(await screen.findByText(/does not mean there is nothing to do/)).toBeInTheDocument();
  });
});
