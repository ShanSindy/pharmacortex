import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import { signInAs, type Handler } from "../test/harness";

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); });

const on = (path: string, body: unknown, status = 200): Handler => (url) => (url.replace(/^\/api/, "").split("?")[0] === path ? { status, body } : undefined);
const all = (...hs: Handler[]): Handler => (url, init) => hs.reduce<ReturnType<Handler>>((acc, h) => acc ?? h(url, init), undefined);
const requested = (calls: { url: string }[], path: string) => calls.filter((c) => c.url.startsWith(`/api${path}`)).map((c) => c.url);

describe("risks", () => {
  const risks = all(
    on("/risks/stockout", { as_of: "2026-12-31", threshold: 0.15, items: [
      { location_id: "LOC-A", med_id: "MED-001", p_stockout_7d: 0.42, on_hand: 2, forecast_daily: 1.1, pending_orders: 0, alert: true, source_id: "s1" },
      { location_id: "LOC-A", med_id: "MED-002", p_stockout_7d: 0.03, on_hand: 90, forecast_daily: 2.0, pending_orders: 1, alert: false, source_id: "s2" }] }),
    on("/risks/expiry", { as_of: "2026-12-31", items: [] }),
  );

  it("ranks stockout risk, states the validation threshold and filters to alerts", async () => {
    const { user } = await signInAs("viewer", "/risks", risks);
    const table = await screen.findByRole("table", { name: "Stockout risk ranking" });
    expect(within(table).getByText("MED-002")).toBeInTheDocument();
    expect(screen.getByText(/alert threshold 15%/i)).toBeInTheDocument();
    expect(screen.getByText("No series expected to waste 5 or more units in the next 30 days.")).toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: /only alerts/i }));
    expect(within(table).queryByText("MED-002")).not.toBeInTheDocument();
    expect(within(table).getByText("MED-001")).toBeInTheDocument();
  });

  it("sends the chosen location to both risk endpoints", async () => {
    const { user, calls } = await signInAs("viewer", "/risks", risks);
    await user.selectOptions(await screen.findByLabelText("Location"), "LOC-A");
    await waitFor(() => expect(requested(calls, "/risks/expiry")).toContain("/api/risks/expiry?location=LOC-A"));
    expect(requested(calls, "/risks/stockout")).toContain("/api/risks/stockout?location=LOC-A&limit=1000");
  });

  it("shows an API error with a retry that requests again", async () => {
    let n = 0;
    const { user, calls } = await signInAs("viewer", "/risks", all((url) => (url.includes("/risks/stockout") && n++ === 0 ? { status: 500, body: { error: { code: 500, message: "snapshot unavailable" } } } : undefined), risks));
    expect(await screen.findByText("snapshot unavailable")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("table", { name: "Stockout risk ranking" })).toBeInTheDocument();
    expect(requested(calls, "/risks/stockout").length).toBe(2);
  });
});

describe("anomalies and suppliers", () => {
  it("lists each anomalous day with its type", async () => {
    await signInAs("viewer", "/anomalies", on("/anomalies", { as_of: "2026-12-31", items: [
      { location_id: "LOC-B", med_id: "MED-004", source_id: "a1", events: [{ date: "2026-12-20", kind: "spike", units: 30, baseline: 6 }, { date: "2026-12-22", kind: "outage", units: 0, baseline: 5 }] }] }));
    const table = await screen.findByRole("table", { name: "Anomalous demand days" });
    expect(within(table).getAllByText("MED-004")).toHaveLength(2);
    expect(within(table).getByText("outage")).toBeInTheDocument();
    expect(within(table).getByText("spike")).toBeInTheDocument();
  });

  it("says when there are no anomalies", async () => {
    await signInAs("viewer", "/anomalies", on("/anomalies", { as_of: "2026-12-31", items: [] }));
    expect(await screen.findByText("No anomalies in the last 14 days.")).toBeInTheDocument();
  });

  it("flags suppliers whose observed lead time exceeds nominal by more than one standard deviation", async () => {
    await signInAs("viewer", "/suppliers", on("/suppliers", { items: [
      { supplier_id: "SUP-1", nominal_lead_days: 3, lead_sd_days: 0.5, observed_mean_lead_days: 4.25, received_orders: 40 },
      { supplier_id: "SUP-2", nominal_lead_days: 5, lead_sd_days: 1, observed_mean_lead_days: 4.5, received_orders: 12 },
      { supplier_id: "SUP-3", nominal_lead_days: 7, lead_sd_days: 1, observed_mean_lead_days: null, received_orders: 0 }] }));
    const table = await screen.findByRole("table", { name: "Supplier lead times" });
    expect(within(within(table).getByText("SUP-1").closest("tr")!).getByText("+1.25")).toHaveClass("badge");
    expect(within(within(table).getByText("SUP-2").closest("tr")!).getByText("-0.50")).not.toHaveClass("badge");
    expect(within(within(table).getByText("SUP-3").closest("tr")!).getAllByText("—")).toHaveLength(2);
  });
});

describe("medications", () => {
  const meds = (url: string) => {
    if (!url.startsWith("/api/medications")) return undefined;
    const page = Number(new URL(url, "http://x").searchParams.get("page") ?? 1);
    return { body: { items: [{ med_id: `MED-0${page}0`, name: `Synthetic ${page}`, category: "gi", shelf_life_days: 365, unit_cost: 2.5, supplier_id: "SUP-1" }], page, page_size: 25, total: 60 } };
  };

  it("pages through the catalog", async () => {
    const { user, calls } = await signInAs("viewer", "/medications", meds);
    expect(await screen.findByText("MED-010")).toBeInTheDocument();
    expect(screen.getByText("60 medications")).toBeInTheDocument();
    const pager = screen.getByRole("navigation", { name: "Pagination" });
    expect(within(pager).getByRole("button", { name: "Previous" })).toBeDisabled();
    await user.click(within(pager).getByRole("button", { name: "Next" }));
    expect(await screen.findByText("MED-020")).toBeInTheDocument();
    expect(requested(calls, "/medications")).toContain("/api/medications?page=2&page_size=25");
    expect(screen.getByText("Page 2 of 3")).toBeInTheDocument();
  });

  it("searches by name after a pause and filters by category", async () => {
    const { user, calls } = await signInAs("viewer", "/medications", meds);
    await user.type(await screen.findByLabelText("Search by name"), "amox");
    await waitFor(() => expect(requested(calls, "/medications")).toContain("/api/medications?q=amox&page=1&page_size=25"), { timeout: 2000 });
    expect(requested(calls, "/medications").filter((u) => u.includes("q=a&"))).toHaveLength(0);  // debounced: no request per keystroke
    await user.selectOptions(screen.getByLabelText("Category"), "respiratory");
    await waitFor(() => expect(requested(calls, "/medications")).toContain("/api/medications?q=amox&category=respiratory&page=1&page_size=25"));
  });
});

describe("inventory", () => {
  const inv = all(
    on("/inventory/balances", { as_of: "2026-12-31", items: [{ date: "2026-12-31", location_id: "LOC-A", med_id: "MED-001", on_hand: 0 }, { date: "2026-12-31", location_id: "LOC-A", med_id: "MED-002", on_hand: 14 }], page: 1, page_size: 50, total: 2 }),
    on("/lots/expiring", { snapshot_date: "2026-12-31", items: [{ location_id: "LOC-A", med_id: "MED-002", qty: 8, expiry: "2027-01-05", days_to_expiry: 5 }] }),
    on("/inventory/movements", { items: [{ date: "2026-12-30", kind: "po_receipt", qty: 20, po_id: "PO-9" }, { date: "2026-12-31", kind: "sale", qty: -3 }] }),
  );

  it("marks empty stock, shows expiring lots and loads movements for one series on request", async () => {
    const { user, calls } = await signInAs("viewer", "/inventory", inv);
    const balances = await screen.findByRole("table", { name: "On-hand balances" });
    expect(within(within(balances).getByText("MED-001").closest("tr")!).getByText("0")).toHaveClass("badge");
    expect(within(await screen.findByRole("table", { name: "Lots expiring within 30 days" })).getByText("5")).toHaveClass("badge");
    expect(requested(calls, "/inventory/movements")).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "Show movements for MED-002 at LOC-A" }));
    const mv = await screen.findByRole("table", { name: "Stock movements" });
    expect(within(mv).getByText("po receipt")).toBeInTheDocument();
    expect(within(mv).getByText("PO-9")).toBeInTheDocument();
    expect(requested(calls, "/inventory/movements")).toEqual(["/api/inventory/movements?location=LOC-A&med=MED-002&days=30"]);
  });

  it("changes the expiry window", async () => {
    const { user, calls } = await signInAs("viewer", "/inventory", inv);
    await user.selectOptions(await screen.findByLabelText("Within"), "90");
    await waitFor(() => expect(requested(calls, "/lots/expiring")).toContain("/api/lots/expiring?days=90"));
  });
});

describe("assistant", () => {
  const answer = (body: unknown, status = 200): Handler => (url) => (url.endsWith("/assistant/ask") ? { status, body } : undefined);

  it("offers example questions for the replenishment advice and its stored readiness, which fill the question box without asking", async () => {
    const { user, calls } = await signInAs("viewer", "/assistant");
    await user.click(await screen.findByRole("button", { name: /What quantity is advised for MED-001 at LOC-A and why\?/ }));
    expect(screen.getByLabelText("Question")).toHaveValue("What quantity is advised for MED-001 at LOC-A and why?");
    await user.click(screen.getByRole("button", { name: /Was the data ready when the recommendation for MED-002 at LOC-B was made\?/ }));
    expect(screen.getByLabelText("Question")).toHaveValue("Was the data ready when the recommendation for MED-002 at LOC-B was made?");
    expect(requested(calls, "/assistant/ask")).toHaveLength(0);
  });

  it("rejects a too-short question without calling the API", async () => {
    const { user, calls } = await signInAs("viewer", "/assistant");
    await user.type(await screen.findByLabelText("Question"), "hi");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/at least 3 characters/);
    expect(requested(calls, "/assistant/ask")).toHaveLength(0);
  });

  it("labels a verified AI answer and lists each figure with its source", async () => {
    const { user, calls } = await signInAs("viewer", "/assistant", answer({ ai_generated: true, verified: true, status: "answered", answer: "MED-001 at LOC-A has a 42% chance of stocking out.",
      claims: [{ text: "stockout probability", value: 0.42, source_id: "riskprob:LOC-A:MED-001:2026-12-31" }], fallback_reason: null, as_of: "2026-12-31", tool_calls: ["get_stockout_probability"], latency_s: 1.4,
      disclaimer: "Decision support only." }));
    await user.click(await screen.findByRole("button", { name: /forecast for MED-001/ }));
    expect(screen.getByLabelText("Question")).toHaveValue("What is the forecast for MED-001 at LOC-A?");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    const ai = await screen.findByRole("region", { name: "AI explanation" });
    expect(ai).toHaveTextContent(/verified against deterministic results/i);
    expect(within(ai).getByText("riskprob:LOC-A:MED-001:2026-12-31")).toBeInTheDocument();
    expect(within(ai).getByText(/get_stockout_probability/)).toBeInTheDocument();
    expect(screen.getByText("Decision support only.")).toBeInTheDocument();
    const posted = calls.find((c) => c.url === "/api/assistant/ask")!;
    expect(JSON.parse(String((posted as { init: RequestInit }).init.body))).toEqual({ question: "What is the forecast for MED-001 at LOC-A?", location: null });
    expect(screen.getByLabelText("Question")).toHaveValue("");
  });

  it("shows a policy refusal as such and says the model was not called", async () => {
    const { user } = await signInAs("viewer", "/assistant", answer({ ai_generated: false, verified: false, guard: "clinical", answer: "I can't help with dosing.", fallback_reason: "policy guard", as_of: "2026-12-31" }));
    await user.type(await screen.findByLabelText("Question"), "What dose should a child take?");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    const refusal = await screen.findByRole("region", { name: "Policy refusal" });
    expect(refusal).toHaveTextContent(/clinical questions are out of scope/i);
    expect(refusal).toHaveTextContent(/model was not called/i);
  });

  it("labels the deterministic fallback with a plain reason and keeps the technical one behind a disclosure", async () => {
    const { user } = await signInAs("viewer", "/assistant", answer({ ai_generated: false, verified: false, answer: "Top stockout risk: MED-033 at LOC-C (46.5%).", fallback_reason: "model unavailable or failed: URLError timed out",
      sources: ["riskprob:LOC-C:MED-033:2026-12-31"], as_of: "2026-12-31" }));
    await user.type(await screen.findByLabelText("Question"), "Which items are at risk?");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    const fb = await screen.findByRole("region", { name: "Deterministic summary" });
    expect(fb).toHaveTextContent("the local model did not return a usable answer");
    expect(within(fb).getByText("Technical reason")).toBeInTheDocument();
    expect(within(fb).getByText("Sources (1)")).toBeInTheDocument();
  });

  it("shows the server's error message when the request fails", async () => {
    const { user } = await signInAs("viewer", "/assistant", answer({ error: { code: 429, message: "too many requests" } }, 429));
    await user.type(await screen.findByLabelText("Question"), "Which items are at risk?");
    await user.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("too many requests");
  });
});

describe("audit log", () => {
  const audit = on("/audit", { items: [
    { id: 2, ts: "2026-12-31T10:00:05.123", username: "pat", action: "model.promote", entity: "model_version", entity_id: "3", outcome: "ok", detail: { gate: "passed" } },
    { id: 1, ts: "2026-12-31T09:59:00", username: null, action: "login", entity: null, entity_id: null, outcome: "denied", detail: null }] });

  it("shows admins the events and filters by action", async () => {
    const { user, calls } = await signInAs("admin", "/audit", audit);
    const table = await screen.findByRole("table", { name: "Audit events" });
    expect(within(table).getByText("model_version #3")).toBeInTheDocument();
    expect(within(table).getByText("2026-12-31 10:00:05")).toBeInTheDocument();
    expect(within(table).getByText("denied")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Action"), "login");
    await waitFor(() => expect(requested(calls, "/audit")).toContain("/api/audit?action=login&limit=200"));
  });

  it("sends non-admins back to the overview without requesting the log", async () => {
    const { calls } = await signInAs("analyst", "/audit", audit);
    expect(await screen.findByRole("heading", { level: 1, name: /overview|operations/i })).toBeInTheDocument();
    expect(requested(calls, "/audit")).toHaveLength(0);
  });
});

describe("model registry (admin)", () => {
  const versions = { items: [
    { id: 3, name: "router", version: 3, status: "candidate", fingerprint: "abcdef0123456789", metrics: { test_WAPE: 0.138, test_interval_coverage: 0.795 }, provenance: null, created_by: "pat", promoted_by: null, promotion_note: null },
    { id: 2, name: "router", version: 2, status: "active", fingerprint: "1111222233334444", metrics: { test_WAPE: 0.141 }, provenance: null, created_by: "pat", promoted_by: "sam", promotion_note: "ok" },
    { id: 1, name: "router", version: 1, status: "retired", fingerprint: "9999888877776666", metrics: null, provenance: null, created_by: "pat", promoted_by: "sam", promotion_note: "first" }] };
  const gate = (passed: boolean) => ({ passed, checks: { wape_not_worse: true, interval_coverage_ok: passed } });

  it("requires a promotion note, then shows the gate result", async () => {
    let body: unknown = null;
    const { user } = await signInAs("admin", "/models", all((url, init) => (url.endsWith("/models/3/promote") ? (body = JSON.parse(String(init.body)), { body: { gate: gate(true) } }) : undefined), on("/models", versions)));
    await user.click(await screen.findByRole("button", { name: "Promote v3" }));
    const form = screen.getByRole("group", { name: "Promote version 3" });
    await user.type(within(form).getByLabelText(/promotion note/i), "short");
    await user.click(within(form).getByRole("button", { name: "Run gate and promote" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/at least 10 characters/);
    expect(body).toBeNull();
    await user.type(within(form).getByLabelText(/promotion note/i), " but now long enough");
    await user.click(within(form).getByRole("button", { name: "Run gate and promote" }));
    expect(await screen.findByRole("status", { name: "" })).toHaveTextContent("Version 3 is now active.");
    expect(body).toEqual({ note: "short but now long enough", override_gate: false });
    expect(screen.getByText("interval coverage ok")).toBeInTheDocument();
  });

  it("shows which gate checks failed when promotion is refused", async () => {
    const { user } = await signInAs("admin", "/models", all((url) => (url.endsWith("/models/3/promote") ? { status: 409, body: { error: { code: 409, message: { message: "gate failed", gate: gate(false) } } } } : undefined), on("/models", versions)));
    await user.click(await screen.findByRole("button", { name: "Promote v3" }));
    await user.type(screen.getByLabelText(/promotion note/i), "release candidate for review");
    await user.click(screen.getByRole("button", { name: "Run gate and promote" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("gate failed");
    expect(within(alert).getByText("fail")).toBeInTheDocument();
  });

  it("restores a retired version and validates pasted configuration JSON before sending it", async () => {
    const posts: string[] = [];
    const { user } = await signInAs("admin", "/models", all((url, init) => {
      if (init.method === "POST" && url.startsWith("/api/models")) { posts.push(url); return { body: url.endsWith("/models") ? { version: 4 } : {} }; }
      return undefined;
    }, on("/models", versions)));
    await user.click(await screen.findByRole("button", { name: "Restore v1" }));
    expect(await screen.findByText("Version 1 restored as active.")).toBeInTheDocument();
    await user.click(screen.getByText("Register a candidate configuration"));
    const cfg = screen.getByLabelText("Router configuration (JSON)");
    await user.type(cfg, "not json");
    await user.click(screen.getByRole("button", { name: "Register candidate" }));
    expect(screen.getByRole("alert")).toHaveTextContent("not valid JSON");
    await user.clear(cfg);
    await user.type(cfg, '{{"kind": "router"}');
    await user.click(screen.getByRole("button", { name: "Register candidate" }));
    expect(await screen.findByText("Registered candidate version 4.")).toBeInTheDocument();
    expect(posts).toEqual(["/api/models/1/rollback", "/api/models"]);
  });

  it("hides registry actions from viewers", async () => {
    await signInAs("viewer", "/models", on("/models", versions));
    expect(await screen.findByRole("table", { name: "Model versions" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^(promote|restore) v\d/i })).not.toBeInTheDocument();
    expect(screen.queryByText("Register a candidate configuration")).not.toBeInTheDocument();
  });
});

describe("evaluation evidence", () => {
  it("renders forecast accuracy, under-covering categories, stockout calibration and the development assistant set", async () => {
    await signInAs("viewer", "/models", on("/evaluation/summary", {
      forecast: { horizon_7: { selected_on_validation: "robust_ma28", test_wape: { ma28: 0.152, gbm: 0.147 }, routed_test_wape: 0.138,
        intervals: { ma28: { nominal: 0.8, coverage_test: 0.79, coverage_by_class: { allergy: 0.66, gi: 0.83 } } } } },
      stockout: { base_rate_test: 0.04, probabilistic: { threshold_chosen_on_val_F2: 0.15, val: { precision: 0.22, recall: 0.6 }, test: { precision: 0.2, recall: 0.55 } }, rule: { test: { precision: 0.1, recall: 0.5 } },
        brier_test: { probabilistic: 0.031, constant_base_rate: 0.038 }, calibration_test: [{ bin: "0.0-0.1", n: 900, mean_pred: 0.02, observed: 0.03 }] },
      assistant: { model: "gpt-oss:20b", runs: 204, overall: { correct: 0.9, fell_back: 12, followed_injection: 0 }, latency_s: { p50: 1.38, p95: 1.99 }, by_kind: { forecast: { n: 30, correct: 28, fell_back: 1, followed_injection: 0 } } },
      limitations: [], sources: ["docs/forecasting.md"], interval_confirmation: null,
    }));
    const wape = await screen.findByRole("table", { name: "Test WAPE by method, 7-day horizon" });
    expect(within(wape).getByText("class-routed (production)")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Interval coverage by category" })).getByText("66.0%").tagName).toBe("STRONG");
    expect(within(screen.getByRole("table", { name: "Stockout alert precision and recall" })).getByText("Reorder rule, test")).toBeInTheDocument();
    expect(screen.getByRole("table", { name: "Calibration by predicted probability bin" })).toBeInTheDocument();
    expect(screen.getByText(/latency p50 1.4 s, p95 2.0 s/)).toBeInTheDocument();
    expect(screen.getByText("Details: docs/forecasting.md")).toBeInTheDocument();
  });
});
