import { defineConfig } from "@playwright/test";

const API = "http://127.0.0.1:8100";
const DASHBOARD = "http://127.0.0.1:3100";

/** Tests the production build against the real API and worker, with demo data. */
export default defineConfig({
  testDir: "e2e",
  workers: 1, // all tests share one database
  forbidOnly: Boolean(process.env.CI),
  reporter: "list",
  use: {
    baseURL: DASHBOARD,
    // Uses the browser that is already installed: Edge on Windows, Chrome in CI.
    channel: process.env.CI ? "chrome" : "msedge",
    trace: "retain-on-failure",
  },
  webServer: [
    {
      command: "uv run --no-sync python -m tests.e2e.serve",
      cwd: "..",
      env: { PYTHONPATH: "backend" },
      url: `${API}/api/v1/health`,
      timeout: 60_000,
    },
    {
      command: "npx next start --hostname 127.0.0.1 --port 3100",
      env: { API_URL: API },
      url: `${DASHBOARD}/sign-in`,
      timeout: 30_000,
    },
  ],
});
