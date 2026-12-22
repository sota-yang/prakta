// Finds a cached Playwright Chromium so dev tools run without downloading the
// exact build the installed Playwright pins. PW_CHROMIUM overrides.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export function findChromium() {
  if (process.env.PW_CHROMIUM) return process.env.PW_CHROMIUM;
  const root = path.join(os.homedir(), ".cache/ms-playwright");
  if (!fs.existsSync(root)) return undefined;
  const builds = fs
    .readdirSync(root)
    .map((d) => {
      const m = /^(chromium_headless_shell|chromium)-(\d+)$/.exec(d);
      if (!m) return null;
      const exe =
        m[1] === "chromium"
          ? path.join(root, d, "chrome-linux64/chrome")
          : path.join(root, d, "chrome-headless-shell-linux64/chrome-headless-shell");
      return fs.existsSync(exe) ? { exe, rev: Number(m[2]), shell: m[1] !== "chromium" } : null;
    })
    .filter(Boolean)
    .sort((a, b) => b.rev - a.rev || Number(b.shell) - Number(a.shell));
  return builds[0]?.exe;
}
