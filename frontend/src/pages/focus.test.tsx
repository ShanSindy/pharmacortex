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

  const refused = { status: 409, body: { error: { code: 409, message: "changed since you read it" } } };

  it.each([
    ["succeeds", { status: 200, body: { changed: true, level: "none", username: "kim", location_id: "LOC-A", unfinished_owned: 0 } }, "kim at LOC-A: No access.", "none"],
    ["fails", refused, "changed since you read it", "member"],
  ])("leaves focus and an unsaved choice in another cell when a save %s", async (_name, result, said, after) => {
    let reply: (r: { status: number; body: unknown }) => void = () => {};
    let level = "member";
    const two = () => ({ locations: ["LOC-A", "LOC-B"], users: [{ username: "kim", role: "viewer", active: true, grants: level === "none" ? { "LOC-B": "member" } : { "LOC-A": level, "LOC-B": "member" } }] });
    const { user } = await signInAs("admin", "/access", (url, init) => {
      const path = url.replace(/^\/api/, "").split("?")[0];
      if (path === "/admin/task-access" && init.method === "POST") return new Promise((r) => { reply = r; });
      if (path === "/admin/task-access") return { body: two() };
      if (path === "/admin/task-access/history") return { body: { items: [] } };
      return undefined;
    });
    await user.selectOptions(await screen.findByLabelText("Access for kim at LOC-A"), "none");
    await user.click(screen.getByRole("button", { name: "Save access for kim at LOC-A" }));
    const other = screen.getByLabelText("Access for kim at LOC-B") as HTMLSelectElement;
    await user.selectOptions(other, "supervisor");
    other.focus();
    level = after;
    reply(result);
    await screen.findByText(said);
    await waitFor(() => expect((screen.getByLabelText("Access for kim at LOC-A") as HTMLSelectElement).value).toBe(after));
    expect(screen.getByLabelText("Access for kim at LOC-B")).toBe(other);
    expect(other).toHaveFocus();
    expect(other.value).toBe("supervisor");
  });

  it("moves to the failure message when a save is refused and the reader has not moved", async () => {
    const { user } = await signInAs("admin", "/access", (url, init) => {
      const path = url.replace(/^\/api/, "").split("?")[0];
      if (path === "/admin/task-access" && init.method === "POST") return refused;
      if (path === "/admin/task-access") return { body: people("member") };
      if (path === "/admin/task-access/history") return { body: { items: [] } };
      return undefined;
    });
    await user.selectOptions(await screen.findByLabelText("Access for kim at LOC-A"), "none");
    await user.click(screen.getByRole("button", { name: "Save access for kim at LOC-A" }));
    await waitFor(() => expect(screen.getByRole("alert").parentElement).toHaveFocus());
    expect(screen.getByRole("alert")).toHaveTextContent("changed since you read it");
  });

  it("returns to the question when the assistant fails", async () => {
    const { user } = await signInAs("viewer", "/assistant", (url) => (url.startsWith("/api/assistant/ask") ? { status: 500, body: { error: { code: 500, message: "no answer" } } } : undefined));
    await user.type(await screen.findByLabelText("Question"), "overdue tasks at LOC-A");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    await waitFor(() => expect(screen.getByLabelText("Question")).toHaveFocus());
    expect(screen.getByRole("alert")).toHaveTextContent("no answer");
  });
});
