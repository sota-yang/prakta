#!/usr/bin/env node
// Dev helper: screenshot one app URL (mock mode) and print page errors.
// Usage: node visual/shot.mjs '<hash>' <out.png> [width] [height]
//   APP_URL=http://127.0.0.1:5199/ (the `dev:mock` server) WAIT=ms
import { chromium } from "playwright";
import { findChromium } from "./chromium.mjs";

const [hash = "#/", out = "visual/out/shot.png", w = "1440", h = "900"] = process.argv.slice(2);
const base = process.env.APP_URL ?? "http://127.0.0.1:5199/";
const exe = findChromium();
const browser = await chromium.launch(exe ? { executablePath: exe } : undefined);
const page = await browser.newPage({ viewport: { width: Number(w), height: Number(h) } });
const logs = [];
page.on("console", (m) => logs.push(`${m.type()}: ${m.text()}`));
page.on("pageerror", (e) => logs.push(`pageerror: ${e.message}`));
await page.goto(`${base}${hash.startsWith("?") || hash.startsWith("#") ? hash : `#${hash}`}`);
await page.waitForTimeout(Number(process.env.WAIT ?? 1500));
await page.screenshot({ path: out });
console.log(logs.filter((l) => !l.includes("[vite]") && !l.includes("[MSW]")).join("\n"));
await browser.close();
