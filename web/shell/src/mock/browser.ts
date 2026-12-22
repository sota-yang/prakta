import { setupWorker } from "msw/browser";
import { createMockWorld } from "./handlers";

/**
 * Mock mode (`VITE_PRAKTA_MOCK=1`): the service worker answers `/api` from
 * schemas/examples. `?login=1` starts signed out; `?tick=<ms>` speeds up the
 * scripted stories (default 2400 ms, the prototype's tick).
 */
export async function startMock() {
  const q = new URLSearchParams(window.location.search);
  const tick = Number(q.get("tick"));
  const world = createMockWorld({
    signedOut: q.get("login") === "1",
    tickMs: Number.isFinite(tick) && tick > 0 ? tick : undefined,
  });
  const worker = setupWorker(...world.handlers);
  await worker.start({ onUnhandledRequest: "bypass", quiet: true });
  return world;
}
