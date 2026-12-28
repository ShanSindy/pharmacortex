import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); });

function server(post: (body: Record<string, string>) => { status?: number; body: unknown }, level: () => string): Handler {
  return (url, init) => {
    const path = url.replace(/^\/api/, "").split("?")[0];
    if (path === "/admin/task-access/history") return { body: { items: [{ id: 1, at: "2026-01-01T10:00:00+00:00", by: null, username: "vera", location_id: "LOC-A", level: "member", previous: null }] } };
    if (path !== "/admin/task-access") return undefined;
    if (init.method === "POST") return post(JSON.parse(init.body as string));
    return { body: { locations: ["LOC-A"], users: [
      { username: "adam", role: "admin", active: true, grants: {} },
      { username: "gone", role: "viewer", active: false, grants: { "LOC-A": "member" } },
      { username: "vera", role: "viewer", active: true, grants: level() === "none" ? {} : { "LOC-A": level() } },
    ] } };
  };
}
const posts = (calls: { url: string; init: RequestInit }[]) => calls.filter((c) => c.init.method === "POST" && c.url === "/api/admin/task-access").map((c) => JSON.parse(c.init.body as string));

describe("team access page", () => {
  it("sends nothing until Save, then states what the screen showed", async () => {
    let level = "member";
    const { calls, user } = await signInAs("admin", "/access", server((b) => { level = b.level; return { body: { changed: true, unfinished_owned: 2, ...b } }; }, () => level));
    const select = await screen.findByLabelText("Access for vera at LOC-A");
    await user.selectOptions(select, "none");
    expect(posts(calls)).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "Save access for vera at LOC-A" }));
    expect(posts(calls)).toEqual([{ username: "vera", location_id: "LOC-A", level: "none", expected: "member" }]);
    expect(await screen.findByRole("status")).toHaveTextContent("2 unfinished task(s) there still name them as owner");
    await waitFor(() => expect(screen.getByLabelText("Access for vera at LOC-A")).toHaveValue("none"));
  });

  it("after a refused stale change shows what is true now", async () => {
    let level = "member";
    const { user } = await signInAs("admin", "/access", server(() => { level = "supervisor"; return { status: 409, body: { error: { code: 409, message: "access is now 'supervisor', not 'member'; reload and try again" } } }; }, () => level));
    await user.selectOptions(await screen.findByLabelText("Access for vera at LOC-A"), "none");
    await user.click(screen.getByRole("button", { name: "Save access for vera at LOC-A" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("access is now 'supervisor'");
    await waitFor(() => expect(screen.getByLabelText("Access for vera at LOC-A")).toHaveValue("supervisor"));
  });

  it("offers only removal for an inactive account and no control for an administrator", async () => {
    await signInAs("admin", "/access", server(() => ({ body: {} }), () => "member"));
    const gone = await screen.findByLabelText("Access for gone at LOC-A");
    expect([...gone.querySelectorAll("option")].map((o) => o.value)).toEqual(["none", "member"]);
    expect(screen.queryByLabelText("Access for adam at LOC-A")).not.toBeInTheDocument();
    expect(screen.getByText("operator command")).toBeInTheDocument();
  });

  it("is not reachable by other roles", async () => {
    const { calls } = await signInAs("analyst", "/access");
    expect(await screen.findByRole("heading", { level: 1, name: /overview/i })).toBeInTheDocument();      // redirected, not merely still loading
    expect(screen.queryByRole("heading", { name: "Team access" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Team access" })).not.toBeInTheDocument();
    expect(calls.some((c) => c.url.includes("/admin/"))).toBe(false);
  });
});
