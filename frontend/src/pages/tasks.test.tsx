import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); });

const task = {
  id: 7, version: 3, location_id: "LOC-A", med_id: "MED-001", kind: "restock", priority: "urgent", title: "Refill shelf", state: "open", owner: null,
  created_by: "someone", due_date: "2026-01-01", overdue: true, recommendation_id: null, po_id: null, source_data_date: "2025-12-31", escalation: null,
};
const detail = { ...task, data_as_of: "2025-12-31", source: null, history: [{ at: "2026-01-01T08:00:00+00:00", by: "someone", action: "create", from_state: null, to_state: "open", owner: null, note: null }] };

function server(locations: string[], extra?: Handler, supervises: string[] = []): Handler {
  return (url, init) => {
    const done = extra?.(url, init);
    if (done) return done;
    const path = url.replace(/^\/api/, "").split("?")[0];
    if (path === "/tasks/access") return { status: 200, body: { username: "test", admin: false, locations, supervises } };
    if (path === "/tasks/assignees") return { status: 200, body: { items: ["test"] } };
    if (path === "/tasks/7") return { status: 200, body: detail };
    if (path === "/tasks" && (init?.method ?? "GET") === "GET") return { status: 200, body: { items: [task], total: 1, page: 1, page_size: 25, locations, today: "2026-02-01", data_as_of: "2025-12-31" } };
    if (path === "/locations") return { status: 200, body: { items: [{ location_id: "LOC-A", name: "Central" }] } };
    return undefined;
  };
}
const posts = (calls: { url: string; init?: RequestInit }[]) => calls.filter((c) => c.init?.method === "POST" && c.url.startsWith("/api/tasks")).map((c) => ({ url: c.url, body: JSON.parse(String(c.init?.body)) }));

describe("tasks page", () => {
  it("opens the task named in the address, and closing it removes the name", async () => {
    const { user, calls } = await signInAs("viewer", "/tasks?task=7", server(["LOC-A"]));
    const close = await screen.findByRole("button", { name: /Close/ });
    expect(calls.some((c) => c.url === "/api/tasks/7")).toBe(true);
    await user.click(close);
    expect(screen.queryByRole("button", { name: /Close/ })).not.toBeInTheDocument();
  });

  it("keeps the address on the task that is open", async () => {
    const { user } = await signInAs("viewer", "/tasks?task=8", server(["LOC-A"], (url) =>
      url === "/api/tasks/8" ? { status: 404, body: { error: { code: 404, message: "task not found" } } } : undefined));
    await screen.findByText(/task not found/);
    await user.click(await screen.findByRole("button", { name: /Open task 7/ }));
    expect(screen.getByTestId("address")).toHaveTextContent("/tasks?task=7");
    await user.click(await screen.findByRole("button", { name: /Close/ }));
    expect(screen.getByTestId("address").textContent).toBe("/tasks");
  });

  it("lets a task that cannot be read be dismissed", async () => {
    const { user } = await signInAs("viewer", "/tasks?task=8", server(["LOC-A"], (url) =>
      url === "/api/tasks/8" ? { status: 404, body: { error: { code: 404, message: "task not found" } } } : undefined));
    await screen.findByText(/task not found/);
    await user.click(screen.getByRole("button", { name: "Close task" }));
    expect(screen.queryByText(/task not found/)).not.toBeInTheDocument();
    expect(screen.getByTestId("address").textContent).toBe("/tasks");
  });

  it("ignores a task name that is not a number", async () => {
    const { calls } = await signInAs("viewer", "/tasks?task=7abc", server(["LOC-A"]));
    await screen.findByRole("button", { name: /Open task 7/ });
    expect(calls.some((c) => c.url.startsWith("/api/tasks/7"))).toBe(false);
  });

  it("does not bring the reader back when a new task is saved after they have left", async () => {
    let answer: (reply: unknown) => void = () => {};
    const { user, calls } = await signInAs("viewer", "/tasks", server(["LOC-A"], (url, init) =>
      url === "/api/tasks" && init?.method === "POST" ? new Promise((resolve) => { answer = resolve; }) as never : undefined));
    await user.click(await screen.findByRole("button", { name: "New task" }));
    await user.type(screen.getByLabelText("Title"), "Check the shelf");
    await user.click(screen.getByRole("button", { name: "Save task" }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    await user.click(screen.getByRole("link", { name: "Overview" }));
    answer({ status: 200, body: detail });
    await new Promise((r) => setTimeout(r, 100));
    expect(screen.getByTestId("address").textContent).toBe("/");
  });

  it("shows both dates and marks overdue work", async () => {
    await signInAs("viewer", "/tasks", server(["LOC-A"]));
    expect(await screen.findByText("Overdue 2026-01-01")).toBeInTheDocument();
    expect(screen.getByText(/judged against today, 2026-02-01/)).toHaveTextContent("data date, 2025-12-31");
  });

  it("labels every task cell with its column, so the table can stack on a phone without losing what a value means", async () => {
    await signInAs("viewer", "/tasks", server(["LOC-A"]));
    await screen.findByRole("button", { name: /Open task 7/ });
    expect(screen.getByRole("table")).toHaveClass("table-stack");
    const [, row] = screen.getAllByRole("row");
    const cells = [...row.querySelectorAll("td")];
    expect(cells.map((c) => c.dataset.label)).toEqual(["Priority", "Task", "Location", "Type", "State", "Owner", "Due", "Escalation"]);
  });

  it("tells someone without a location that nothing is visible to them, never that there are no tasks", async () => {
    await signInAs("viewer", "/tasks", server([]));
    expect(await screen.findByText(/not a member of any location's task team/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.queryByText(/nothing to do/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "New task" })).not.toBeInTheDocument();
  });

  it("offers only the reader's own locations", async () => {
    await signInAs("viewer", "/tasks", server(["LOC-A"], (url) =>
      url === "/api/locations" ? { status: 200, body: { items: [{ location_id: "LOC-A", name: "Central" }, { location_id: "LOC-B", name: "North" }] } } : undefined));
    expect(await screen.findByRole("option", { name: /LOC-A/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /LOC-B/ })).not.toBeInTheDocument();
  });

  it("lets a supervisor of the location manage someone else's task", async () => {
    const { user } = await signInAs("viewer", "/tasks", server(["LOC-A"], undefined, ["LOC-A"]));
    await user.click(await screen.findByRole("button", { name: /Open task 7/ }));
    expect(await screen.findByRole("button", { name: "Cancel task" })).toBeInTheDocument();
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

  it("shows work already open for the item before another task is raised for it", async () => {
    await signInAs("viewer", "/tasks?location=LOC-A&med=MED-001&kind=expiry_review", server(["LOC-A"], (url) =>
      url.startsWith("/api/tasks?") && url.includes("med=MED-001") ? { status: 200, body: { items: [{ ...task, id: 31, kind: "expiry_review" }], total: 1, locations: ["LOC-A"], today: "2026-02-01", data_as_of: null } } : undefined));
    expect(await screen.findByLabelText("Title")).toHaveValue("Expiry review: MED-001");
    expect(await screen.findByText(/Unfinished at LOC-A for MED-001: task 31/)).toBeInTheDocument();
  });

  it("never describes one item with another item's tasks", async () => {
    const { user } = await signInAs("viewer", "/tasks?location=LOC-A&med=MED-001&kind=restock", server(["LOC-A"], (url) =>
      url.startsWith("/api/tasks?") && url.includes("med=MED-001") ? { status: 200, body: { items: [{ ...task, id: 31, location_id: "LOC-A", med_id: "MED-001" }], total: 1, locations: ["LOC-A"], today: "2026-02-01", data_as_of: null } } : undefined));
    await screen.findByText(/Unfinished at LOC-A for MED-001: task 31/);
    await user.clear(screen.getByLabelText("Medication id (optional)"));
    await user.type(screen.getByLabelText("Medication id (optional)"), "MED-00");
    expect(screen.queryByText(/Unfinished at LOC-A/)).not.toBeInTheDocument();
  });

  it("does not move a follow-up to another location when the reader has lost the one asked for", async () => {
    await signInAs("viewer", "/tasks?location=LOC-B&med=MED-001&kind=restock", server(["LOC-A"]));
    expect(await screen.findByText(/do not have task access at LOC-B/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Title")).not.toBeInTheDocument();
  });

  it("offers to open the task already following the same record", async () => {
    const { user } = await signInAs("viewer", "/tasks?location=LOC-A&recommendation=12&med=MED-001", server(["LOC-A"], (url, init) =>
      url === "/api/tasks" && init?.method === "POST" ? { status: 409, body: { error: { code: 409, message: { message: "task 5 is already following this up", task_id: 5, existing: true } } } } : undefined));
    await user.click(await screen.findByRole("button", { name: "Save task" }));
    await user.click(await screen.findByRole("button", { name: "Open task 5" }));
    expect(await screen.findByText(/already following this up; nothing new was recorded/)).toBeInTheDocument();
  });

  it("drops the management buttons as soon as a change is refused because supervision was withdrawn", async () => {
    let supervising = true;
    const { user } = await signInAs("viewer", "/tasks", server(["LOC-A"], (url) => {
      if (url === "/api/tasks/access") return { status: 200, body: { username: "test", admin: false, locations: ["LOC-A"], supervises: supervising ? ["LOC-A"] : [] } };
      if (url === "/api/tasks/7/actions") { supervising = false; return { status: 403, body: { error: { code: 403, message: "only the owner, creator or a supervisor can do this" } } }; }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: /Open task 7/ }));
    await user.type(await screen.findByLabelText(/Note \(required/), "not needed");
    await user.click(screen.getByRole("button", { name: "Cancel task" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Cancel task" })).not.toBeInTheDocument());
    expect(screen.getByRole("alert")).toHaveTextContent("only the owner");
  });

  it("closes the form and says why when saving is refused because the location was withdrawn", async () => {
    let member = true;
    const { user } = await signInAs("viewer", "/tasks", server(["LOC-A"], (url, init) => {
      if (url === "/api/tasks/access") return { status: 200, body: { username: "test", admin: false, locations: member ? ["LOC-A"] : [], supervises: [] } };
      if (url === "/api/tasks" && init?.method === "POST") { member = false; return { status: 403, body: { error: { code: 403, message: "no task access at this location" } } }; }
      return undefined;
    }));
    await user.click(await screen.findByRole("button", { name: "New task" }));
    await user.type(screen.getByLabelText("Title"), "Count the shelf");
    await user.click(screen.getByRole("button", { name: "Save task" }));
    expect(await screen.findByText(/task-team access changed/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save task" })).not.toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("does not claim there is nothing to do when the list is empty", async () => {
    await signInAs("viewer", "/tasks", server(["LOC-A"], (url) => url.startsWith("/api/tasks?") ? { status: 200, body: { items: [], total: 0, locations: ["LOC-A"], today: "2026-02-01", data_as_of: null } } : undefined));
    expect(await screen.findByText(/does not mean there is nothing to do/)).toBeInTheDocument();
  });

  it.each([
    ["a filtered list that is refused", "LOC-A", { status: 403, body: { error: { code: 403, message: "no task access for this location" } } }],
    ["an unfiltered list with an empty scope", "", { status: 200, body: { items: [], total: 0, locations: [], today: "2026-02-01", data_as_of: null } }],
  ])("drops what it showed after access is revoked: %s", async (_name, filter, refusal) => {
    let revoked = false;
    const { user } = await signInAs("viewer", "/tasks", server(["LOC-A"], (url) => {
      if (!revoked) return undefined;
      if (url.startsWith("/api/tasks?")) return refusal;
      if (url === "/api/tasks/access") return { status: 200, body: { username: "test", admin: false, locations: [], supervises: [] } };
      if (url.startsWith("/api/tasks/7")) return { status: 404, body: { error: { code: 404, message: "task not found" } } };
      return undefined;
    }));
    if (filter) await user.selectOptions(await screen.findByLabelText("Location"), filter);
    await user.click(await screen.findByRole("button", { name: /Open task 7/ }));
    await screen.findByRole("heading", { name: /Task 7: Refill shelf/ });         // the panel is open when access goes
    revoked = true;
    await user.selectOptions(screen.getByLabelText("Show"), "all");
    expect(await screen.findByText(/not a member of any location's task team/)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText(/Refill shelf/)).not.toBeInTheDocument());
    expect(screen.queryByText(/nothing to do|No recorded tasks match/)).not.toBeInTheDocument();
  });

  it("does not ask for tasks before it knows the reader has a location", async () => {
    const { calls } = await signInAs("viewer", "/tasks", server([]));
    await screen.findByText(/not a member of any location's task team/);
    expect(calls.filter((c) => c.url.startsWith("/api/tasks?"))).toHaveLength(0);
  });
});
