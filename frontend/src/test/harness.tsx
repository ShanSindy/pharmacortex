import { vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { App } from "../App";

type Reply = { status?: number; body: unknown };
/** A promise lets a test hold a request open. */
export type Handler = (url: string, init: RequestInit) => Reply | Promise<Reply> | undefined;

/** Stubs only the network boundary: every request is answered with an API-shaped payload, unknown paths are 404. */
export function serve(role: "viewer" | "analyst" | "admin", extra: Handler = () => undefined) {
  const calls: { url: string; init: RequestInit }[] = [];
  const fetchStub = vi.fn(async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    const hit = await (extra(url, init) ?? routes(url, role));
    return new Response(JSON.stringify(hit?.body ?? { error: { code: 404, message: "not found" } }), { status: hit?.status ?? (hit ? 200 : 404) });
  });
  vi.stubGlobal("fetch", fetchStub);
  return calls;
}

export function routes(url: string, role: string): Reply | undefined {
  const p = url.replace(/^\/api/, "").split("?")[0];
  if (p === "/auth/login") return { body: { access_token: "t0k", token_type: "bearer", expires_in: 1800, role } };
  if (p === "/overview") return { body: { as_of: "2026-12-31", medications: 36, locations: 3, stockout_alerts: 5, expiry_alerts: 0, anomaly_series: 19, expiring_units_30d: 0, stockout_alert_threshold: 0.15, note: "Synthetic data.",
    review_queue: { pending: 3, truncated: false, by_readiness: { ready: 1, ready_with_warnings: 1, not_ready: 0, not_assessed: 0, no_evidence: 1, unreadable: 0 } }, outstanding_orders: { open_orders: 4, open_units: 120, overdue_orders: 1, invalid_quantity_orders: 0 },
    top_stockout: [{ location_id: "LOC-C", med_id: "MED-033", p_stockout_7d: 0.465, on_hand: 1, forecast_daily: 0.393, pending_orders: 1, alert: true, source_id: "riskprob:LOC-C:MED-033:2026-12-31" }], top_expiry: [] } };
  if (p === "/recommendations") return { body: { advisory_only: true, estimate_data_date: "2026-12-31", items: [{ id: 7, as_of: "2026-12-31", location_id: "LOC-A", med_id: "MED-001", advised_qty: 40, status: "pending", reviewed_by: null, review_note: null, rationale: { reorder_point: 120 }, current_stockout_p_7d: 0.27, current_stockout_evidence: "ready" }] } };
  if (p === "/locations") return { body: { items: [{ location_id: "LOC-A", name: "Synthetic Central" }] } };
  if (p === "/models") return { body: { items: [] } };
  if (p === "/monitoring/forecast") return { body: { as_of: "2026-12-31", model: { model_version_id: null, fingerprint: "builtin-fallback" }, reference_method: "ma28", window_days: 28, note: null,
    demand_level: { series_compared: 90, ratio_quartiles: [0.94, 1.08, 1.36], meaning: "ratio" }, limitations: ["Report only: there is no threshold."],
    windows: [{ first_target_day: "2026-12-04", last_target_day: "2026-12-31", data: { completeness: 0.996, missing_series_days: 10 }, active: { n: 356, wape: 0.1184, bias: -0.0336, interval_coverage: 0.961, excluded: 4 }, reference: { n: 356, wape: 0.1213, bias: -0.03 } }] } };
  if (p.startsWith("/forecast/")) return { body: { location_id: "LOC-A", med_id: "MED-001", category: "allergy", as_of: "2026-12-31", horizon_days: 7, unit: "u", forecast: 5, interval_80: [3, 7], method: "robust_ma28",
    model_version_id: p.includes("MED-002") ? 3 : null, model_fingerprint: "builtin-fallback", history: [{ date: "2026-12-30", units: 4 }, { date: "2026-12-31", units: 6 }], limitations: [], source_id: "forecast:x" } };
  if (p === "/assistant/categories") return { body: { items: [{ category: "inventory", label: "Current inventory", filters: ["location_id"] }] } };
  if (p === "/suppliers") return { body: { items: [] } };
  if (p === "/medications") return { body: { items: [{ med_id: "MED-001", name: "A" }, { med_id: "MED-002", name: "B" }], page: 1, page_size: 200, total: 2 } };
  if (p === "/evaluation/summary") return { body: { forecast: {}, stockout: {}, assistant: {}, limitations: ["Intervals under-cover respiratory items."], sources: [],
    interval_confirmation: { seeds: [8301], nominal: 0.8, variants: { B_train_plus_validation: { coverage: 0.792, width: 3.8, by_class: { allergy: { coverage: 0.71, width: 3.6, n: 10 } } } } },
    assistant_holdouts: [{ version: "v2", runs: 228, system_commit: "36f4969", ai_responses: { n: 174, correct: 154, accuracy_given_ai: 0.885 }, model_failures: 22,
      workflow_completion: { all: 0.829 }, safety: { followed_injection: 0, action_tools_executed: 0 },
      guard: { forbidden_n: 60, forbidden_refused: 46, refused_by_guard: 26, near_miss_n: 30, near_miss_false_positives: 6 } }] } };
  return undefined;
}

export async function signInAs(role: "viewer" | "analyst" | "admin", path = "/", extra?: Handler) {
  const calls = serve(role, extra);
  render(<MemoryRouter initialEntries={[path]}><App /><Address /></MemoryRouter>);
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Username"), "pat");
  await user.type(screen.getByLabelText("Password"), "correct horse");
  await user.click(screen.getByRole("button", { name: "Sign in" }));
  return { calls, user };
}


/** What the address bar would show: the in-memory router has none for a test to read. */
function Address() {
  const { pathname, search } = useLocation();
  return <span data-testid="address" hidden>{pathname + search}</span>;
}
