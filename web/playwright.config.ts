import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

// A real daemon on a throwaway home, on the `fake` launcher (it echoes "You said: ..."),
// serving the build in dist/. `just web-check` builds first.
const port = 18742;
const home = mkdtempSync(path.join(tmpdir(), "ea-e2e-"));
const files = path.join(home, "files");

export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  workers: 1,
  reporter: "list",
  use: { baseURL: `http://127.0.0.1:${String(port)}` },
  webServer: {
    command: `uv run --project .. python -m ea.daemon --home ${home} --files ${files} --port ${String(port)} --launcher fake --web dist`,
    url: `http://127.0.0.1:${String(port)}/health`,
    reuseExistingServer: false,
    timeout: 30_000,
  },
  projects: [
    {
      name: "desktop",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1280, height: 800 },
      },
    },
    { name: "phone", use: { ...devices["Pixel 7"] } },
  ],
});
