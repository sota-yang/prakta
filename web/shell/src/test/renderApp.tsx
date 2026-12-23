import { QueryClient } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { HttpHandler } from "msw";
import { setupServer } from "msw/node";
import { App } from "../App";
import { authState } from "../api/client";
import { applyLiveFrame, LIVE_TOPICS } from "../api/liveCache";
import { MockWorld, type MockOptions } from "../mock/world";

// One interceptor per test file; each render swaps in a fresh mock world.
const server = setupServer();
let listening = false;

/**
 * Renders the real App on the recorded demo world over MSW's node
 * interceptor, up to where its columns or the login page stand. There is no
 * socket: the world's live frames go straight to the cache.
 */
export async function renderApp(hash: string, opts: MockOptions & { width?: number; prepare?: (world: MockWorld) => void } = {}) {
  const world = new MockWorld({ tickMs: 5, ...opts });
  opts.prepare?.(world);
  if (!listening) {
    server.listen({ onUnhandledRequest: "error" });
    listening = true;
  }
  server.resetHandlers(...world.handlers.filter((h): h is HttpHandler => "info" in h && "method" in h.info));
  Object.defineProperty(window, "innerWidth", { configurable: true, value: opts.width ?? 1440 });
  window.history.replaceState(null, "", hash);
  authState.set("unknown");
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchOnWindowFocus: false } },
  });
  world.onFrame((frame) => {
    if (LIVE_TOPICS.includes(frame.topic) || frame.topic.startsWith("session:")) applyLiveFrame(client, frame);
  });
  const utils = render(<App client={client} live={false} />);
  await (opts.signedOut ? screen.findByLabelText("主人令牌") : screen.findByRole("main"));
  const cleanup = () => {
    world.stop();
    utils.unmount();
    client.clear();
  };
  return { ...utils, world, client, server, cleanup };
}
