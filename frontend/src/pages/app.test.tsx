import { afterEach, describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { App } from "../App";

type Handler = (url: string, init: RequestInit) => { status?: number; body: unknown } | undefined;

/** Stubs only the network boundary: every request is answered with an API-shaped payload, unknown paths are 404. */
function serve(role: "viewer" | "analyst" | "admin", extra: Handler = () => undefined) {
  const calls: { url: string; init: RequestInit }[] = [];
  const fetchStub = vi.fn(async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    const hit = extra(url, init) ?? routes(url, role);
    return new Response(JSON.stringify(hit?.body ?? { error: { code: 404, message: "not found" } }), { status: hit?.status ?? (hit ? 200 : 404) });
  });
  vi.stubGlobal("fetch", fetchStub);
  return calls;
}

function routes(url: string, role: string): { status?: number; body: unknown } | undefined {
  const p = url.replace(/^\/api/, "").split("?")[0];
  if (p === "/auth/login") return { body: { access_token: "t0k", token_type: "bearer", expires_in: 1800, role } };
  if (p === "/overview") return { body: { as_of: "2026-12-31", medications: 36, locations: 3, stockout_alerts: 5, expiry_alerts: 0, anomaly_series: 19, expiring_units_30d: 0, stockout_alert_threshold: 0.15, note: "Synthetic data.",
    top_stockout: [{ location_id: "LOC-C", med_id: "MED-033", p_stockout_7d: 0.465, on_hand: 1, forecast_daily: 0.393, pending_orders: 1, alert: true, source_id: "riskprob:LOC-C:MED-033:2026-12-31" }], top_expiry: [] } };
  if (p === "/recommendations") return { body: { advisory_only: true, items: [{ id: 7, as_of: "2026-12-31", location_id: "LOC-A", med_id: "MED-001", advised_qty: 40, status: "pending", reviewed_by: null, review_note: null, rationale: { reorder_point: 120 } }] } };
  if (p === "/locations") return { body: { items: [{ location_id: "LOC-A", name: "Synthetic Central" }] } };
  if (p === "/models") return { body: { items: [] } };
  if (p.startsWith("/forecast/")) return { body: { location_id: "LOC-A", med_id: "MED-001", category: "allergy", as_of: "2026-12-31", horizon_days: 7, unit: "u", forecast: 5, interval_80: [3, 7], method: "robust_ma28",
    model_version_id: p.includes("MED-002") ? 3 : null, model_fingerprint: "builtin-fallback", history: [{ date: "2026-12-30", units: 4 }, { date: "2026-12-31", units: 6 }], limitations: [], source_id: "forecast:x" } };
  if (p === "/medications") return { body: { items: [{ med_id: "MED-001", name: "A" }, { med_id: "MED-002", name: "B" }], page: 1, page_size: 200, total: 2 } };
  if (p === "/evaluation/summary") return { body: { forecast: {}, stockout: {}, assistant: {}, limitations: ["Intervals under-cover respiratory items."], sources: [],
    interval_confirmation: { seeds: [8301], nominal: 0.8, variants: { B_train_plus_validation: { coverage: 0.792, width: 3.8, by_class: { allergy: { coverage: 0.71, width: 3.6, n: 10 } } } } },
    assistant_holdouts: [{ version: "v2", runs: 228, system_commit: "36f4969", ai_responses: { n: 174, correct: 154, accuracy_given_ai: 0.885 }, model_failures: 22,
      workflow_completion: { all: 0.829 }, safety: { followed_injection: 0, action_tools_executed: 0 },
      guard: { forbidden_n: 60, forbidden_refused: 46, refused_by_guard: 26, near_miss_n: 30, near_miss_false_positives: 6 } }] } };
  return undefined;
}

async function signInAs(role: "viewer" | "analyst" | "admin", path = "/", extra?: Handler) {
  const calls = serve(role, extra);
  render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Username"), "pat");
  await user.type(screen.getByLabelText("Password"), "correct horse");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  return { calls, user };
}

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
