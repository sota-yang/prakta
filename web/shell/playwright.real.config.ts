import { defineConfig } from "@playwright/test";
import { createHash } from "node:crypto";
import net from "node:net";
import os from "node:os";
import path from "node:path";
// @ts-expect-error -- plain ESM helper shared with the visual tools
import { findChromium } from "./visual/chromium.mjs";

// Whole flows of the built shell against real servers: scripts/e2e-real-server.sh
// serves the demo world (replay model, replaying workers) and, beside it, an
// empty instance, each on a throwaway database and home.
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
process.env.PRAKTA_E2E_EMPTY_PORT ??= String(await freePort());
process.env.PRAKTA_E2E_EMPTY_DIR ??= `${process.env.PRAKTA_E2E_DIR}-empty`;
const port = Number(process.env.PRAKTA_E2E_PORT);
const emptyPort = Number(process.env.PRAKTA_E2E_EMPTY_PORT);
const executablePath = (findChromium as () => string | undefined)();

const serverOn = (at: number, args: string, env: Record<string, string>) => ({
  command: path.join(root, "scripts/e2e-real-server.sh") + args,
  env: { ...(process.env as Record<string, string>), ...env },
  url: `http://127.0.0.1:${at}/api/health`,
  reuseExistingServer: false,
  timeout: 180_000,
  gracefulShutdown: { signal: "SIGTERM" as const, timeout: 15_000 },
});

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
  webServer: [
    serverOn(port, "", {}),
    serverOn(emptyPort, " --empty", {
      PRAKTA_E2E_PORT: String(emptyPort),
      PRAKTA_E2E_DIR: process.env.PRAKTA_E2E_EMPTY_DIR,
      // The relay a test plays is on this machine.
      NO_PROXY: "127.0.0.1",
      no_proxy: "127.0.0.1",
    }),
  ],
});
