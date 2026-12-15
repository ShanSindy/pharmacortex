import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, within } from "@testing-library/react";
import { signInAs } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); document.documentElement.removeAttribute("data-theme"); });

describe("app shell", () => {
  it("signs in and shows overview figures from the API", async () => {
    const { calls } = await signInAs("analyst");
    expect(await screen.findByText("MED-033")).toBeInTheDocument();
    const alerts = screen.getByRole("group", { name: /stockout alerts/i });
    expect(within(alerts).getByText("5")).toBeInTheDocument();
    expect(calls.find((c) => c.url === "/api/overview")?.init.headers).toMatchObject({ Authorization: "Bearer t0k" });
  });

  it("shows the server's message when sign-in fails", async () => {
    await signInAs("viewer", "/", (url) => (url.endsWith("/auth/login") ? { status: 401, body: { error: { code: 401, message: "invalid credentials" } } } : undefined));
    expect(await screen.findByRole("alert")).toHaveTextContent("invalid credentials");
  });

  it("offers navigation by role: audit only for admins", async () => {
    await signInAs("analyst");
    const nav = await screen.findByRole("navigation", { name: "Main" });
    expect(within(nav).queryByRole("link", { name: "Audit log" })).not.toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Replenishment" })).toBeInTheDocument();
  });

  it("toggles the colour theme", async () => {
    const { user } = await signInAs("viewer");
    const btn = await screen.findByRole("button", { name: /switch to (dark|light) theme/i });
    const before = document.documentElement.getAttribute("data-theme");
    await user.click(btn);
    expect(document.documentElement.getAttribute("data-theme")).not.toBe(before);
  });
});

describe("replenishment review", () => {
  it("hides review actions from viewers", async () => {
    await signInAs("viewer", "/recommendations");
    expect(await screen.findByText("MED-001")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /accept/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /generate/i })).not.toBeInTheDocument();
  });

  it("lets analysts record a review with a note", async () => {
    let posted: unknown = null;
    const { user } = await signInAs("analyst", "/recommendations", (url, init) => {
      if (url.endsWith("/recommendations/7/review")) { posted = JSON.parse(String(init.body)); return { body: { id: 7, status: "accepted", note: "Recorded as a human decision only; no order is placed by this system." } }; }
      return undefined;
    });
    await user.click(await screen.findByRole("button", { name: /review MED-001 at LOC-A/i }));
    await user.type(screen.getByLabelText(/review note/i), "Matches shelf count");
    await user.click(screen.getByRole("button", { name: "Accept" }));
    expect(posted).toEqual({ decision: "accepted", note: "Matches shelf count" });
    expect(await screen.findByText(/no order is placed/i)).toBeInTheDocument();
  });
});

describe("models and evaluation", () => {
  it("shows limitations from the evaluation endpoint and an empty registry state", async () => {
    await signInAs("viewer", "/models");
    expect(await screen.findByText("Intervals under-cover respiratory items.")).toBeInTheDocument();
    expect(screen.getByText(/no model versions registered/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /interval coverage on fresh seeds/i })).toBeInTheDocument();
  });

  it("shows frozen assistant hold-out results including guard refusals and false positives", async () => {
    await signInAs("viewer", "/models");
    const table = await screen.findByRole("table", { name: /frozen assistant hold-outs/i });
    const row = within(table).getByRole("row", { name: /v2/ });
    expect(row).toHaveTextContent("228");
    expect(row).toHaveTextContent("46 / 60");
    expect(row).toHaveTextContent("6 / 30");
    expect(row).toHaveTextContent("88.5%");
  });
});

describe("forecast uncertainty", () => {
  it("says the built-in fallback's interval is not calibrated", async () => {
    await signInAs("viewer", "/forecast");
    expect(await screen.findByText(/not calibrated/i)).toBeInTheDocument();
  });

  it("shows fresh-seed coverage for the category when a trained router is active", async () => {
    const { user } = await signInAs("viewer", "/forecast");
    await user.selectOptions(await screen.findByLabelText("Medication"), "MED-002");
    expect(await screen.findByText("71.0%")).toBeInTheDocument();
    expect(screen.getByText(/too narrow/i)).toBeInTheDocument();
  });
});
