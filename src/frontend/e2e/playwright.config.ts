import { defineConfig, devices } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "../../..");
const python = process.platform === "win32"
  ? path.join(repoRoot, ".venv", "Scripts", "python.exe")
  : path.join(repoRoot, ".venv", "bin", "python");
const e2eServer = path.join(repoRoot, "tests", "e2e_server.py");
const PORT = 8100;
const BASE_URL = `http://127.0.0.1:${PORT}`;

export default defineConfig({
  testDir: ".",
  testMatch: "**/*.spec.ts",
  timeout: 30_000,
  expect: { timeout: 5_000 },
  fullyParallel: false,       // one shared seeded server; tests must not race each other
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: BASE_URL,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    // e2e_server.py erases and reseeds waitwise_test (and only waitwise_test) every run.
    command: `"${python}" "${e2eServer}" --port ${PORT}`,
    url: `${BASE_URL}/__test__/clock`,
    reuseExistingServer: false,
    timeout: 60_000,
    cwd: repoRoot,
  },
});
