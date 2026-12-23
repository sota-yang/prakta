import { defineConfig } from "@playwright/test";
// @ts-expect-error -- plain ESM helper shared with the visual tools
import { findChromium } from "./visual/chromium.mjs";

// What needs a real browser: every page at every width, on the recorded demo
// world (src/mock). Whole flows run against a server in e2e-real/.
const port = Number(process.env.E2E_PORT ?? 5288);
const executablePath = (findChromium as () => string | undefined)();

export default defineConfig({
  testDir: "e2e",
  timeout: 45_000,
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: `http://127.0.0.1:${port}/`,
    viewport: { width: 1440, height: 900 },
    launchOptions: executablePath ? { executablePath } : {},
  },
  webServer: {
    command: `VITE_PRAKTA_MOCK=1 pnpm exec vite --port ${port} --strictPort --host 127.0.0.1 --bypass-lock`,
    url: `http://127.0.0.1:${port}/`,
    reuseExistingServer: false,
    timeout: 60_000,
  },
});
