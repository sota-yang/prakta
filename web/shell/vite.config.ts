import fs from "node:fs";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

// Mock mode (VITE_PRAKTA_MOCK=1) serves MSW's service worker from mock-public/;
// the production build ships no public dir.
const mock = process.env.VITE_PRAKTA_MOCK === "1";

/** Pages a Bot made. Their frame has an origin of its own, and no service worker answers for that. */
const recordedPages: Plugin = {
  name: "recorded-pages",
  configureServer(server) {
    server.middlewares.use("/files/", (request, response) => {
      const id = decodeURIComponent((request.url ?? "").replace(/^\/|\?.*$/g, ""));
      const { files } = JSON.parse(fs.readFileSync(new URL("src/mock/world.json", import.meta.url), "utf8")) as { files: Record<string, string> };
      response.statusCode = files[id] === undefined ? 404 : 200;
      response.setHeader("Content-Type", "text/html; charset=utf-8");
      response.setHeader("Content-Security-Policy", "sandbox allow-scripts allow-forms allow-popups allow-modals allow-downloads");
      response.end(files[id] ?? "");
    });
  },
};

export default defineConfig({
  plugins: [react(), mock && recordedPages],
  publicDir: mock ? "mock-public" : false,
  server: {
    proxy: mock
      ? undefined
      : {
          // `prakta serve`'s default address (server/prakta/cli.py).
          "/api": { target: "http://127.0.0.1:7820", ws: true },
          "/files": { target: "http://127.0.0.1:7820" },
        },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    testTimeout: 15_000,
    include: ["src/**/*.test.{ts,tsx}"],
    // Their builds import without file extensions (meant for a bundler), which Node's ESM loader refuses.
    server: { deps: { inline: [/@sota-yang\/noeta-/] } },
  },
});
