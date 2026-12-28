import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); });

const handoff = {
  id: 4, location_id: "LOC-A", note: "Fridge check open", omitted: 0, created_by: "someone", created_at: "2026-01-01T18:00:00+00:00", acknowledged_by: null, acknowledged_at: null,
  items: [{ task_id: 7, title: "Refill shelf", kind: "restock", state: "open", priority: "urgent", owner: null, due_date: "2026-01-01", escalation_waiting: false }],
};

const summaryRow = (location_id: string, median: number | null = null) => ({
  location_id,
  now: { unfinished: 4, unowned: 3, overdue: 1, escalations_waiting: 0, discrepancies_unfinished: 2 },
  period: { raised: 6, completed: 2, cancelled: 1, reopened: 1, median_days_to_complete: median, handoffs_written: 1, handoffs_unacknowledged: 1 },
  discrepancy: { open: 2, in_progress: 1, awaiting_resolution: 3, record_wrong_not_checked: 1, investigations_completed: 4, resolutions_recorded: 1, resolutions_inconclusive: 0, reopenings: 0, median_days_to_resolution: median },
});

const nothing = { finished: { total: 0, items: [] }, added: { total: 0, items: [] }, carried: { total: 0, items: [] }, unlisted: { total: 0, items: [] } };
const row = (id: number, title: string, state = "open", owner: string | null = null) => ({ id, title, state, priority: "normal", owner, due_date: null });

function server(locations: string[], handoffs: unknown[] = [handoff], extra?: Handler): Handler {
  return (url, init) => {
    const done = extra?.(url, init);
    if (done) return done;
    const path = url.replace(/^\/api/, "").split("?")[0];
    if (path === "/tasks/access") return { status: 200, body: { username: "test", admin: false, locations } };
    if (path === "/tasks/summary") return { status: 200, body: { days: 30, today: "2026-01-02", locations, items: locations.map((id) => summaryRow(id)) } };
    if (path === "/tasks") return { status: 200, body: { items: [], total: 0, locations, today: "2026-01-02", data_as_of: "2025-12-31" } };
    if (path === "/handoffs" && (init?.method ?? "GET") === "GET") return { status: 200, body: { items: handoffs, total: handoffs.length, page: 1, page_size: 5, locations } };
    if (path === "/handoffs/since") return { status: 200, body: { location_id: "LOC-A", locations, handoff: null, ...nothing } };
    if (path === "/locations") return { status: 200, body: { items: [{ location_id: "LOC-A", name: "Central" }] } };
    return undefined;
  };
}
const posted = (calls: { url: string; init?: RequestInit }[]) => calls.filter((c) => c.init?.method === "POST" && c.url.startsWith("/api/handoffs"));

describe("huddle page", () => {
  it("links each task it names to that task", async () => {
    const item = { id: 7, location_id: "LOC-A", title: "Refill shelf", state: "open", priority: "urgent", owner: null, due_date: null };
    await signInAs("viewer", "/huddle", server(["LOC-A"], [handoff], (url) =>
      url.startsWith("/api/tasks?") && url.includes("overdue=true") ? { status: 200, body: { items: [item], total: 1, locations: ["LOC-A"], today: "2026-01-02" } } : undefined));
    const card = await screen.findByRole("region", { name: "Overdue tasks" });
    await waitFor(() => expect(card.querySelector("a[href='/tasks?task=7']")).toHaveTextContent("Refill shelf"));
    expect(document.querySelectorAll("a[href='/tasks?task=7']")).toHaveLength(2);      // and the same task inside the recorded handoff
  });

  it("leaves focus on the task a link opens, also the second time", async () => {
    const item = { id: 7, location_id: "LOC-A", title: "Refill shelf", state: "open", priority: "urgent", owner: null, due_date: null };
    const full = { ...item, version: 1, med_id: null, kind: "restock", created_by: "x", overdue: false, recommendation_id: null, po_id: null, source_data_date: null, escalation: null, source: null, data_as_of: null, history: [] };
    const { user } = await signInAs("viewer", "/huddle", server(["LOC-A"], [], (url) => {
      if (url === "/api/tasks/access") return { status: 200, body: { username: "test", admin: false, locations: ["LOC-A"], supervises: [] } };
      if (url === "/api/tasks/assignees?location=LOC-A") return { status: 200, body: { items: [] } };
      if (url === "/api/tasks/7") return { status: 200, body: full };
      return url.startsWith("/api/tasks?") && url.includes("overdue=true") ? { status: 200, body: { items: [item], total: 1, locations: ["LOC-A"], today: "2026-01-02" } } : undefined;
    }));
    for (let visit = 0; visit < 2; visit++) {
      await user.click(await screen.findByRole("link", { name: "Refill shelf" }));
      await waitFor(() => expect(screen.getByRole("heading", { name: /Task 7/ })).toHaveFocus());
      await user.click(screen.getByRole("link", { name: "Daily huddle" }));
    }
  });

  it("asks for work with no owner", async () => {
    const { calls } = await signInAs("viewer", "/huddle", server(["LOC-A"]));
    expect(await screen.findByText(/No unfinished task is without an owner/)).toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("unowned=true"))).toBe(true);
  });

  it("summarises recorded work by location, and says when a duration is not known", async () => {
    await signInAs("viewer", "/huddle", server(["LOC-A"]));
    const card = await screen.findByRole("region", { name: "Recorded work by location" });
    await waitFor(() => expect(card).toHaveTextContent("LOC-A"));
    expect(card).toHaveTextContent("No completed task to measure");
    expect(card).toHaveTextContent("No resolution to measure");
    expect(within(card).getByRole("group", { name: "Discrepancy investigations now" })).toHaveTextContent("Completed, no resolution recorded");
    expect(card).toHaveTextContent("last 30 days");
    expect(card).toHaveTextContent(/not a measure of safety/i);
  });

  it("sorts the summary by a figure when its heading is chosen", async () => {
    const rows = [summaryRow("LOC-A"), { ...summaryRow("LOC-B"), now: { ...summaryRow("LOC-B").now, overdue: 5 } }];
    const { user } = await signInAs("viewer", "/huddle", server(["LOC-A", "LOC-B"], [], (url) =>
      url.startsWith("/api/tasks/summary") ? { status: 200, body: { days: 30, today: "2026-01-02", locations: ["LOC-A", "LOC-B"], items: rows } } : undefined));
    const table = within(await screen.findByRole("group", { name: "Open work now" }));
    const heading = table.getByRole("button", { name: /Overdue/ });
    await user.click(heading);
    await user.click(heading);
    expect(table.getAllByRole("row")[1]).toHaveTextContent("LOC-B");
  });

  it("reads the summary again after a handoff is acknowledged", async () => {
    const { user, calls } = await signInAs("viewer", "/huddle", server(["LOC-A"], [handoff], (url) =>
      url === "/api/handoffs/4/acknowledge" ? { status: 200, body: handoff } : undefined));
    const reads = () => calls.filter((c) => c.url.startsWith("/api/tasks/summary")).length;
    const button = await screen.findByRole("button", { name: "Acknowledge handoff 4" });
    await waitFor(() => expect(reads()).toBeGreaterThan(0));
    const before = reads();
    await user.click(button);
    await waitFor(() => expect(reads()).toBeGreaterThan(before));
  });

  it("shows no summary figures when the summary cannot be read", async () => {
    await signInAs("viewer", "/huddle", server(["LOC-A"], [], (url) =>
      url.startsWith("/api/tasks/summary") ? { status: 500, body: { error: { code: 500, message: "summary failed" } } } : undefined));
    const card = await screen.findByRole("region", { name: "Recorded work by location" });
    await waitFor(() => expect(card).toHaveTextContent("summary failed"));
    expect(card.querySelector("table")).toBeNull();
  });

  it("shows the handoff as it was recorded", async () => {
    await signInAs("viewer", "/huddle", server(["LOC-A"]));
    expect(await screen.findByText("Fridge check open")).toBeInTheDocument();
    expect(screen.getByText(/as they stood when it was written/)).toBeInTheDocument();
  });

  it("shows nothing, and asks for nothing, when the reader belongs to no location", async () => {
    const { calls } = await signInAs("viewer", "/huddle", server([]));
    expect(await screen.findByText(/not a member of any location's task team/)).toBeInTheDocument();
    expect(screen.queryByText(/among recorded tasks|No handoff is recorded|Fridge check/)).not.toBeInTheDocument();
    expect(calls.filter((c) => /\/api\/(tasks|handoffs)\?/.test(c.url))).toHaveLength(0);
  });

  it("does not report an all-clear when nothing is recorded", async () => {
    await signInAs("viewer", "/huddle", server(["LOC-A"], []));
    expect(await screen.findByText(/No handoff is recorded/)).toBeInTheDocument();
    expect(await screen.findAllByText(/among recorded tasks/)).toHaveLength(4);
  });

  it("names what changed about a carried task, including that it is overdue or was reopened", async () => {
    const row = (id: number, title: string, over: object) => ({ id, title, state: "open", priority: "normal", owner: null, due_date: null, overdue: false, reopened: false, was: {}, ...over });
    await signInAs("viewer", "/huddle", server(["LOC-A"], [handoff], (url) => url.startsWith("/api/handoffs/since") ? { status: 200, body: {
      location_id: "LOC-A", locations: ["LOC-A"], handoff: { id: 1, created_at: "2026-01-01T08:00:00+00:00", created_by: "vera", acknowledged_by: null, omitted: 0 },
      finished: { total: 0, items: [] }, added: { total: 0, items: [] }, unlisted: { total: 0, items: [] },
      carried: { total: 2, changed: 1, items: [
        row(1, "Recount the bin", { state: "in_progress", priority: "high", owner: "otto", overdue: true, due_date: "2025-12-30", reopened: true, was: { owner: "vera", priority: "normal", state: "open" } }),
        row(2, "Call the supplier", {}),
      ] },
    } } : undefined));
    const card = await screen.findByRole("region", { name: "Since the last handoff at LOC-A" });
    await waitFor(() => expect(card).toHaveTextContent("Still open from the handoff (2), 1 changed"));
    const [changed, same] = [...card.querySelectorAll("li")];
    expect(changed).toHaveTextContent("overdue");
    expect(changed).toHaveTextContent("reopened since");
    expect(changed).toHaveTextContent("priority now high, was normal");
    expect(changed).toHaveTextContent("owner was vera");
    expect(changed).toHaveTextContent("was open");
    expect(same).not.toHaveTextContent(/was|overdue|reopened/);
    expect(card).toHaveTextContent("stock risks are not compared");
  });

  it("says when due dates and escalations moved, when nothing carried changed, and what has no earlier copy to compare", async () => {
    const row = (id: number, title: string, over: object) => ({ id, title, state: "open", priority: "normal", owner: null, due_date: null, overdue: false, reopened: false, escalation_waiting: false, was: {}, ...over });
    const respond = (body: object): Handler => (url) => url.startsWith("/api/handoffs/since") ? { status: 200, body: {
      location_id: "LOC-A", locations: ["LOC-A"], handoff: { id: 1, created_at: "2026-01-01T08:00:00+00:00", created_by: "vera", acknowledged_by: null, omitted: 0 },
      finished: { total: 0, items: [] }, added: { total: 0, items: [] }, unlisted: { total: 0, items: [] }, carried: { total: 0, changed: 0, items: [] }, ...body,
    } } : undefined;
    await signInAs("viewer", "/huddle", server(["LOC-A"], [handoff], respond({
      finished: { total: 1, items: [row(9, "Done twice", { state: "done", reopened: true })] },
      carried: { total: 2, changed: 2, items: [
        row(1, "Moved", { due_date: "2026-03-01", escalation_waiting: true, was: { due_date: "2026-01-01", escalation_waiting: false } }),
        row(2, "Cleared", { was: { due_date: null, escalation_waiting: true } }),
      ] },
      unlisted: { total: 1, items: [row(3, "Came back", { reopened: true })] },
    })));
    const card = await screen.findByRole("region", { name: "Since the last handoff at LOC-A" });
    await waitFor(() => expect(card).toHaveTextContent("due date was 2026-01-01"));
    expect(card).toHaveTextContent("escalation raised since");
    expect(card).toHaveTextContent("had no due date");
    expect(card).toHaveTextContent("escalation no longer waiting");
    expect(card).toHaveTextContent("reopened, then closed again");
    expect(card).toHaveTextContent("The handoff holds no copy of these, so how they changed is not known.");
  });

  it("states that nothing carried over changed, naming what was compared", async () => {
    await signInAs("viewer", "/huddle", server(["LOC-A"], [handoff], (url) => url.startsWith("/api/handoffs/since") ? { status: 200, body: {
      location_id: "LOC-A", locations: ["LOC-A"], handoff: { id: 1, created_at: "2026-01-01T08:00:00+00:00", created_by: "vera", acknowledged_by: null, omitted: 0 },
      finished: { total: 0, items: [] }, added: { total: 0, items: [] }, unlisted: { total: 0, items: [] },
      carried: { total: 1, changed: 0, items: [{ id: 1, title: "Same", state: "open", priority: "normal", owner: null, due_date: null, was: {} }] },
    } } : undefined));
    const card = await screen.findByRole("region", { name: "Since the last handoff at LOC-A" });
    await waitFor(() => expect(card).toHaveTextContent("None differs now from the handoff in owner, priority, state, due date or waiting escalation"));
  });

  it("says what changed since the latest handoff and who owns what is left", async () => {
    await signInAs("viewer", "/huddle", server(["LOC-A"], [handoff], (url) => url.startsWith("/api/handoffs/since") ? { status: 200, body: {
      location_id: "LOC-A", locations: ["LOC-A"], handoff: { id: 4, created_at: "2026-01-01T18:00:00+00:00", created_by: "someone", acknowledged_by: null, omitted: 0 },
      ...nothing, finished: { total: 3, items: [row(1, "Counted the shelf", "done", "pat")] }, carried: { total: 12, items: [row(2, "Call the supplier")] } } } : undefined));
    const card = await screen.findByRole("region", { name: "Since the last handoff at LOC-A" });
    await waitFor(() => expect(card).toHaveTextContent("Compared with handoff 4, written 2026-01-01 18:00 UTC by someone, not yet acknowledged"));
    expect(card).toHaveTextContent("Finished or cancelled since (3)");
    expect(card).toHaveTextContent("Counted the shelf (done, pat)");
    expect(card).toHaveTextContent("Still open from the handoff (12)");
    expect(card).toHaveTextContent("Call the supplier (open, no owner)");
    expect(card).toHaveTextContent("2 more not shown");
    expect(card).toHaveTextContent("11 more: open the task list");
    expect(within(card).getAllByRole("link", { name: "open the task list" })).toHaveLength(1);
    expect(card).toHaveTextContent("New since and still open (0)");
    expect(card).not.toHaveTextContent("not listed in it");
  });

  it("does not claim that nothing changed when there is no handoff to compare with", async () => {
    await signInAs("viewer", "/huddle", server(["LOC-A"]));
    expect(await screen.findByText(/Nothing to compare with: no handoff is recorded/)).toBeInTheDocument();
    expect(screen.queryByText(/Finished or cancelled since/)).not.toBeInTheDocument();
  });

  it("drops the handoffs it showed once membership is withdrawn", async () => {
    let revoked = false;
    const gone = { status: 403, body: { error: { code: 403, message: "no task access for this location" } } };
    const { user } = await signInAs("viewer", "/huddle", server(["LOC-A"], [handoff], (url) => {
      if (!revoked) return undefined;
      if (url === "/api/tasks/access") return { status: 200, body: { username: "test", admin: false, locations: [], supervises: [] } };
      return /\/api\/(tasks|handoffs)/.test(url) ? gone : undefined;
    }));
    await screen.findByText("Fridge check open");
    revoked = true;
    await user.selectOptions(screen.getByLabelText("Location"), "LOC-A");
    expect(await screen.findByText(/not a member of any location's task team/)).toBeInTheDocument();
    expect(screen.queryByText("Fridge check open")).not.toBeInTheDocument();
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

  it("shows no count or all-clear for a location whose tasks could not be read", async () => {
    const { user } = await signInAs("viewer", "/huddle", server(["LOC-A"], [], (url) =>
      url.startsWith("/api/tasks?") && url.includes("location=LOC-A") ? { status: 500, body: { error: { code: 500, message: "boom" } } } : undefined));
    expect(await screen.findAllByText(/among recorded tasks/)).toHaveLength(4);
    await user.selectOptions(screen.getByLabelText("Location"), "LOC-A");
    await waitFor(() => expect(screen.getAllByRole("alert").length).toBeGreaterThanOrEqual(3));
    expect(screen.queryByText(/among recorded tasks/)).not.toBeInTheDocument();
  });

  it.each([
    ["an earlier record", { status: 200, body: { ...handoff, duplicate: true } }, /already recorded/],
    ["a conflicting earlier record", { status: 409, body: { error: { code: 409, message: { message: "handoff 4 was already recorded", handoff_id: 4 } } } }, /already recorded/],
  ])("does not report %s as a new handoff, and the next attempt is a new request", async (_name, reply, said) => {
    const { user, calls } = await signInAs("viewer", "/huddle?location=LOC-A", server(["LOC-A"], [], (url, init) =>
      url === "/api/handoffs" && init?.method === "POST" ? reply : undefined));
    await user.click(await screen.findByRole("button", { name: "Record handoff" }));
    expect(await screen.findByText(said)).toBeInTheDocument();
    expect(screen.queryByText("Handoff recorded.")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Record handoff" }));
    await waitFor(() => expect(posted(calls)).toHaveLength(2));
    const ids = posted(calls).map((c) => JSON.parse(String(c.init?.body)).request_id);
    expect(ids[0]).not.toBe(ids[1]);
  });

  it("does not show an earlier all-clear while it is being read again", async () => {
    let hang = false;
    const { user } = await signInAs("viewer", "/huddle", server(["LOC-A"], [], (url) =>
      hang && url.startsWith("/api/tasks?") ? new Promise(() => {}) : undefined));
    expect(await screen.findAllByText(/among recorded tasks/)).toHaveLength(4);
    await user.click(screen.getByRole("link", { name: "Tasks" }));
    await screen.findByRole("heading", { name: "Operational tasks" });
    hang = true;
    await user.click(screen.getByRole("link", { name: "Daily huddle" }));
    await screen.findByRole("heading", { name: "Daily huddle" });
    await screen.findByText(/No handoff is recorded/);
    expect(screen.queryByText(/among recorded tasks/)).not.toBeInTheDocument();
  });

  it("lets the note be corrected after an error: the alert takes focus once, not on every keystroke", async () => {
    const { user } = await signInAs("viewer", "/huddle?location=LOC-A", server(["LOC-A"], []));
    const note = await screen.findByLabelText("Note (optional)");
    await user.type(note, "ab");
    await user.click(screen.getByRole("button", { name: "Record handoff" }));
    expect(screen.getByRole("alert")).toHaveFocus();
    await user.type(note, "cdef");
    expect(note).toHaveValue("abcdef");
    expect(note).toHaveFocus();
  });

  it("says the unread handoff count is unavailable rather than dropping it", async () => {
    await signInAs("viewer", "/huddle", server(["LOC-A"], [handoff], (url) =>
      url.includes("pending=true") ? { status: 500, body: { error: { code: 500, message: "boom" } } } : undefined));
    expect(await screen.findByText(/unacknowledged handoffs is unavailable/)).toBeInTheDocument();
  });
});

describe("overview recorded work", () => {
  const overview = { status: 200, body: { as_of: "2025-12-31", medications: 36, locations: 3, series: 108, stockout_alerts: 0, expiry_alerts: 0, anomaly_series: 0, expiring_units_30d: 0, stockout_alert_threshold: 0.15, note: "Synthetic data.", top_stockout: [], top_expiry: [] } };
  const totals = (url: string) => ({ status: 200, body: { items: [], locations: ["LOC-A"], total: url.includes("escalated") ? 2 : url.includes("overdue") ? 1 : 3, today: "2026-02-01" } });
  const access = (locations: string[]) => ({ status: 200, body: { username: "test", admin: false, locations, supervises: [] } });
  const overviewServer = (locations: string[], lists: (url: string) => ReturnType<Handler>): Handler => (url) =>
    url.endsWith("/overview") ? overview : url === "/api/tasks/access" ? access(locations) : /\/api\/(tasks|handoffs)\?/.test(url) ? lists(url) : undefined;

  it("counts recorded work in the reader's locations and links to the huddle", async () => {
    await signInAs("viewer", "/", overviewServer(["LOC-A"], totals));
    const card = await screen.findByRole("region", { name: "Recorded work" });
    await waitFor(() => expect(card).toHaveTextContent("Escalations waiting: 2"));
    expect(card).toHaveTextContent("Overdue tasks: 1");
    expect(card).toHaveTextContent("Handoffs not yet acknowledged: 3");
    expect(card).toHaveTextContent("your locations only (LOC-A)");
    expect(card.querySelector('a[href="/huddle"]')).not.toBeNull();
  });

  it("puts recorded work ahead of the review queue, so what is waiting on a person is read first", async () => {
    const queued = { status: 200, body: { ...overview.body, review_queue: { pending: 0, truncated: false, by_readiness: {} } } };
    await signInAs("viewer", "/", (url, init) => url.endsWith("/overview") ? queued : overviewServer(["LOC-A"], totals)(url, init));
    const work = await screen.findByRole("region", { name: "Recorded work" });
    const queue = screen.getByRole("region", { name: "Recommendations waiting for review" });
    expect(work.compareDocumentPosition(queue) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("says a count is unavailable rather than showing zero", async () => {
    await signInAs("viewer", "/", overviewServer(["LOC-A"], () => ({ status: 500, body: { error: { code: 500, message: "boom" } } })));
    const card = await screen.findByRole("region", { name: "Recorded work" });
    await waitFor(() => expect(card).toHaveTextContent("Escalations waiting: unavailable"));
    expect(card).not.toHaveTextContent(": 0");
  });

  it("gives no counts to someone outside every team", async () => {
    await signInAs("viewer", "/", overviewServer([], totals));
    const card = await screen.findByRole("region", { name: "Recorded work" });
    await waitFor(() => expect(card).toHaveTextContent("not a member of any location's task team"));
    expect(card).not.toHaveTextContent("Escalations waiting");
  });
});
