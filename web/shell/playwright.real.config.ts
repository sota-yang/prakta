import { defineConfig } from "@playwright/test";
import { createHash } from "node:crypto";
import net from "node:net";
import os from "node:os";
import path from "node:path";
// @ts-expect-error -- plain ESM helper shared with the visual tools
import { findChromium } from "./visual/chromium.mjs";

// Smoke of the built shell against a real backend: scripts/e2e-real-server.sh
// serves the demo world (replay model, replaying workers) on a throwaway
// database and home.
const root = path.resolve(import.meta.dirname, "../..");

async function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const { port } = server.address() as net.AddressInfo;
      server.close(() => resolve(port));
    });
  });
}

// Workers load this file again and inherit the runner's env: settle once.
process.env.PRAKTA_E2E_PORT ??= String(await freePort());
process.env.PRAKTA_E2E_DIR ??= path.join(
  os.tmpdir(),
  `prakta-e2e-${createHash("sha1").update(root).digest("hex").slice(0, 10)}`,
);
const port = Number(process.env.PRAKTA_E2E_PORT);
const executablePath = (findChromium as () => string | undefined)();

export default defineConfig({
  testDir: "e2e-real",
  globalSetup: "./e2e-real/global-setup.ts",
  timeout: 60_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${port}/`,
    viewport: { width: 1440, height: 900 },
    launchOptions: executablePath ? { executablePath } : {},
  },
  webServer: {
    command: path.join(root, "scripts/e2e-real-server.sh"),
    url: `http://127.0.0.1:${port}/api/health`,
    reuseExistingServer: false,
    timeout: 180_000,
    gracefulShutdown: { signal: "SIGTERM", timeout: 15_000 },
  },
});
