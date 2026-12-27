import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); });

const task = {
  id: 7, version: 3, location_id: "LOC-A", med_id: "MED-001", kind: "inventory_discrepancy", priority: "high", title: "Recount the bin", state: "done", owner: "test",
  created_by: "test", due_date: null, overdue: false, recommendation_id: null, po_id: null, source_data_date: "2025-12-31", escalation: null,
};
const entry = { id: 3, outcome: "record_error_found", note: "Bin held 4", evidence_ref: "count sheet 14", by: "lead", at: "2026-01-02T09:00:00+00:00", supersedes: null, current: true,
  stock_record: { on_hand: 6, as_of: "2025-12-31" } };
const detail = (over: Record<string, unknown> = {}) => ({ ...task, data_as_of: "2025-12-31", source: null, history: [], resolutions: [], may_resolve: false, stock_record: { on_hand: 6, as_of: "2025-12-31" }, ...over });

function server(shown: () => unknown, extra?: Handler): Handler {
  return (url, init) => {
    const done = extra?.(url, init);
    if (done) return done;
    const path = url.replace(/^\/api/, "").split("?")[0];
    if (path === "/tasks/access") return { status: 200, body: { username: "test", admin: false, locations: ["LOC-A"], supervises: [] } };
    if (path === "/tasks/assignees") return { status: 200, body: { items: ["test"] } };
    if (path === "/tasks/7" && (init?.method ?? "GET") === "GET") return { status: 200, body: shown() };
    if (path === "/tasks") return { status: 200, body: { items: [task], total: 1, page: 1, page_size: 25, locations: ["LOC-A"], today: "2026-02-01", data_as_of: "2025-12-31" } };
    return undefined;
  };
}
async function open(handler: Handler) {
  const signed = await signInAs("viewer", "/tasks", handler);
  await signed.user.click(await screen.findByRole("button", { name: /Open task 7/ }));
  const panel = await screen.findByRole("region", { name: "Investigation resolution" });
  return { ...signed, panel };
}
const sent = (calls: { url: string; init?: RequestInit }[]) => calls.filter((c) => c.url.endsWith("/tasks/7/resolutions")).map((c) => JSON.parse(String(c.init?.body)));

describe("discrepancy resolution", () => {
  it("says a completed investigation is not a resolution, and offers no form to someone who may not confirm", async () => {
    const { panel } = await open(server(() => detail()));
    expect(panel).toHaveTextContent("No resolution is recorded");
    expect(panel).toHaveTextContent("supervisor of this location or an administrator");
    expect(within(panel).queryByRole("button", { name: /resolution/i })).not.toBeInTheDocument();
  });

  it("shows who reported what, apart from what the stock record said, and notes that the record has changed", async () => {
    const { panel } = await open(server(() => detail({ resolutions: [entry], stock_record: { on_hand: 4, as_of: "2026-01-03" } })));
    expect(panel).toHaveTextContent("Record found to be wrong, not corrected here");
    expect(panel).toHaveTextContent("Reported by lead");
    expect(panel).toHaveTextContent("count sheet 14");
    expect(panel).toHaveTextContent("stock record then showed 6 on hand (data of 2025-12-31)");
    expect(panel).toHaveTextContent("has changed since");
  });

  it("records the chosen outcome against the version that was read, with no outcome preselected", async () => {
    let recorded = false;
    const { user, calls, panel } = await open(server(() => detail({ may_resolve: true, resolutions: recorded ? [entry] : [] }), (url, init) => {
      if (!url.endsWith("/tasks/7/resolutions") || init?.method !== "POST") return undefined;
      recorded = true;
      return { status: 200, body: detail({ may_resolve: true, resolutions: [entry] }) };
    }));
    const form = within(panel);
    expect(form.getByLabelText("What was found")).toHaveValue("");
    await user.click(form.getByRole("button", { name: "Record resolution" }));
    expect(sent(calls)).toHaveLength(0);
    await user.selectOptions(form.getByLabelText("What was found"), "no_discrepancy");
    await user.type(form.getByLabelText("What was checked"), "Counted twice");
    await user.click(form.getByRole("button", { name: "Record resolution" }));
    await waitFor(() => expect(sent(calls)).toHaveLength(1));
    expect(sent(calls)[0]).toMatchObject({ task_version: 3, outcome: "no_discrepancy", note: "Counted twice" });
    expect(sent(calls)[0].supersedes).toBeUndefined();
    expect(await screen.findByRole("button", { name: "Replace resolution" })).toBeInTheDocument();
  });

  it("asks where an attested correction can be checked, and names the entry it replaces", async () => {
    const { user, calls, panel } = await open(server(() => detail({ may_resolve: true, resolutions: [entry] }), (url, init) =>
      url.endsWith("/tasks/7/resolutions") && init?.method === "POST" ? { status: 409, body: { error: { code: 409, message: "reload" } } } : undefined));
    const form = within(panel);
    await user.selectOptions(form.getByLabelText("What was found"), "correction_attested");
    await user.type(form.getByLabelText("What was checked"), "Adjustment seen");
    await user.click(form.getByRole("button", { name: "Replace resolution" }));
    expect(sent(calls)).toHaveLength(0);
    expect(form.getByRole("alert")).toHaveTextContent("where the correction can be checked");
    await user.type(form.getByLabelText("Evidence reference (required for a correction)"), "log 22");
    await user.click(form.getByRole("button", { name: "Replace resolution" }));
    await waitFor(() => expect(sent(calls)).toHaveLength(1));
    expect(sent(calls)[0]).toMatchObject({ supersedes: 3, evidence_ref: "log 22" });
  });

  it("is absent from other kinds of task", async () => {
    const { user } = await signInAs("viewer", "/tasks", server(() => detail({ kind: "equipment" })));
    await user.click(await screen.findByRole("button", { name: /Open task 7/ }));
    await screen.findByRole("button", { name: "Close panel" });
    expect(screen.queryByRole("region", { name: "Investigation resolution" })).not.toBeInTheDocument();
  });

  it("resends the same submission when the answer was lost, so it is recorded once", async () => {
    let recorded = false;
    let lost = true;
    const { user, calls, panel } = await open(server(() => detail({ may_resolve: true, version: recorded ? 4 : 3, resolutions: recorded ? [entry] : [] }), (url, init) => {
      if (!url.endsWith("/tasks/7/resolutions") || init?.method !== "POST") return undefined;
      recorded = true;
      if (lost) { lost = false; return { status: 500, body: { error: { code: 500, message: "connection lost" } } }; }
      return { status: 200, body: detail({ may_resolve: true, version: 4, resolutions: [entry] }) };
    }));
    const form = within(panel);
    await user.selectOptions(form.getByLabelText("What was found"), "no_discrepancy");
    await user.type(form.getByLabelText("What was checked"), "Counted twice");
    await user.click(form.getByRole("button", { name: "Record resolution" }));
    await user.click(await form.findByRole("button", { name: "Replace resolution" }));
    await waitFor(() => expect(sent(calls)).toHaveLength(2));
    expect(sent(calls)[1]).toEqual(sent(calls)[0]);
  });

  it("resends the same submission when the connection drops after it was recorded", async () => {
    let recorded = false;
    let lost = true;
    const { user, calls, panel } = await open(server(() => detail({ may_resolve: true, version: recorded ? 4 : 3, resolutions: recorded ? [entry] : [] }), (url, init) => {
      if (!url.endsWith("/tasks/7/resolutions") || init?.method !== "POST") return undefined;
      recorded = true;
      if (lost) { lost = false; throw new TypeError("Failed to fetch"); }
      return { status: 200, body: detail({ may_resolve: true, version: 4, resolutions: [entry] }) };
    }));
    const form = within(panel);
    await user.selectOptions(form.getByLabelText("What was found"), "no_discrepancy");
    await user.type(form.getByLabelText("What was checked"), "Counted twice");
    await user.click(form.getByRole("button", { name: "Record resolution" }));
    await user.click(await form.findByRole("button", { name: "Replace resolution" }));
    await waitFor(() => expect(sent(calls)).toHaveLength(2));
    expect(sent(calls)[1]).toEqual(sent(calls)[0]);
  });

  it("does not offer reopening to someone the server would refuse once a resolution stands", async () => {
    const { panel } = await open(server(() => detail({ resolutions: [entry] })));
    expect(panel).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reopen" })).not.toBeInTheDocument();
    expect(panel).toHaveTextContent("reopen");
  });

  it("says when no stock record was read because no medication is named", async () => {
    const { panel } = await open(server(() => detail({ med_id: null, stock_record: null, resolutions: [{ ...entry, stock_record: null }] })));
    expect(panel).toHaveTextContent("No stock record was read");
  });
});
