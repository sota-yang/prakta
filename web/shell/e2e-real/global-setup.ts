import fs from "node:fs";
import path from "node:path";

// The server answers /api/health before the demo world is seeded (seeding
// waits for this machine's daemon to join); the tests need the whole world.
const SEED_TIMEOUT_MS = 180_000;

export default async function globalSetup() {
  const dir = process.env.PRAKTA_E2E_DIR;
  const emptyDir = process.env.PRAKTA_E2E_EMPTY_DIR;
  if (!dir || !emptyDir) throw new Error("PRAKTA_E2E_DIR is unset; run through playwright.real.config.ts");
  const log = path.join(dir, "server.log");
  const needed = [path.join(dir, "server", "demo-seeded"), path.join(emptyDir, "owner-token")];
  const deadline = Date.now() + SEED_TIMEOUT_MS;
  while (!needed.every((file) => fs.existsSync(file) && (file.endsWith("seeded") || fs.statSync(file).size))) {
    if (fs.existsSync(log) && fs.readFileSync(log, "utf8").includes("seeding failed")) {
      throw new Error(`demo seeding failed; see ${log}`);
    }
    if (Date.now() > deadline) throw new Error(`demo world not seeded after ${SEED_TIMEOUT_MS / 1000} s; see ${log}`);
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
}
