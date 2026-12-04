import { execFileSync } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

// A real daemon on a throwaway home, on the `fake` launcher (it echoes "You said: ..."),
// serving the build in dist/. `just web-check` builds first.
//
// The port is free on this machine now, so two runs side by side don't clash. Playwright
// loads this file again in each worker, so the choice is kept in the environment, which
// the workers inherit.
function freePort(): string {
  const probe =
    'const s=require("net").createServer().listen(0,"127.0.0.1",()=>{console.log(s.address().port);s.close()})';
  return execFileSync(process.execPath, ["-e", probe], {
    encoding: "utf8",
  }).trim();
}
process.env.EA_E2E_PORT ??= freePort();
process.env.EA_E2E_HOME ??= mkdtempSync(path.join(tmpdir(), "ea-e2e-"));
const port = Number(process.env.EA_E2E_PORT);
const home = process.env.EA_E2E_HOME;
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
