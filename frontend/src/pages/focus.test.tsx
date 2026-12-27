import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); });

const answer = { answer: "No overdue tasks are recorded.", ai_generated: false, fallback_reason: "language model switched off", sources: [], tool_calls: [], disclaimer: "" };
const people = (level: string) => ({ locations: ["LOC-A"], users: [{ username: "kim", role: "viewer", active: true, grants: level === "none" ? {} : { "LOC-A": level } }] });

describe("focus after an action whose control goes away or is disabled", () => {
  it("moves to the assistant's answer, so it is reached and read", async () => {
    const { user } = await signInAs("viewer", "/assistant", (url) => (url.startsWith("/api/assistant/ask") ? { body: answer } : undefined));
    await user.type(await screen.findByLabelText("Question"), "overdue tasks at LOC-A");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    await waitFor(() => expect(screen.getByRole("heading", { name: "Q: overdue tasks at LOC-A" })).toHaveFocus());
  });

  it("leaves focus where the reader has gone while the answer was awaited", async () => {
    let reply: (r: { body: unknown }) => void = () => {};
    const { user } = await signInAs("viewer", "/assistant", (url) => (url.startsWith("/api/assistant/ask") ? new Promise((r) => { reply = r; }) : undefined));
    await user.type(await screen.findByLabelText("Question"), "overdue tasks at LOC-A");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    const elsewhere = screen.getByRole("button", { name: "Show" });      // another form's submit button
    elsewhere.focus();
    reply({ body: answer });
    await screen.findByRole("heading", { name: "Q: overdue tasks at LOC-A" });
    expect(elsewhere).toHaveFocus();
  });

  it("moves to the message saying what was saved in team access", async () => {
    let level = "member";
    const handler: Handler = (url, init) => {
      const path = url.replace(/^\/api/, "").split("?")[0];
      if (path === "/admin/task-access" && init.method === "POST") { level = "none"; return { body: { changed: true, level, username: "kim", location_id: "LOC-A", unfinished_owned: 0 } }; }
      if (path === "/admin/task-access") return { body: people(level) };
      if (path === "/admin/task-access/history") return { body: { items: [] } };
      return undefined;
    };
    const { user } = await signInAs("admin", "/access", handler);
    await user.selectOptions(await screen.findByLabelText("Access for kim at LOC-A"), "none");
    await user.click(screen.getByRole("button", { name: "Save access for kim at LOC-A" }));
    await waitFor(() => expect(screen.getByText("kim at LOC-A: No access.")).toHaveFocus());
  });
});
