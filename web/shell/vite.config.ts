import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Mock mode (VITE_PRAKTA_MOCK=1) serves MSW's service worker from mock-public/;
// the production build ships no public dir.
const mock = process.env.VITE_PRAKTA_MOCK === "1";

// The gallery (gallery.html) is a dev-only entry: it is served by `vite dev`
// but intentionally absent from the production rollup inputs below.
export default defineConfig({
  plugins: [react()],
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
  build: {
    rollupOptions: {
      input: {
        main: new URL("./index.html", import.meta.url).pathname,
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    testTimeout: 15_000,
    include: ["src/**/*.test.{ts,tsx}"],
    // Their builds import without file extensions (meant for a bundler), which Node's ESM loader refuses.
    server: { deps: { inline: [/@initxy\/noeta-/] } },
  },
});
