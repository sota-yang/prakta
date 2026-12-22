import fs from "node:fs";
import path from "node:path";

// The server answers /api/health before the demo world is seeded (seeding
// waits for this machine's daemon to join); the tests need the whole world.
const SEED_TIMEOUT_MS = 180_000;

export default async function globalSetup() {
  const dir = process.env.PRAKTA_E2E_DIR;
  if (!dir) throw new Error("PRAKTA_E2E_DIR is unset; run through playwright.real.config.ts");
  const seeded = path.join(dir, "server", "demo-seeded");
  const log = path.join(dir, "server.log");
  const deadline = Date.now() + SEED_TIMEOUT_MS;
  while (!fs.existsSync(seeded)) {
    if (fs.existsSync(log) && fs.readFileSync(log, "utf8").includes("seeding failed")) {
      throw new Error(`demo seeding failed; see ${log}`);
    }
    if (Date.now() > deadline) throw new Error(`demo world not seeded after ${SEED_TIMEOUT_MS / 1000} s; see ${log}`);
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  process.env.PRAKTA_E2E_TOKEN = fs.readFileSync(path.join(dir, "owner-token"), "utf8").trim();
}
