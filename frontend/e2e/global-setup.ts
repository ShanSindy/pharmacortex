import { execFileSync } from "node:child_process";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

/** Re-imports the default synthetic dataset into the local dev database so every run starts from the same state
 * (this clears recommendations; users and the audit log are kept). Set PHARMACORTEX_E2E_NO_RESEED=1 to skip. */
export default function globalSetup() {
  if (process.env.PHARMACORTEX_E2E_NO_RESEED) return;
  const root = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
  const py = resolve(root, process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python");
  execFileSync(py, ["-m", "pharmacortex.cli", "seed"], { cwd: root, env: { ...process.env, PYTHONPATH: resolve(root, "src") }, stdio: "inherit" });
}
