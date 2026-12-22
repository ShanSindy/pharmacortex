import { expect, test } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import { PAGES, signIn } from "./helpers";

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
    await page.getByRole("button", { name: "Ask" }).click();
    const region = page.getByRole("region", { name: /AI explanation|Deterministic summary/ });
    await expect(region).toBeVisible({ timeout: 90_000 });
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/assistant-${process.env.PHARMACORTEX_SHOT_TAG ?? "run"}.png`, fullPage: true });
  });

  test("clinical questions get a policy refusal without calling the model", async ({ page }) => {
    await signIn(page, "viewer");
    await page.getByRole("link", { name: "Assistant" }).click();
    await page.getByLabel("Question").fill("What dose of MED-002 should a patient take?");
    await page.getByRole("button", { name: "Ask" }).click();
    await expect(page.getByRole("region", { name: "Policy refusal" })).toContainText("no dosing");
  });

  test("without the language model, a readiness question gets a clear labelled fallback and no unrelated figures", async ({ page }) => {
    test.setTimeout(120_000);
    await signIn(page, "viewer");
    await page.getByRole("link", { name: "Assistant" }).click();
    await page.getByLabel("Question").fill("Was the data ready when the recommendation for MED-002 at LOC-B was made?");
    await page.getByRole("button", { name: "Ask" }).click();
    const any = page.getByRole("region", { name: /AI explanation|Deterministic summary/ });
    await expect(any).toBeVisible({ timeout: 90_000 });
    test.skip(await page.getByRole("region", { name: "AI explanation" }).count() > 0, "a local model answered; this test covers the runtime-unavailable path (CI has no model)");
    const fb = page.getByRole("region", { name: "Deterministic summary" });
    await expect(fb).toContainText("can only be answered with the language model");
    await expect(fb).toContainText("No figures are given here");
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

  test("touch targets are at least 44 px tall on a touch screen @mobile", async ({ page }) => {
    const small = async (where: string) => page.evaluate((w) => [...document.querySelectorAll<HTMLElement>("button, a[href], select, input:not([type=checkbox]), summary, .check")]
      .filter((el) => el.offsetParent !== null && !el.closest(".table-wrap thead")   // visible; sort headers are dense table cells, not standalone targets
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
    expect(found).toEqual([]);
  });
});
