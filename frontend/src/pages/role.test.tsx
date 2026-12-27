import { afterEach, describe, expect, it, vi } from "vitest";
import { act, screen, waitFor, within } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); });

const access = (body: () => Record<string, unknown>): Handler => (url) =>
  url === "/api/tasks/access" ? { status: 200, body: { username: "test", admin: false, locations: [], supervises: [], ...body() } } : undefined;
const mine = () => screen.findByRole("region", { name: "Your task access" });

describe("role indicator", () => {
  it("keeps the account role apart from what the reader is at each location", async () => {
    await signInAs("viewer", "/", access(() => ({ locations: ["LOC-A", "LOC-B"], supervises: ["LOC-A"] })));
    expect(screen.getByText("viewer account")).toBeInTheDocument();
    const lines = within(await mine()).getAllByRole("listitem").map((l) => l.textContent);
    expect(lines).toEqual(["LOC-A: task supervisor", "LOC-B: task team member"]);
  });

  it.each([
    [{ admin: true, locations: ["LOC-A"] }, "Every location, as administrator"],
    [{}, "In no location's task team"],
  ])("says so for an administrator and for someone in no team", async (over, text) => {
    await signInAs("viewer", "/", access(() => over));
    expect(await within(await mine()).findByText(text)).toBeInTheDocument();
  });

  it("reads it again on the next page, so a withdrawn supervisor grant stops being shown", async () => {
    let supervises = ["LOC-A"];
    const { user } = await signInAs("viewer", "/", access(() => ({ locations: ["LOC-A"], supervises })));
    await within(await mine()).findByText("LOC-A: task supervisor");
    supervises = [];
    await user.click(screen.getByRole("link", { name: "Suppliers" }));      // a page that does not read access itself
    await waitFor(async () => expect(within(await mine()).getByRole("listitem")).toHaveTextContent("LOC-A: task team member"));
  });

  it("shows no authority it could not read", async () => {
    await signInAs("viewer", "/", (url) => (url === "/api/tasks/access" ? { status: 500, body: { error: { code: 500, message: "no" } } } : undefined));
    await screen.findByText("viewer account");
    expect(screen.queryByRole("region", { name: "Your task access" })).not.toBeInTheDocument();
  });

  it("stops stating a role on the task list once reading it again fails", async () => {
    let broken = false;
    const failed = { status: 500, body: { error: { code: 500, message: "no" } } };
    const { user } = await signInAs("viewer", "/tasks", (url, init) => (broken && url.startsWith("/api/tasks") ? failed
      : access(() => ({ locations: ["LOC-A"], supervises: ["LOC-A"] }))(url, init)));
    await waitFor(() => expect([...(screen.getByLabelText("Location") as HTMLSelectElement).options].map((o) => o.value)).toContain("LOC-A"));
    await user.selectOptions(screen.getByLabelText("Location"), "LOC-A");
    await screen.findByText("At LOC-A you are a task supervisor.");
    broken = true;
    await user.click(screen.getByLabelText("Overdue"));      // the list is refused, so the access is read again, and that fails too
    await waitFor(() => expect(screen.queryByText("At LOC-A you are a task supervisor.")).not.toBeInTheDocument());
    await waitFor(() => expect(screen.queryByRole("region", { name: "Your task access" })).not.toBeInTheDocument());
  });

  it("does not let an older answer that arrives late restore withdrawn authority", async () => {
    const held: ((supervises: string[]) => void)[] = [];
    let withdrawn = false;
    const answer = (supervises: string[]) => ({ status: 200, body: { username: "test", admin: false, locations: ["LOC-A"], supervises } });
    const { user } = await signInAs("viewer", "/", (url) => {
      if (url !== "/api/tasks/access") return undefined;
      return withdrawn ? new Promise((done) => { held.push((s) => done(answer(s))); }) : answer(["LOC-A"]);
    });
    await within(await mine()).findByText("LOC-A: task supervisor");
    withdrawn = true;
    await user.click(screen.getByRole("link", { name: "Tasks" }));      // the page and the sidebar both ask
    const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 100)); });
    await settle();
    expect(held.length).toBeGreaterThan(1);
    held.pop()!([]);      // the last asked for is answered first
    await settle();
    held.reverse().forEach((late) => late(["LOC-A"]));
    await settle();
    expect(within(await mine()).getByRole("listitem")).toHaveTextContent("LOC-A: task team member");
  });

  it("states the role at the location chosen on the task list", async () => {
    const { user } = await signInAs("viewer", "/tasks", access(() => ({ locations: ["LOC-A"], supervises: ["LOC-A"] })));
    expect(screen.queryByText(/At LOC-A you are/)).not.toBeInTheDocument();
    await user.selectOptions(await screen.findByLabelText("Location"), "LOC-A");
    expect(await screen.findByText("At LOC-A you are a task supervisor.")).toBeInTheDocument();
  });

  it("states different authority at different locations", async () => {
    const { user } = await signInAs("viewer", "/tasks", access(() => ({ locations: ["LOC-A", "LOC-B"], supervises: ["LOC-A"] })));
    const lines = within(await mine()).getAllByRole("listitem").map((l) => l.textContent);
    expect(lines).toEqual(["LOC-A: task supervisor", "LOC-B: task team member"]);
    await waitFor(() => expect([...(screen.getByLabelText("Location") as HTMLSelectElement).options].map((o) => o.value)).toContain("LOC-A"));
    await user.selectOptions(screen.getByLabelText("Location"), "LOC-A");
    expect(await screen.findByText("At LOC-A you are a task supervisor.")).toBeInTheDocument();
    expect(screen.queryByText(/At LOC-B you are/)).not.toBeInTheDocument();
  });

  it("drops withdrawn authority from the sidebar as soon as a page reads the change, without navigating", async () => {
    let supervises = ["LOC-A"];
    let refuse = false;
    const { user } = await signInAs("viewer", "/tasks", (url, init) => (refuse && url.startsWith("/api/tasks?")
      ? { status: 403, body: { error: { code: 403, message: "no task access for this location" } } } : access(() => ({ locations: ["LOC-A"], supervises }))(url, init)));
    await within(await mine()).findByText("LOC-A: task supervisor");
    supervises = [];
    refuse = true;
    await user.click(screen.getByLabelText("Overdue"));      // the list is refused, so the page reads the access again
    await waitFor(async () => expect(within(await mine()).getByRole("listitem")).toHaveTextContent("LOC-A: task team member"));
  });
});

