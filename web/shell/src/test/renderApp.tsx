import { QueryClient } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { HttpHandler } from "msw";
import { setupServer } from "msw/node";
import { App } from "../App";
import { authState } from "../api/client";
import { createMockWorld, type MockOptions } from "../mock/handlers";

// One interceptor per test file; each render swaps in a fresh mock world.
const server = setupServer();
let listening = false;

/**
 * Renders the real App against the mock world (schemas/examples) over MSW's
 * node interceptor. The live socket is off; tests that need live frames feed
 * them to the cache directly.
 */
export function renderApp(hash: string, opts: MockOptions & { width?: number } = {}) {
  const world = createMockWorld({ tickMs: 5, ...opts });
  if (!listening) {
    server.listen({ onUnhandledRequest: "error" });
    listening = true;
  }
  server.resetHandlers(...world.handlers.filter((h): h is HttpHandler => !!(h as { info?: { method?: unknown } }).info?.method));
  Object.defineProperty(window, "innerWidth", { configurable: true, value: opts.width ?? 1440 });
  window.history.replaceState(null, "", hash);
  authState.set("unknown");
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity, refetchOnWindowFocus: false } },
  });
  const utils = render(<App client={client} live={false} />);
  const cleanup = () => {
    utils.unmount();
    client.clear();
    world.story.stop();
  };
  return { ...utils, world, client, server, cleanup };
}
