import { setupWorker } from "msw/browser";
import { MockWorld } from "./world";

/**
 * Mock mode (`VITE_PRAKTA_MOCK=1`): a service worker answers `/api` from the
 * recorded demo world. `?login=1` starts signed out; `?fresh=1` starts a new
 * instance; `?tick=<ms>` sets how fast a Bot answers.
 */
export async function startMock() {
  const query = new URLSearchParams(window.location.search);
  const world = new MockWorld({ signedOut: query.get("login") === "1", fresh: query.get("fresh") === "1", tickMs: Number(query.get("tick")) || undefined });
  const worker = setupWorker(...world.handlers);
  await worker.start({ onUnhandledRequest: "bypass", quiet: true });
}
