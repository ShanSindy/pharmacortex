import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BrowserRouter } from "react-router";
import { App } from "../App";
import { serve, type Handler } from "../test/harness";

// The huddle page is loaded on demand. Holding its module open keeps the task page on screen after the reader has already gone elsewhere,
// which is the only state in which a late answer can still act on the page that was left.
const gate = vi.hoisted(() => { let open: () => void = () => {}; const wait = new Promise<void>((r) => { open = r; }); return { wait, open: () => open() }; });
vi.mock("./HuddlePage", async (original) => { await gate.wait; return await original<typeof import("./HuddlePage")>(); });

afterEach(() => { vi.unstubAllGlobals(); window.history.replaceState(null, "", "/"); });

const task = { id: 7, version: 1, location_id: "LOC-A", med_id: null, kind: "other", priority: "normal", title: "Check the shelf", state: "open", owner: null,
  created_by: "pat", due_date: null, overdue: false, recommendation_id: null, po_id: null, source_data_date: null, escalation: null };

async function savingAtTasks(answer: Promise<{ status: number; body: unknown }>) {
  const handler: Handler = (url, init) => {
    const path = url.replace(/^\/api/, "").split("?")[0];
    if (path === "/tasks/access") return { body: { username: "pat", admin: false, locations: ["LOC-A"], supervises: [] } };
    if (path === "/tasks" && init.method === "POST") return answer;
    if (path === "/tasks/7") return { body: { ...task, data_as_of: null, source: null, history: [] } };
    if (path === "/tasks") return { body: { items: [], total: 0, page: 1, page_size: 25, locations: ["LOC-A"], today: "2026-02-01", data_as_of: null } };
    return undefined;
  };
  const calls = serve("viewer", handler);
  window.history.replaceState(null, "", "/tasks");
  render(<BrowserRouter><App /></BrowserRouter>);
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Username"), "pat");
  await user.type(screen.getByLabelText("Password"), "correct horse");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  await user.click(await screen.findByRole("button", { name: "New task" }));
  await user.type(screen.getByLabelText("Title"), "Check the shelf");
  await user.click(screen.getByRole("button", { name: "Save task" }));
  return { user, saves: () => calls.filter((c) => c.url === "/api/tasks" && c.init.method === "POST").length };
}

describe("an answer that arrives after the reader has gone elsewhere", () => {
  it("does not take them back while the page they chose is still loading, and the task stays saved", async () => {
    let reply: (r: { status: number; body: unknown }) => void = () => {};
    const { user, saves } = await savingAtTasks(new Promise((r) => { reply = r; }));
    await user.dblClick(screen.getByRole("button", { name: /Saving|Save task/ }));      // a repeated submission while waiting sends nothing more
    await user.click(screen.getByRole("link", { name: "Daily huddle" }));
    expect(window.location.pathname).toBe("/huddle");
    expect(screen.getByRole("form", { name: "New task" })).toBeInTheDocument();      // the old page is still showing: the window in question
    reply({ status: 200, body: task });
    await screen.findByText(/Task 7 recorded/);
    expect(window.location.pathname + window.location.search).toBe("/huddle");
    expect(saves()).toBe(1);
    gate.open();
    await screen.findByRole("heading", { name: "Daily huddle" });
    expect(window.location.pathname).toBe("/huddle");
  });

  it("opens the new task when the reader stayed", async () => {
    await savingAtTasks(Promise.resolve({ status: 200, body: task }));
    await waitFor(() => expect(window.location.search).toBe("?task=7"));
  });
});
