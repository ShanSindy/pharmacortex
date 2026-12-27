import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BrowserRouter } from "react-router";
import { App } from "../App";
import { serve, type Handler } from "../test/harness";

// The huddle page is loaded on demand. Holding its module open keeps the task page on screen after the reader has already gone elsewhere,
// which is the only state in which a late answer can still act on the page that was left.
const { gate, risks } = vi.hoisted(() => {
  const make = () => { let open: () => void = () => {}; const wait = new Promise<void>((r) => { open = r; }); return { wait, open: () => open() }; };
  return { gate: make(), risks: make() };      // a page module loads once, so each test that needs one held takes its own
});
vi.mock("./HuddlePage", async (original) => { await gate.wait; return await original<typeof import("./HuddlePage")>(); });
vi.mock("./RisksPage", async (original) => { await risks.wait; return await original<typeof import("./RisksPage")>(); });

afterEach(() => { vi.unstubAllGlobals(); window.history.replaceState(null, "", "/"); });

const task = { id: 7, version: 1, location_id: "LOC-A", med_id: null, kind: "other", priority: "normal", title: "Check the shelf", state: "open", owner: null,
  created_by: "pat", due_date: null, overdue: false, recommendation_id: null, po_id: null, source_data_date: null, escalation: null };

async function savingAtTasks(answer: Promise<{ status: number; body: unknown }>, locations: () => string[] = () => ["LOC-A"]) {
  const handler: Handler = (url, init) => {
    const path = url.replace(/^\/api/, "").split("?")[0];
    if (path === "/tasks/access") return { body: { username: "pat", admin: false, locations: locations(), supervises: [] } };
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

  it("does not take them back when the save is refused because their access was withdrawn meanwhile", async () => {
    let reply: (r: { status: number; body: unknown }) => void = () => {};
    let locations = ["LOC-A"];
    const { user } = await savingAtTasks(new Promise((r) => { reply = r; }), () => locations);
    await user.click(screen.getByRole("link", { name: "Risks" }));
    expect(screen.getByRole("form", { name: "New task" })).toBeInTheDocument();
    locations = [];
    reply({ status: 403, body: { error: { code: 403, message: "no task access for this location" } } });
    await screen.findByText(/Your task-team access changed/);
    expect(window.location.pathname).toBe("/risks");
    risks.open();
    await screen.findByRole("heading", { name: /risk/i, level: 1 });
    expect(window.location.pathname).toBe("/risks");
  });

  it("cannot be cancelled once sent, so a late answer never lands on a form opened afterwards", async () => {
    await savingAtTasks(new Promise(() => {}));
    expect(screen.getByRole("button", { name: "Cancel" })).toBeDisabled();
  });

  it("opens the new task when only the place within the page changed, as the skip link does", async () => {
    let reply: (r: { status: number; body: unknown }) => void = () => {};
    await savingAtTasks(new Promise((r) => { reply = r; }));
    window.history.pushState(null, "", "#main");
    reply({ status: 200, body: task });
    await waitFor(() => expect(window.location.search).toBe("?task=7"));
  });

  it("opens the new task when the reader stayed", async () => {
    await savingAtTasks(Promise.resolve({ status: 200, body: task }));
    await waitFor(() => expect(window.location.search).toBe("?task=7"));
  });
});
