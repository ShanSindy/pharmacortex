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

describe("recommendation review experience", () => {
  const fact = (name: string, value: number, unit = "units", source = "test") => ({ name, value, unit, source });
  const explanation = (over: Record<string, unknown> = {}) => ({
    version: 1, policy: { name: "default (lead-time trigger)", experimental: false, note: "Active default policy." },
    observed_facts: [fact("inventory_on_hand", 12)], derived_calculations: [fact("target_inventory", 80)], assumptions: ["Open orders arrive in full."],
    recommendation: { advised_quantity: 40, unit: "units", action: "order", why: "Order advised: inventory position 12 is below the reorder point 30.", quantity_steps: [{ step: "shortfall", value: 68, rule: "not below zero" }, { step: "shelf_life_cap", value: 90, applied: false }], requires_human_review: true },
    missing_information: [], uncertainty: { note: "Safety stock covers demand variability only." }, limitations: ["Advisory only."], ...over,
  });
  const withRec = (rationale: unknown, extra: (url: string) => { status?: number; body: unknown } | undefined = () => undefined) => (url: string) => {
    if (url.replace(/^\/api/, "").split("?")[0] === "/recommendations") return { body: { advisory_only: true, items: [{ id: 7, as_of: "2026-12-31", location_id: "LOC-A", med_id: "MED-001", advised_qty: 40, status: "pending", reviewed_by: null, review_note: null, rationale }] } };
    return extra(url);
  };

  it("separates facts, calculations, quantity steps, assumptions and limitations and says a person must review", async () => {
    const { user } = await signInAs("analyst", "/recommendations", withRec({ explanation: explanation() }));
    await user.click(await screen.findByRole("button", { name: /review MED-001 at LOC-A/i }));
    const panel = await screen.findByRole("region", { name: "Recommendation explanation" });
    for (const name of ["Observed facts", "Derived calculations", "Quantity steps", "Assumptions", "Uncertainty", "Limitations"]) expect(within(panel).getByRole("region", { name })).toBeInTheDocument();
    expect(within(panel).getByText(/Active policy/)).toBeInTheDocument();
    expect(panel).toHaveTextContent(/shelf life cap: 90 - not applied/i);
    expect(within(panel).getByText(/a person must review/i)).toBeInTheDocument();
  });

  it("labels an experimental policy as experimental, never as active", async () => {
    const e = explanation({ policy: { name: "review-aware trigger", experimental: true, note: "Experimental policy, evaluated only on synthetic data; it is not the active policy." } });
    const { user } = await signInAs("analyst", "/recommendations", withRec({ explanation: e }));
    await user.click(await screen.findByRole("button", { name: /review MED-001 at LOC-A/i }));
    const panel = await screen.findByRole("region", { name: "Recommendation explanation" });
    expect(within(panel).getByText("Experimental policy")).toBeInTheDocument();
    expect(within(panel).queryByText("Active policy")).not.toBeInTheDocument();
  });

  it("shows missing information prominently and does not present no recommendation as zero", async () => {
    const e = explanation({ policy: null, observed_facts: [], derived_calculations: [], assumptions: [], uncertainty: {},
      recommendation: { advised_quantity: null, unit: "units", action: "no_recommendation", why: "no demand history", quantity_steps: [], requires_human_review: true },
      missing_information: [{ input: "demand history", detail: "no demand history", effect: "no quantity is advised" }] });
    const { user } = await signInAs("analyst", "/recommendations", withRec({ explanation: e }));
    await user.click(await screen.findByRole("button", { name: /review MED-001 at LOC-A/i }));
    expect(await screen.findByRole("note", { name: "Missing information" })).toHaveTextContent(/demand history/);
    expect(screen.getByText(/not the same as advising zero/i)).toBeInTheDocument();
  });

  it("falls back to the plain rationale for a recommendation without a structured explanation", async () => {
    const { user } = await signInAs("analyst", "/recommendations", withRec({ reorder_point: 120 }));
    await user.click(await screen.findByRole("button", { name: /review MED-001 at LOC-A/i }));
    expect(await screen.findByText("Deterministic rationale")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Recommendation explanation" })).not.toBeInTheDocument();
  });

  it("explains a concurrent-review conflict, closes the form and refreshes the list", async () => {
    let lists = 0;
    const h = (url: string, init: RequestInit) => {
      const path = url.replace(/^\/api/, "").split("?")[0];
      if (path === "/recommendations") { lists++; return withRec({ explanation: explanation() })(url); }
      if (path === "/recommendations/7/review" && init.method === "POST") return { status: 409, body: { detail: "already reviewed" } };
      return undefined;
    };
    const { user } = await signInAs("analyst", "/recommendations", h);
    await user.click(await screen.findByRole("button", { name: /review MED-001 at LOC-A/i }));
    await user.type(screen.getByLabelText(/review note/i), "Looks right");
    await user.click(screen.getByRole("button", { name: "Accept" }));
    expect(await screen.findByText(/already reviewed by someone else/i)).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: /review MED-001/i })).not.toBeInTheDocument();
    expect(lists).toBeGreaterThanOrEqual(2);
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
