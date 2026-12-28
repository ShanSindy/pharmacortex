import { afterEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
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

  it("groups the navigation by kind of work, each group named, and leaves out a group with nothing in it for the role", async () => {
    await signInAs("viewer");
    const nav = await screen.findByRole("navigation", { name: "Main" });
    const links = (group: string) => within(within(nav).getByRole("list", { name: group })).getAllByRole("link").map((a) => a.textContent);
    expect(links("Shift")).toEqual(["Overview", "Daily huddle", "Tasks"]);
    expect(links("Stock")).toEqual(["Inventory & lots", "Medications", "Suppliers"]);
    expect(links("Planning")).toEqual(["Risks", "Replenishment", "Demand & forecast", "Anomalies"]);
    expect(links("Analysis")).toEqual(["Assistant", "Models & evaluation"]);
    expect(within(nav).queryByRole("list", { name: "Administration" })).not.toBeInTheDocument();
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

  it("shows today's stockout estimate for pending items, labelled as an estimate with its data date", async () => {
    await signInAs("viewer", "/recommendations");
    expect(await screen.findByRole("columnheader", { name: /stockout risk estimate \(7 days\)/i })).toBeInTheDocument();
    expect(screen.getByRole("row", { name: /MED-001/ })).toHaveTextContent("27%");
    expect(screen.getByText(/estimate from data up to 2026-12-31, not an observed fact/i)).toBeInTheDocument();
  });

  it.each([
    [0, "ready", "<1%"], [1, "ready", ">99%"], [null, "no_recent_demand", "no recent demand"],
  ])("never presents an estimate of %s as certainty or as a figure it is not", async (p, evidence, shown) => {
    await signInAs("viewer", "/recommendations", (url) => url.replace(/^\/api/, "").split("?")[0] === "/recommendations"
      ? { body: { advisory_only: true, items: [{ id: 7, as_of: "2026-12-31", location_id: "LOC-A", med_id: "MED-001", advised_qty: 40, status: "pending", rationale: null, current_stockout_p_7d: p, current_stockout_evidence: evidence }] } }
      : undefined);
    expect(await screen.findByRole("row", { name: /MED-001/ })).toHaveTextContent(shown);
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
  const withRec = (rationale: unknown, readiness: unknown = undefined, extra: (url: string) => { status?: number; body: unknown } | undefined = () => undefined) => (url: string) => {
    if (url.replace(/^\/api/, "").split("?")[0] === "/recommendations") return { body: { advisory_only: true, items: [{ id: 7, as_of: "2026-12-31", location_id: "LOC-A", med_id: "MED-001", advised_qty: 40, status: "pending", reviewed_by: null, review_note: null, rationale, ...(readiness === undefined ? {} : { readiness }) }] } };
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

describe("recommendation readiness evidence", () => {
  const check = (name: string, status: string, detail = "observed", effect = "supported") => ({ check: name, status, detail, effect });
  const assessed = (state: string, checks: unknown[]) => ({ status: "assessed", schema_version: 1, state, assessed_at: "2026-12-31T08:00:00+00:00", as_of: "2026-12-31", checks, assumptions: ["Limits are configurable assumptions."], report_only: true, requires_human_review: true });
  const list = (readiness: unknown) => (url: string) => url.replace(/^\/api/, "").split("?")[0] === "/recommendations"
    ? { body: { advisory_only: true, items: [{ id: 7, as_of: "2026-12-31", location_id: "LOC-A", med_id: "MED-001", advised_qty: 40, status: "pending", reviewed_by: null, review_note: null, rationale: {}, ...(readiness === undefined ? {} : { readiness }) }] } } : undefined;
  const open = async (readiness: unknown) => {
    const { user } = await signInAs("analyst", "/recommendations", list(readiness));
    return { user, row: await screen.findByRole("row", { name: /MED-001/ }), btn: await screen.findByRole("button", { name: /review MED-001 at LOC-A/i }) };
  };

  it("shows a ready recommendation with its checks as text, not only colour", async () => {
    const { user, row, btn } = await open(assessed("ready", [check("inventory_observation", "ok"), check("demand_history", "ok")]));
    expect(row).toHaveTextContent("Ready");
    await user.click(btn);
    const panel = await screen.findByRole("region", { name: "Data readiness" });
    expect(within(panel).getByRole("table", { name: "Readiness checks" })).toHaveTextContent(/inventory observation.*OK/i);
    expect(within(panel).queryByRole("note", { name: /may be unreliable/i })).not.toBeInTheDocument();
    expect(panel).toHaveTextContent(/not a clinical finding/i);
  });

  it("explains why a recommendation with limitations may be unreliable", async () => {
    const { user, row, btn } = await open(assessed("ready_with_warnings", [check("inventory_observation", "ok"), check("demand_history", "warning", "9 observed demand days in the last 28", "the demand level rests on little data")]));
    expect(row).toHaveTextContent("Ready with limitations");
    await user.click(btn);
    const note = await screen.findByRole("note", { name: /may be unreliable/i });
    expect(note).toHaveTextContent(/demand history \(warning\).*9 observed demand days.*little data/i);
  });

  it("marks a not-ready recommendation as such and keeps it reviewable", async () => {
    const { user, row, btn } = await open(assessed("not_ready", [check("inventory_observation", "blocking", "no inventory observation", "inventory position is unknown")]));
    expect(row).toHaveTextContent("Not ready");
    await user.click(btn);
    expect(await screen.findByRole("note", { name: /may be unreliable/i })).toHaveTextContent(/blocking/i);
    expect(screen.getByRole("button", { name: "Accept" })).toBeEnabled();
  });

  it("says plainly when readiness was not assessed", async () => {
    const { user, row, btn } = await open({ status: "not_assessed", reason: "the readiness assessment failed (RuntimeError)" });
    expect(row).toHaveTextContent("Not assessed");
    await user.click(btn);
    expect(await screen.findByText(/could not be assessed.*not a statement that the data are ready/i)).toBeInTheDocument();
  });

  it.each([
    ["a historical recommendation", { status: "no_evidence", detail: "This recommendation was created before readiness evidence was stored." }, /No readiness evidence/, /created before readiness evidence was stored/],
    ["an unreadable snapshot", { status: "malformed", detail: "The stored readiness evidence could not be read." }, /Readiness unreadable/, /could not be read/],
    ["an unsupported version", { status: "unsupported_version", detail: "The stored readiness evidence uses a layout this version cannot display." }, /Readiness unreadable/, /cannot display/],
    ["an older API without the field", undefined, /No readiness evidence/, /No readiness evidence is available/],
  ])("never presents %s as ready", async (_n, readiness, summary, detail) => {
    const { user, row, btn } = await open(readiness);
    expect(row).toHaveTextContent(summary);
    expect(row).not.toHaveTextContent(/^.*\bReady\b(?! with)/);
    await user.click(btn);
    const panel = await screen.findByRole("region", { name: "Data readiness" });
    expect(panel).toHaveTextContent(detail);
    expect(panel).toHaveTextContent(/not a statement that the data are ready/i);
  });
});

describe("models and evaluation", () => {
  it("shows limitations from the evaluation endpoint and an empty registry state", async () => {
    await signInAs("viewer", "/models");
    expect(await screen.findByText("Intervals under-cover respiratory items.")).toBeInTheDocument();
    expect(screen.getByText(/no model versions registered/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /interval coverage on fresh seeds/i })).toBeInTheDocument();
  });

  it("shows the report-only forecast monitoring with completeness beside the errors", async () => {
    await signInAs("viewer", "/models");
    const table = await screen.findByRole("table", { name: /forecast error and data completeness/i });
    const row = within(table).getByRole("row", { name: /2026-12-31/ });
    expect(row).toHaveTextContent("99.6%");
    expect(row).toHaveTextContent("11.8%");
    expect(row).toHaveTextContent("12.1%");
    expect(screen.getByRole("heading", { name: /forecast monitoring \(report only\)/i })).toBeInTheDocument();
    expect(screen.getByText(/Report only: there is no threshold/)).toBeInTheDocument();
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

describe("review queue filters and history", () => {
  const item = (id: number, med: string, readiness: unknown, over: Record<string, unknown> = {}) => ({ id, as_of: "2026-12-31", location_id: "LOC-A", med_id: med, advised_qty: 10 + id, status: "pending", reviewed_by: null, review_note: null, rationale: {}, readiness, ...over });
  const checks = [{ check: "inventory_observation", status: "ok", detail: "d", effect: "e" }];
  const assessed = (state: string) => ({ status: "assessed", state, checks, assumptions: [] });
  const list = (items: unknown[]) => (url: string) => url.replace(/^\/api/, "").split("?")[0] === "/recommendations" ? { body: { advisory_only: true, items } } : undefined;

  it("filters the pending queue by stored readiness, including recommendations without evidence", async () => {
    const items = [item(1, "MED-001", assessed("ready")), item(2, "MED-002", assessed("not_ready")), item(3, "MED-003", { status: "no_evidence", detail: "old" })];
    const { user } = await signInAs("analyst", "/recommendations", list(items));
    expect(await screen.findByRole("row", { name: /MED-001/ })).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Data readiness"), "no_evidence");
    expect(screen.getByRole("row", { name: /MED-003/ })).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /MED-001/ })).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Data readiness"), "not_ready");
    expect(screen.getByRole("row", { name: /MED-002/ })).toBeInTheDocument();
    expect(screen.queryByRole("row", { name: /MED-003/ })).not.toBeInTheDocument();
  });

  it("says when no recommendation matches the filters, and shows the note of a reviewed one", async () => {
    const items = [item(1, "MED-001", assessed("ready"), { status: "accepted", reviewed_by: "ana", review_note: "Checked with the buyer" })];
    const { user } = await signInAs("analyst", "/recommendations", list(items));
    expect(await screen.findByRole("row", { name: /MED-001/ })).toHaveTextContent("Checked with the buyer");
    await user.selectOptions(screen.getByLabelText("Data readiness"), "not_ready");
    expect(screen.getByText("No recommendations match these filters.")).toBeInTheDocument();
  });
});

describe("review history", () => {
  const rec = (over: Record<string, unknown>) => ({ id: 1, as_of: "2026-12-31", location_id: "LOC-A", med_id: "MED-001", advised_qty: 10, status: "accepted", reviewed_by: "ana", review_note: "Checked", rationale: {}, readiness: { status: "no_evidence", detail: "old" }, ...over });
  const list = (items: unknown[]) => (url: string) => url.replace(/^\/api/, "").split("?")[0] === "/recommendations" ? { body: { advisory_only: true, items } } : undefined;

  it("shows creation and review time as different things, and a dash when review time is unknown", async () => {
    await signInAs("analyst", "/recommendations", list([
      rec({ id: 1, med_id: "MED-001", created_at: "2026-12-30T08:00:00+00:00", reviewed_at: "2026-12-31T09:30:00+00:00" }),
      rec({ id: 2, med_id: "MED-002", created_at: "2026-12-30T08:00:00+00:00", reviewed_at: null }),
    ]));
    const row1 = await screen.findByRole("row", { name: /MED-001/ });
    expect(row1).toHaveTextContent("2026-12-30 08:00 UTC");
    expect(row1).toHaveTextContent("2026-12-31 09:30 UTC");
    expect(await screen.findByRole("row", { name: /MED-002/ })).not.toHaveTextContent(/09:30/);
  });
});

describe("overview review queue", () => {
  const ov = (queue: unknown, extra: Record<string, unknown> = {}) => (url: string) => url.replace(/^\/api/, "") === "/overview"
    ? { body: { as_of: "2026-12-31", medications: 36, locations: 3, stockout_alerts: 0, expiry_alerts: 0, anomaly_series: 0, expiring_units_30d: 0, stockout_alert_threshold: 0.15, note: "Synthetic data.", top_stockout: [], top_expiry: [], review_queue: queue, ...extra } } : undefined;

  it("groups pending recommendations by stored readiness, in words, and links to the queue", async () => {
    await signInAs("viewer", "/");
    const card = await screen.findByRole("region", { name: /waiting for review/i });
    expect(card).toHaveTextContent(/3.*pending/);
    expect(within(card).getByText("Ready with limitations")).toBeInTheDocument();
    expect(within(card).getByText("No readiness evidence")).toBeInTheDocument();
    expect(within(card).queryByText("Not ready")).not.toBeInTheDocument();           // zero buckets are not listed
    expect(card).toHaveTextContent(/not assumed to be ready/i);
    expect(within(card).getByRole("link", { name: /open the review queue/i })).toHaveAttribute("href", "/recommendations");
    expect(screen.getByRole("group", { name: /open purchase orders/i })).toHaveTextContent(/120 units; 1 past expected date/);
  });

  it("says plainly when nothing is waiting", async () => {
    await signInAs("viewer", "/", ov({ pending: 0, truncated: false, by_readiness: {} }));
    expect(await screen.findByText("Nothing is waiting for review.")).toBeInTheDocument();
  });

  it("marks a capped count as a lower bound", async () => {
    await signInAs("viewer", "/", ov({ pending: 2000, truncated: true, by_readiness: { ready: 2000 } }));
    const stat = await screen.findByRole("group", { name: /pending review/i });
    expect(stat).toHaveTextContent("2000+");
  });

  it("still renders when an older API does not send the queue", async () => {
    await signInAs("viewer", "/", ov(undefined));
    expect(await screen.findByRole("group", { name: /stockout alerts/i })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: /waiting for review/i })).not.toBeInTheDocument();
  });
});

describe("series that cannot be assessed", () => {
  const gap = (state: string, reason: string, extra = {}) => ({ location_id: "LOC-A", med_id: "MED-009", state, reason, ...extra });

  it("are listed with their reason on the risk page, never as a zero", async () => {
    await signInAs("viewer", "/risks", (url) => url.includes("/risks/stockout")
      ? { body: { as_of: "2026-12-31", threshold: 0.15, items: [], series: 3, unassessed: [gap("stale_data", "the latest demand record is 9 days old", { check_first: true })] } }
      : url.includes("/risks/expiry") ? { body: { as_of: "2026-12-31", items: [], series: 3, unassessed: [gap("missing_data", "no lot records for stock that is on hand")] } } : undefined);
    expect(await screen.findByText(/risk is unknown, not low/)).toHaveTextContent("1 of 3 items could not be assessed");
    expect(await screen.findByText(/exposure is unknown, not zero/)).toBeInTheDocument();
    expect(screen.getByText(/Check these first/)).toHaveTextContent("MED-009 at LOC-A");
    expect(screen.getByText("Out of date")).toBeInTheDocument();
    expect(screen.getByText("Missing data")).toBeInTheDocument();
    expect(screen.queryByText("No series match.")).not.toBeInTheDocument();
    expect(screen.queryByText(/No series expected to waste/)).not.toBeInTheDocument();
  });

  it("are counted on the overview, and nothing assessed is not zero alerts", async () => {
    const { routes } = await import("../test/harness");
    await signInAs("viewer", "/", (url) => url.endsWith("/overview") ? { body: { ...(routes(url, "viewer")!.body as object), series: 3, stockout_assessed: 0, expiry_assessed: 3, stockout_alerts: 0 } } : undefined);
    expect(await screen.findByText(/could not be assessed for stockout risk/)).toHaveTextContent("3 of 3 items");
    expect(screen.getByRole("group", { name: /stockout alerts/i })).toHaveTextContent("—");
  });

  it("are disclosed on the anomaly page", async () => {
    await signInAs("viewer", "/anomalies", (url) => url.includes("/anomalies")
      ? { body: { as_of: "2026-12-31", items: [], series: 3, unassessed: [gap("insufficient_history", "too little recorded history")] } }
      : undefined);
    expect(await screen.findByText(/anomalies is unknown/)).toBeInTheDocument();
    expect(screen.getByText("Not enough history")).toBeInTheDocument();
    expect(screen.queryByText("No anomalies in the last 14 days.")).not.toBeInTheDocument();
  });
});

describe("a forecast that could not be computed", () => {
  it("says why and shows no number", async () => {
    await signInAs("viewer", "/forecast", (url) => url.includes("/forecast/") ? { body: {
      location_id: "LOC-A", med_id: "MED-001", category: "analgesic", as_of: "2026-12-31", horizon_days: 7, unit: "units per day", computed: false, state: "stale_data",
      reason: "the latest demand record is 9 days old", forecast: null, interval_80: null, method: "m", model_version_id: null, model_fingerprint: "f",
      history: [{ date: "2026-12-31", units: null }], limitations: [], source_id: "s" } } : undefined);
    expect(await screen.findByText(/not a forecast of zero demand/)).toHaveTextContent("Out of date: the latest demand record is 9 days old");
    expect(screen.getByRole("img", { name: /No forecast could be computed/ })).toBeInTheDocument();
    expect(screen.queryByText(/^Forecast 0/)).not.toBeInTheDocument();
  });
});

describe("guided questions", () => {
  const categories = { body: { items: [{ category: "expiry", label: "Expiry exposure", filters: ["location_id", "med_id"] }, { category: "inventory", label: "Current inventory", filters: ["location_id"] }] } };
  const answer = { category: "expiry", label: "Expiry exposure", as_of: "2026-12-31", location_id: "LOC-A", med_id: null, supplier_id: null, days: null, summary: ["1 of the 2 medications that could be assessed are flagged."],
    tables: [{ title: "Units", columns: [{ key: "med_id", label: "Medication", numeric: false }, { key: "units", label: "Units", numeric: true }], rows: [{ med_id: "MED-001", units: null }] }],
    completeness: { of: "medications", total: 3, assessed: 2, unassessed: 1, complete: false, unknown: [{ id: "MED-003", reason: "no demand records" }] }, limitations: ["Estimate."], evidence: ["expiry:LOC-A:MED-001:2026-12-31"] };

  it("asks for a location, then shows the answer with what could not be assessed", async () => {
    const { user, calls } = await signInAs("viewer", "/assistant", (url) =>
      url.includes("/assistant/categories") ? categories : url.includes("/assistant/query") ? { body: answer }
        : url.includes("/locations") ? { body: { items: [{ location_id: "LOC-A", name: "Central" }] } } : undefined);
    await screen.findByRole("option", { name: "Expiry exposure" });
    await user.selectOptions(screen.getByLabelText("Category"), "expiry");
    await user.click(screen.getByRole("button", { name: "Show" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Choose a location");
    await screen.findAllByRole("option", { name: /LOC-A/ });
    await user.selectOptions(document.getElementById("gq-loc") as HTMLSelectElement, "LOC-A");
    await user.click(screen.getByRole("button", { name: "Show" }));
    const result = await screen.findByRole("region", { name: "Query result" });
    expect(result).toHaveTextContent("1 of 3 medications could not be assessed");
    expect(result).toHaveTextContent("MED-003: no demand records");
    expect(within(result).getByRole("cell", { name: "—" })).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/assistant/query?category=expiry&location_id=LOC-A")).toBe(true);
  });
});

describe("guided table sorting", () => {
  it("orders percentages as numbers", async () => {
    const { sortKey } = await import("../components/GuidedQuery");
    const values = ["100%", "<1%", "12.5%", ">99%", "9%", "52%"];
    expect([...values].sort((a, b) => (sortKey(a) as number) - (sortKey(b) as number))).toEqual(["<1%", "9%", "12.5%", "52%", ">99%", "100%"]);
  });
});

describe("a link with a period", () => {
  it("fills the guided form's period, so the lookup shows what the summary counted", async () => {
    await signInAs("viewer", "/assistant?lookup=waste&location=LOC-A&days=30", (url) => url.includes("/assistant/categories")
      ? { body: { items: [{ category: "waste", label: "Recorded expiry waste", filters: ["location_id", "days"] }] } } : undefined);
    await screen.findByRole("option", { name: "Recorded expiry waste" });
    expect(screen.getByLabelText("Period")).toHaveValue("30");
  });
});

describe("overview record follow-up", () => {
  const records = { medications: 36, window_days: { waste: 30, supplier: 90 }, dates: { inventory: "2026-12-31", latest_demand: "2026-12-31", lot_snapshot: null, latest_order: "2026-12-30" },
    locations: [{ location_id: "LOC-A", with_record_gaps: 4, lots_checked: 34, stock_without_lot_record: 2, waste_units: 17, waste_cost: 41.5 },
      { location_id: "LOC-B", with_record_gaps: 36, lots_checked: 0, stock_without_lot_record: 0, waste_units: 0, waste_cost: 0 }],
    notes: ["Demand records begin 2026-12-27, later than the start of the requested window."],
    suppliers: [{ supplier_id: "SUP-1", due: 0, on_time: 0, late: 0, not_received: 0, on_time_share: null, fill: null }] };
  const overview = { body: { as_of: "2026-12-31", medications: 36, locations: 3, stockout_alerts: 0, expiry_alerts: 0, anomaly_series: 0, expiring_units_30d: 0, stockout_alert_threshold: 0.15, note: "Synthetic data.", top_stockout: [], top_expiry: [], records } };

  it("shows gaps, waste and supplier delivery, says what is unknown, and links to the matching lookup", async () => {
    const { user } = await signInAs("viewer", "/", (url) => url.endsWith("/overview") ? overview
      : url.includes("/assistant/categories") ? { body: { items: [{ category: "inventory", label: "Current inventory", filters: ["location_id"] }, { category: "completeness", label: "Data completeness", filters: ["location_id"] }] } } : undefined);
    const card = await screen.findByRole("region", { name: "Records, waste and suppliers" });
    expect(card).toHaveTextContent("lot count never");
    expect(card).toHaveTextContent("Demand records begin 2026-12-27");
    expect(within(card).getByRole("link", { name: "LOC-A: stock not covered by lot records, 2 of 34" })).toHaveAttribute("href", "/assistant?lookup=completeness&location=LOC-A");
    expect(within(card).queryByRole("link", { name: /LOC-B: stock not covered/ })).not.toBeInTheDocument();     // nothing could be checked: not "0 of 36"
    expect(within(card).getByRole("link", { name: "LOC-B: recorded expiry waste, none recorded" })).toHaveTextContent("none recorded");
    expect(within(card).getByRole("link", { name: "LOC-A: recorded expiry waste, 17" })).toHaveAttribute("href", "/assistant?lookup=waste&location=LOC-A&days=30");
    expect(within(card).getAllByRole("cell", { name: "—" }).length).toBe(3);
    await user.click(within(card).getByRole("link", { name: "LOC-A: medications with a record gap, 4 of 36" }));
    await screen.findByRole("option", { name: "Data completeness" });
    expect(screen.getByLabelText("Category")).toHaveValue("completeness");
    expect(document.getElementById("gq-loc")).toHaveValue("LOC-A");
  });
});

describe("overview drill-down", () => {
  it("links each headline figure to its records and shows forecast reliability with what it leaves out", async () => {
    await signInAs("viewer", "/");
    expect(await screen.findByRole("link", { name: "Stockout alerts: 5, view details" })).toHaveAttribute("href", "/risks?alerts=1");
    expect(screen.queryByRole("link", { name: /^Open purchase orders/ })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Series with anomalies: 19, view details" })).toHaveAttribute("href", "/anomalies");
    const card = await screen.findByRole("region", { name: "Recent forecast results (recomputed)" });
    await waitFor(() => expect(card).toHaveTextContent("error 11.8%"));
    expect(card).toHaveTextContent("12.1%");
    expect(card).toHaveTextContent("356 forecasts scored; 4 left out for incomplete records");
    expect(card).toHaveTextContent("recomputed from today's data");
    expect(card).toHaveTextContent("no guarantee of future accuracy");
  });

  it("does not link a figure that could not be worked out, or present a missing report as a result", async () => {
    const { routes } = await import("../test/harness");
    await signInAs("viewer", "/", (url) => url.endsWith("/overview") ? { body: { ...(routes(url, "viewer")!.body as object), series: 3, stockout_assessed: 0, stockout_alerts: 0 } }
      : url.includes("/monitoring/forecast") ? { body: { as_of: "2026-12-31", windows: [], note: "not enough history for one window" } } : undefined);
    expect(await screen.findByText("not enough history for one window")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /^Stockout alerts:/ })).not.toBeInTheDocument();
  });

  it("opens the risk page filtered to alerts when the overview asks for it", async () => {
    await signInAs("viewer", "/risks?alerts=1");
    expect(await screen.findByRole("checkbox", { name: /only alerts/i })).toBeChecked();
  });

  it("says when nothing in the latest window could be scored instead of printing dashes", async () => {
    const score = { n: 0, wape: null, bias: null, interval_coverage: null, excluded: 90, unforecastable: 0 };
    await signInAs("viewer", "/", (url) => url.includes("/monitoring/forecast")
      ? { body: { as_of: "2026-12-31", note: null, windows: [{ first_target_day: "2026-12-04", last_target_day: "2026-12-31", data: {}, active: score, reference: score }] } } : undefined);
    expect(await screen.findByText(/No forecast for 2026-12-04 to 2026-12-31 could be scored: 90 left out/)).toBeInTheDocument();
  });
});
