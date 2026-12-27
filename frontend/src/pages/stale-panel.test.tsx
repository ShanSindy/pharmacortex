import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); });

const task = { id: 7, version: 1, location_id: "LOC-A", med_id: null, kind: "other", priority: "normal", title: "Check the shelf", state: "open", owner: null,
  created_by: "test", due_date: null, overdue: false, recommendation_id: null, po_id: null, source_data_date: null, escalation: null };
const detail = { ...task, data_as_of: null, source: null, history: [] };

describe("a task opened again while it is being read again", () => {
  it("shows what was read before, but offers no change until the current version has arrived", async () => {
    let reads = 0;
    let answer: (r: { status: number; body: unknown }) => void = () => {};
    const handler: Handler = (url) => {
      const path = url.replace(/^\/api/, "").split("?")[0];
      if (path === "/tasks/access") return { body: { username: "test", admin: false, locations: ["LOC-A"], supervises: ["LOC-A"] } };
      if (path === "/tasks/assignees") return { body: { items: ["test"] } };
      if (path === "/tasks/7") return ++reads === 1 ? { body: detail } : new Promise((r) => { answer = r; });
      if (path === "/tasks") return { body: { items: [task], total: 1, page: 1, page_size: 25, locations: ["LOC-A"], today: "2026-02-01", data_as_of: null } };
      return undefined;
    };
    const { user } = await signInAs("viewer", "/tasks", handler);
    const opener = await screen.findByRole("button", { name: /^Open task 7/ });
    await user.click(opener);
    await user.click(await screen.findByRole("button", { name: "Close panel" }));
    await user.click(opener);                                  // the copy from a moment ago is shown at once
    const panel = within(await screen.findByRole("region", { name: "Task 7" }));
    expect(panel.getByRole("button", { name: "Claim" })).toBeDisabled();
    expect(panel.getByRole("button", { name: "Comment" })).toBeDisabled();
    expect(panel.getByRole("button", { name: "Close panel" })).toBeEnabled();
    answer({ status: 200, body: { ...detail, version: 2 } });
    await waitFor(() => expect(panel.getByRole("button", { name: "Claim" })).toBeEnabled());
  });
});
