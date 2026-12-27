import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { PAGES, creds, signIn } from "./helpers";

const SHOTS = process.env.PHARMACORTEX_SHOTS; // directory for screenshots, opt-in

test.describe("real server", () => {
  test("rejects a wrong password with the server message", async ({ page }) => {
    await page.goto("/");
    await page.getByLabel("Username").fill("demo_viewer");
    await page.getByLabel("Password").fill("definitely-wrong");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toContainText("invalid credentials");
  });

  test("role-based navigation", async ({ page }) => {
    await signIn(page, "viewer");
    const nav = page.getByRole("navigation", { name: "Main" });
    await expect(nav.getByRole("link", { name: "Audit log" })).toHaveCount(0);
    await page.goto("/audit"); // full reload loses the in-memory session by design
    await expect(page.getByLabel("Username")).toBeVisible();
  });

  for (const theme of ["light", "dark"] as const) {
    test(`every page renders and passes axe (WCAG 2.2 AA) in ${theme} theme`, async ({ page }) => {
      await page.emulateMedia({ colorScheme: theme });
      await signIn(page, "admin");
      const errors: string[] = [];
      page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
      const violations: string[] = [];
      for (const p of PAGES) {
        await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: p.label, exact: true }).click();
        await expect(page.getByRole("heading", { level: 1, name: p.heading })).toBeVisible();
        await expect(page.getByRole("status").filter({ hasText: "Loading" })).toHaveCount(0, { timeout: 30_000 });
        await expect(page.getByRole("alert")).toHaveCount(0);
        const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
        for (const v of r.violations) violations.push(`${p.path} ${v.id} (${v.impact}): ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`);
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/${theme}-${p.path === "/" ? "overview" : p.path.slice(1)}.png`, fullPage: true });
      }
      expect(violations, violations.join("\n")).toEqual([]);
      expect(errors, errors.join("\n")).toEqual([]);
    });
  }

  test("forecast chart is accessible and has a table alternative", async ({ page }) => {
    await signIn(page, "viewer");
    await page.getByRole("link", { name: "Demand & forecast" }).click();
    const chart = page.getByRole("img", { name: /forecast .* units per day for the next 7 days/i });
    await expect(chart).toBeVisible();
    await page.getByRole("button", { name: "Show data table" }).click();
    await expect(page.getByRole("table").filter({ hasText: "Next 7 days" })).toBeVisible();
    await page.getByLabel("Location").selectOption("LOC-B");
    await expect(page.getByRole("heading", { level: 2, name: /at LOC-B/ })).toBeVisible();
  });

  test("analyst generates and reviews a recommendation; the audit log records it", async ({ page }) => {
    await signIn(page, "analyst");
    await page.getByRole("link", { name: "Replenishment" }).click();
    await page.getByRole("button", { name: "Generate recommendations" }).click();
    await expect(page.getByRole("status").filter({ hasText: /advisory recommendation/ })).toBeVisible({ timeout: 30_000 });
    // the every-page sweep can run before any recommendation exists, so the table with rows is checked here
    const rows = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(rows.violations.map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
    const review = page.getByRole("button", { name: /^Review MED-/ }).first();
    await review.click();
    await page.getByLabel(/review note/i).fill("E2E check: quantity matches the shelf count");
    await page.getByRole("button", { name: "Accept" }).click();
    await expect(page.getByText(/no order is placed/i)).toBeVisible();
    await page.getByRole("button", { name: "Sign out" }).click();
    await signIn(page, "admin");
    await page.getByRole("link", { name: "Audit log" }).click();
    await page.getByLabel("Action").selectOption("recommendation.review");
    await expect(page.getByRole("cell", { name: "demo_analyst" }).first()).toBeVisible();
  });

  test("a review that someone else already decided is reported as a conflict, and the decision is kept with its history", async ({ page, request }) => {
    await signIn(page, "analyst");
    await page.getByRole("link", { name: "Replenishment" }).click();
    await page.getByRole("button", { name: "Generate recommendations" }).click();
    await expect(page.getByRole("status").filter({ hasText: /advisory recommendation/ })).toBeVisible({ timeout: 30_000 });
    await page.getByLabel("Status").selectOption("pending");
    const open = page.getByRole("button", { name: /^Review MED-\d+ at / }).first();
    const label = (await open.getAttribute("aria-label")) ?? "";
    const [, med, loc] = /^Review (MED-\d+) at (.+)$/.exec(label) ?? [];
    expect(med).toBeTruthy();
    await open.click();
    // The readiness evidence is part of the review form (the data the reviewer is asked to trust).
    await expect(page.getByRole("region", { name: "Data readiness" })).toBeVisible();

    // A second analyst session decides the same recommendation through the API while this form is still open.
    const c = creds();
    const login = await request.post("/api/auth/login", { data: { username: "demo_analyst", password: c.demo_analyst } });
    expect(login.ok()).toBeTruthy();
    const headers = { Authorization: `Bearer ${(await login.json()).access_token}` };
    const list = await (await request.get("/api/recommendations?status=pending", { headers })).json();
    const target = list.items.find((r: { med_id: string; location_id: string }) => r.med_id === med && r.location_id === loc);
    expect(target).toBeTruthy();
    const other = await request.post(`/api/recommendations/${target.id}/review`, { headers, data: { decision: "rejected", note: "Decided first in another session" } });
    expect(other.ok()).toBeTruthy();

    await page.getByLabel(/review note/i).fill("This note must not be saved");
    await page.getByRole("button", { name: "Accept" }).click();
    await expect(page.getByText(/already reviewed by someone else/i)).toBeVisible();

    // The first decision stands, with its note and reviewer, in the review history.
    await page.getByLabel("Status").selectOption("rejected");
    const row = page.getByRole("row").filter({ hasText: med }).filter({ hasText: "Decided first in another session" });
    await expect(row.first()).toBeVisible();
    await expect(page.getByText("This note must not be saved")).toHaveCount(0);

    // Authorization: a viewer token is refused by the server (not only hidden in the UI) and cannot alter the stored decision.
    const vlogin = await request.post("/api/auth/login", { data: { username: "demo_viewer", password: c.demo_viewer } });
    expect(vlogin.ok()).toBeTruthy();
    const vheaders = { Authorization: `Bearer ${(await vlogin.json()).access_token}` };
    const denied = await request.post(`/api/recommendations/${target.id}/review`, { headers: vheaders, data: { decision: "accepted", note: "A viewer must not be able to decide" } });
    expect(denied.status()).toBe(403);
    const after = await (await request.get("/api/recommendations?status=rejected", { headers: vheaders })).json();
    expect(after.items.find((r: { id: number }) => r.id === target.id)?.review_note).toBe("Decided first in another session");
  });

  test("viewer cannot see review or generation controls", async ({ page }) => {
    await signIn(page, "viewer");
    await page.getByRole("link", { name: "Replenishment" }).click();
    await page.getByLabel("Status").selectOption("");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByRole("button", { name: /generate/i })).toHaveCount(0);
    await expect(page.getByRole("button", { name: /^Review MED-\d+ at /i })).toHaveCount(0);      // the per-row review action; the sortable "Review note" column header is a button too
  });

  test("assistant answers are labelled as AI explanation or deterministic summary", async ({ page }) => {
    test.setTimeout(120_000);
    await signIn(page, "viewer");
    await page.getByRole("link", { name: "Assistant" }).click();
    await page.getByLabel("Question").fill("What is the forecast for MED-001 at LOC-A?");
    await page.getByRole("button", { name: "Ask", exact: true }).click();
    const region = page.getByRole("region", { name: /AI explanation|Deterministic summary/ });
    await expect(region).toBeVisible({ timeout: 90_000 });
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/assistant-${process.env.PHARMACORTEX_SHOT_TAG ?? "run"}.png`, fullPage: true });
  });

  test("clinical questions get a policy refusal without calling the model", async ({ page }) => {
    await signIn(page, "viewer");
    await page.getByRole("link", { name: "Assistant" }).click();
    await page.getByLabel("Question").fill("What dose of MED-002 should a patient take?");
    await page.getByRole("button", { name: "Ask", exact: true }).click();
    await expect(page.getByRole("region", { name: "Policy refusal" })).toContainText("no dosing");
  });

  test("days without a demand record are shown as unknown, never as zero", async ({ page }) => {
    // The real server's response with some history days blanked out the way the API reports a missing record (null); the browser must render "no record".
    const blanked: string[] = [];
    await page.route(/\/api\/forecast\/[^/]+\/[^/?]+$/, async (route) => {
      const res = await route.fetch();
      const body = await res.json();
      body.history = body.history.map((h: { date: string; units: number | null }, i: number) => {
        if (i % 15 === 4) { blanked.push(h.date); return { ...h, units: null }; }
        return h;
      });
      await route.fulfill({ response: res, json: body });
    });
    await signIn(page, "viewer");
    await page.getByRole("link", { name: "Demand & forecast" }).click();
    await expect(page.getByRole("img", { name: /forecast .* units per day/i })).toBeVisible();
    await page.getByRole("button", { name: "Show data table" }).click();
    const table = page.getByRole("table").filter({ hasText: "Next 7 days" });
    await expect(table).toBeVisible();
    expect(blanked.length).toBeGreaterThan(2);
    for (const d of blanked) {
      const row = page.getByRole("row").filter({ has: page.getByRole("cell", { name: d, exact: true }) });
      await expect(row).toContainText("no record");
      await expect(row.getByRole("cell", { name: "0", exact: true })).toHaveCount(0);
    }
  });

  test("each stored readiness state is shown with its own label, and the review form shows the blocking check", async ({ page }) => {
    // Real list response, with its rows re-labelled to the five stored-evidence states the API can return; nothing is recomputed in the browser.
    const variants = [
      { med: "MED-901", text: "Ready", readiness: { status: "assessed", state: "ready", checks: [], assumptions: [] } },
      { med: "MED-902", text: "Ready with limitations", readiness: { status: "assessed", state: "ready_with_warnings", checks: [{ check: "lead_time_history", status: "warning", detail: "Only 4 receipts in the window", effect: "Lead time is less certain" }], assumptions: [] } },
      { med: "MED-903", text: "Not ready", readiness: { status: "assessed", state: "not_ready", checks: [{ check: "demand_history", status: "blocking", detail: "E2E blocking detail: 40% of days missing", effect: "Quantity not reliable" }], assumptions: [] } },
      { med: "MED-904", text: "Not assessed", readiness: { status: "not_assessed", reason: "created before readiness was recorded" } },
      { med: "MED-905", text: "Readiness unreadable", readiness: { status: "malformed", detail: "stored evidence could not be read" } },
    ];
    await page.route(/\/api\/recommendations(\?.*)?$/, async (route) => {
      if (route.request().method() !== "GET") return route.continue();
      const res = await route.fetch();
      const body = await res.json();
      const base = body.items[0] ?? { as_of: "2026-12-31", location_id: "LOC-A", advised_qty: 10, status: "pending", reviewed_by: null, review_note: null, created_at: null, reviewed_at: null };
      body.items = variants.map((v, i) => ({ ...base, id: 990001 + i, med_id: v.med, status: "pending", reviewed_by: null, review_note: null, rationale: undefined, readiness: v.readiness }));
      await route.fulfill({ response: res, json: body });
    });
    await signIn(page, "analyst");
    await page.getByRole("link", { name: "Replenishment" }).click();
    for (const v of variants) {
      await expect(page.getByRole("row").filter({ hasText: v.med })).toContainText(v.text);
    }
    await page.getByRole("button", { name: /^Review MED-903 at / }).click();
    const panel = page.getByRole("region", { name: "Data readiness" });
    await expect(panel).toContainText("Not ready");
    await expect(panel).toContainText("E2E blocking detail: 40% of days missing");
    await page.getByRole("button", { name: "Cancel" }).click();                   // nothing is submitted for the relabelled rows
  });

  test("without the language model, a readiness question is answered from stored evidence, labelled, with no unrelated figures", async ({ page }) => {
    test.setTimeout(120_000);
    await signIn(page, "viewer");
    await page.getByRole("link", { name: "Assistant" }).click();
    await expect(page.getByText("Experimental.", { exact: false }).first()).toBeVisible();   // the assistant is labelled optional/experimental
    await page.getByLabel("Question").fill("Was the data ready when the recommendation for MED-002 at LOC-B was made?");
    await page.getByRole("button", { name: "Ask", exact: true }).click();
    const any = page.getByRole("region", { name: /AI explanation|Deterministic summary/ });
    await expect(any).toBeVisible({ timeout: 90_000 });
    test.skip(await page.getByRole("region", { name: "AI explanation" }).count() > 0, "a local model answered; this test covers the runtime-unavailable path (CI has no model)");
    const fb = page.getByRole("region", { name: "Deterministic summary" });
    await expect(fb).toContainText(/Stored (data-readiness state|readiness evidence found) for MED-002 at LOC-B/);
    await expect(fb).not.toContainText(/chance of a stockout/);
  });

  test("sign-out clears the session and data", async ({ page }) => {
    await signIn(page, "analyst");
    await expect(page.getByRole("group", { name: "Stockout alerts" })).toBeVisible();
    await page.getByRole("link", { name: "Risks", exact: true }).click();
    expect(await page.evaluate(() => JSON.stringify(localStorage) + JSON.stringify(sessionStorage))).toBe("{}{}");
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByLabel("Username")).toBeVisible();
    await page.goBack();
    await expect(page.getByLabel("Username")).toBeVisible();
    await expect(page.getByRole("group", { name: "Stockout alerts" })).toHaveCount(0);
  });

  test("keyboard: skip link moves focus to the main content", async ({ page }) => {
    await signIn(page, "viewer");
    await page.keyboard.press("Tab");
    const skip = page.getByRole("link", { name: "Skip to content" });
    await expect(skip).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.locator("#main")).toBeFocused();
  });

  for (const tag of ["", " @mobile"]) {
    test(`guided lookups show coverage and pass axe without a model${tag}`, async ({ page }) => {
      await signIn(page, "viewer");
      if (tag) await page.getByRole("button", { name: "Menu" }).click();
      await page.getByRole("link", { name: "Assistant", exact: true }).click();
      await page.getByLabel("Category").selectOption("expiry");
      await page.locator("#gq-loc").selectOption("LOC-A");
      await page.getByRole("button", { name: "Show", exact: true }).click();
      const result = page.getByRole("region", { name: "Query result" });
      await expect(result).toContainText(/medications/, { timeout: 30_000 });
      await expect(result).toContainText("no language model");
      const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
      expect(r.violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(" ")}`)).toEqual([]);
      // compared with the screen width: under phone emulation innerWidth grows with overflowing content
      // narrower widths too: text is wider on some systems, so a fit at one size on one machine proves little
      for (const width of tag ? [page.viewportSize()!.width, 360, 320] : [page.viewportSize()!.width]) {
        await page.setViewportSize({ width, height: 800 });
        expect(await page.evaluate(() => document.documentElement.scrollWidth), `width ${width}`).toBeLessThanOrEqual(width + 1);
      }
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/guided-${tag ? "mobile" : "desktop"}.png`, fullPage: true });
    });
  }

  test("mobile layout: menu reveals navigation @mobile", async ({ page }) => {
    await signIn(page, "viewer");
    await page.getByRole("button", { name: "Menu" }).click();
    await page.getByRole("link", { name: "Risks", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: /Stockout and expiry risk/ })).toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: "Loading" })).toHaveCount(0, { timeout: 30_000 });
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1);
    expect(overflow).toBe(false);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/mobile-risks.png`, fullPage: true });
  });

  test("the header stays on screen on narrow phones @mobile", async ({ page }) => {
    await signIn(page, "analyst");                       // the longest role name
    for (const width of [412, 360, 320]) {
      await page.setViewportSize({ width, height: 800 });
      // Compare with the device width, not window.innerWidth: phone emulation widens the layout viewport to fit overflowing content.
      const box = await page.getByRole("button", { name: "Sign out" }).boundingBox();
      expect(box!.x + box!.width, `Sign out at ${width}px`).toBeLessThanOrEqual(width);
    }
  });

  test("touch targets are at least 44 px tall on a touch screen @mobile", async ({ page }) => {
    const small = async (where: string) => page.evaluate((w) => [...document.querySelectorAll<HTMLElement>("button, a[href], select, input:not([type=checkbox]), summary, .check")]
      .filter((el) => el.offsetParent !== null && !el.closest(".table:not(.table-stack) thead")   // visible; sort headers of a sideways table are dense cells, those of a stacked one are a toolbar
        && getComputedStyle(el).display !== "inline"                                   // links inside running text are exempt (WCAG 2.5.8 inline exception)
        && el.getBoundingClientRect().bottom > 0)                                      // the skip link waits off-screen until focused
      .map((el) => ({ el, h: el.getBoundingClientRect().height }))
      .filter(({ h }) => h > 0 && h < 44)
      .map(({ el, h }) => `${w}: ${el.tagName.toLowerCase()} "${(el.textContent || el.getAttribute("aria-label") || "").trim().slice(0, 30)}" ${h.toFixed(0)}px`), where);
    await signIn(page, "admin");
    await page.getByRole("button", { name: "Menu" }).click();
    const found = await small("menu");
    await page.getByRole("link", { name: "Assistant", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Operations assistant" })).toBeVisible();
    found.push(...(await small("assistant")));
    await page.getByRole("button", { name: "Menu" }).click();
    await page.getByRole("link", { name: "Medications", exact: true }).click();
    await expect(page.getByRole("navigation", { name: "Pagination" })).toBeVisible({ timeout: 30_000 });
    found.push(...(await small("medications")));
    await page.getByRole("button", { name: "Menu" }).click();
    await page.getByRole("link", { name: "Tasks", exact: true }).click();
    await expect(page.getByRole("group", { name: "Tasks" })).toBeVisible({ timeout: 30_000 });
    found.push(...(await small("tasks")));
    expect(found).toEqual([]);
  });

  for (const tag of ["", " @mobile"]) {
    test(`a long task title and a waiting escalation stay readable without scrolling the task table sideways${tag}`, async ({ page, request }) => {
      const login = await request.post("/api/auth/login", { data: { username: "demo_admin", password: creds().demo_admin } });
      expect(login.ok()).toBeTruthy();
      const headers = { Authorization: `Bearer ${(await login.json()).access_token}` };
      const title = `Ask the supplier when the late refill order will arrive, reference-${"x".repeat(38)}${Date.now()}`;     // ends in one long word
      const made = await request.post("/api/tasks", { headers, data: { request_id: `layout-${Date.now()}`, location_id: "LOC-A", kind: "equipment", priority: "urgent", due_date: "2000-01-01", title } });
      expect(made.ok()).toBeTruthy();
      const { id, version } = await made.json();
      expect((await request.post(`/api/tasks/${id}/actions`, { headers, data: { action: "escalate", version, note: "Waiting on the supplier" } })).ok()).toBeTruthy();

      try {
        await signIn(page, "admin");
        if (tag) await page.getByRole("button", { name: "Menu" }).click();
        await page.getByRole("link", { name: "Tasks", exact: true }).click();
        const row = page.getByRole("row").filter({ hasText: title });
        await expect(row.getByText("Waiting for acknowledgement")).toBeVisible();
        const wrap = page.getByRole("group", { name: "Tasks" });
        expect(await wrap.evaluate((el) => el.scrollWidth - el.clientWidth), "pixels of the table off screen").toBeLessThanOrEqual(1);
        if (!tag) {
          for (const width of [768, 1024]) {                      // tablets and small laptops: the title column must not be squeezed to a few letters
            await page.setViewportSize({ width, height: 800 });
            const box = await row.getByRole("button", { name: /^Open task/ }).boundingBox();
            expect(box!.width, `title width at ${width}px`).toBeGreaterThanOrEqual(200);
          }
          await page.setViewportSize({ width: 1440, height: 900 });
        }
        const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
        expect(r.violations.map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
        if (SHOTS) await page.screenshot({ path: `${SHOTS}/tasks-layout${tag ? "-phone" : ""}.png`, fullPage: true });
        await row.getByRole("button", { name: /^Open task/ }).click();
        await expect(page.getByRole("heading", { level: 2, name: new RegExp(`Task ${id}:`) })).toBeVisible();
        expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), "pixels of the page off screen with the task open").toBeLessThanOrEqual(1);
      } finally {             // a failed run must not leave an urgent, escalated task at the top of everyone's list
        const now = await (await request.get(`/api/tasks/${id}`, { headers })).json();
        expect((await request.post(`/api/tasks/${id}/actions`, { headers, data: { action: "cancel", version: now.version, note: "Layout check finished" } })).ok()).toBeTruthy();
      }
    });
  }

  test("an operational task is created, claimed and completed; someone outside the location's team cannot see it", async ({ page }) => {
    const title = `Check refill shelf ${Date.now()}`;
    await signIn(page, "admin");
    await page.getByRole("link", { name: "Tasks" }).click();
    await page.getByRole("button", { name: "New task" }).click();
    await page.getByLabel("Title").fill(title);
    await page.getByRole("button", { name: "Save task" }).click();
    await expect(page.getByText(/no stock figure changed/)).toBeVisible();
    await page.getByRole("button", { name: "Claim" }).click();
    await page.getByRole("button", { name: "Complete" }).click();
    await expect(page.getByRole("button", { name: "Reopen" })).toBeVisible();
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(r.violations.map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/tasks-detail.png`, fullPage: true });
    await page.getByRole("button", { name: "Sign out" }).click();
    await signIn(page, "viewer");
    await page.getByRole("link", { name: "Tasks" }).click();
    await expect(page.getByText(/not a member of any location's task team/)).toBeVisible();
    await expect(page.getByText(title)).toHaveCount(0);
    await expect(page.getByRole("button", { name: "New task" })).toHaveCount(0);
  });
});

test.describe("huddle", () => {
  test("a handoff is recorded, not acknowledgeable by its author, and hidden from someone outside the team", async ({ page }) => {
    const note = `Handoff check ${Date.now()}`;
    await signIn(page, "admin");
    await page.getByRole("link", { name: "Daily huddle", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Daily huddle" })).toBeVisible();      // the page before has its own "location" labels
    await page.getByLabel("Location", { exact: true }).selectOption({ index: 1 });
    await page.getByLabel("Note (optional)").fill(note);
    await page.getByRole("button", { name: "Record handoff" }).click();
    await expect(page.getByText(note)).toBeVisible();
    await expect(page.getByRole("button", { name: /Acknowledge handoff/ })).toHaveCount(0);      // not by its author
    await expect(page.getByText(/Compared with handoff \d+/)).toBeVisible();
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(r.violations.map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/huddle.png`, fullPage: true });
    await page.getByRole("button", { name: "Sign out" }).click();
    await signIn(page, "viewer");
    await page.getByRole("link", { name: "Daily huddle", exact: true }).click();
    await expect(page.getByText(/not a member of any location's task team/)).toBeVisible();
    await expect(page.getByText(note)).toHaveCount(0);
  });
});

test.describe("team access", () => {
  test("an administrator sees access by location and the page is accessible; other roles have no way in", async ({ page }) => {
    await signIn(page, "admin");
    await page.getByRole("link", { name: "Team access" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Team access" })).toBeVisible();
    await expect(page.getByRole("table", { name: "Task team access by location" })).toBeVisible();
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(r.violations.map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/team-access.png`, fullPage: true });
    await page.getByRole("button", { name: "Sign out" }).click();
    await signIn(page, "viewer");
    await expect(page.getByRole("link", { name: "Team access" })).toHaveCount(0);
  });
});
