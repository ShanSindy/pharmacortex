import { defineConfig, devices } from "@playwright/test";

/** On Windows the default is the system Microsoft Edge (Chromium) via the msedge channel, so no browser download is needed;
 * elsewhere (macOS, Linux, CI) Playwright's own Chromium (`npx playwright install chromium`). PHARMACORTEX_E2E_CHANNEL overrides.
 * E2E runs against the real combined server (API + built SPA) on loopback; start it first (see docs/operations.md). */
const channel = process.env.PHARMACORTEX_E2E_CHANNEL || (process.platform === "win32" ? "msedge" : "chromium");

export default defineConfig({
  testDir: "e2e",
  globalSetup: "./e2e/global-setup.ts",
  timeout: 60_000,
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: process.env.PHARMACORTEX_E2E_URL ?? "http://127.0.0.1:8000", trace: "off", screenshot: "off" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], channel, viewport: { width: 1440, height: 900 } }, grepInvert: /@mobile/ },
    { name: "mobile", use: { ...devices["Pixel 7"], channel }, grep: /@mobile/ },
  ],
});
