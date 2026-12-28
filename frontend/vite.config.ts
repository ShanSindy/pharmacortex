/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// This project has its own port so it cannot shadow (or be shadowed by) another project on Vite's default 5173. strictPort: fail, do not drift to another port.
const env = (globalThis as { process?: { env: Record<string, string | undefined> } }).process?.env ?? {};
const port = Number(env.PHARMACORTEX_UI_PORT || 5183);

export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", port, strictPort: true, proxy: { "/api": "http://127.0.0.1:8000" } },
  build: { sourcemap: false },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    coverage: { provider: "v8", include: ["src/**/*.{ts,tsx}"], exclude: ["src/main.tsx", "src/test/**", "src/**/*.test.{ts,tsx}"], reporter: ["text-summary", "json-summary"] },
  },
});
