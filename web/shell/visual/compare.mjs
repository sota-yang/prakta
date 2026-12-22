#!/usr/bin/env node
// Visual parity comparison: screenshots the app in mock mode (core screens)
// and the gallery (pages not yet in the app) next to the matching prototype
// shots in ~/proto/prakta-refs/demo-shots, and scores each pair by the share
// of pixels that differ. The prototype is outside the repo, so this is a human
// dev tool and is NOT part of check.sh.
//
// Usage:
//   pnpm --filter @prakta/shell dev:mock          # app in mock mode on :5199
//   node web/shell/visual/compare.mjs             # all mapped screens
//   node web/shell/visual/compare.mjs 31-worker   # slug substring
//   APP_URL=http://127.0.0.1:5199/ GALLERY_URL=http://127.0.0.1:5199/gallery.html OUT=./out node ...
import { chromium } from "playwright";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { findChromium } from "./chromium.mjs";

const ROOT = path.resolve(new URL("../../..", import.meta.url).pathname);
const SHELL = path.join(ROOT, "web/shell");
const REF_DIR = path.join(os.homedir(), "proto/prakta-refs/demo-shots");
const OUT = process.env.OUT ? path.resolve(process.env.OUT) : path.join(SHELL, "visual/out");
const APP = process.env.APP_URL ?? "http://127.0.0.1:5199/";
const GALLERY = process.env.GALLERY_URL ?? `${APP}gallery.html`;
const ONLY = process.argv[2];
// With LOGIN_TOKEN the app is a real backend (scripts/demo.sh): every page logs
// in first; gallery-only screens are skipped there.
const LOGIN_TOKEN = process.env.LOGIN_TOKEN ?? "";
// IDS_FILE (``prakta-demo serve`` writes <PRAKTA_HOME>/demo-ids.json) maps the
// prototype's ids in each URL to the real ones.
const IDS = process.env.IDS_FILE ? JSON.parse(fs.readFileSync(process.env.IDS_FILE, "utf8")) : {};
const realUrl = (url) =>
  url.replace(/([#/]|([?&])([A-Za-z0-9_]+)=|(:))([A-Za-z0-9_-]+)(?=$|[/?&#,])/g,
    (m, sep, _qmark, key, _colon, id) => {
      // `view=market` is a route mode, not an entity id (IDS also holds "market").
      if (key === "view" || !IDS[id]) return m;
      return `${sep}${IDS[id]}`;
    });

const D = { width: 1440, height: 900 };
const M = { width: 390, height: 844, dsf: 2 };
// `tick` speeds the mock's scripted stories (the prototype's 2.4 s tick).
const app = (hash, extra = {}) => ({ target: "app", url: `${APP}?tick=200${hash}`, ...D, ...extra });
const gal = (query, hash, extra = {}) => ({ target: "gallery", url: `${GALLERY}?chrome=0${query ? `&${query}` : ""}${hash}`, ...D, ...extra });

const scrollBody = (where) => async (page) => {
  await page.evaluate((w) => {
    const b = document.querySelector('[data-pane="main"] .body');
    if (b) b.scrollTop = w === "top" ? 0 : b.scrollHeight;
  }, where);
};
const clickText = (selector, text) => async (page) => {
  await page.locator(selector, { hasText: text }).first().click();
};
const answerFirst = async (page) => {
  // The ask order follows the world's newest-first ordering; the merge ask is
  // identified by its action, not by being the first card.
  const btn = page.getByRole("button", { name: /合并并部署/ }).first();
  await btn.click({ timeout: 30000 });
};

const SCREENS = [
  { slug: "01-overview", ...app("#/") },
  { slug: "01-overview-dark", ...app("#/?theme=dark") },
  { slug: "01-overview-mobile", ...app("#/"), ...M },
  { slug: "02-overview-scrolled", ...app("#/"), act: scrollBody("bottom") },
  { slug: "02-overview-scrolled-mobile", ...app("#/"), ...M, act: scrollBody("bottom") },
  { slug: "03-overview-focus-second-ask", ...app("#/?focus=1") },
  { slug: "04-overview-done-more", ...app("#/?done=more"), act: scrollBody("bottom") },
  { slug: "05-overview-answered", ...app("#/"), act: answerFirst },
  { slug: "06-overview-after-merge", ...app("#/"), act: async (p) => {
      // 05 already answered the merge ask against the shared backend; a
      // fresh context sees it folded away, so the click is best-effort.
      const btn = p.getByRole("button", { name: /合并并部署/ }).first();
      if (await btn.count()) await btn.click().catch(() => {});
      await p.waitForTimeout(1600);
    } },
  {
    slug: "07-overview-all-clear",
    ...app("#/"),
    act: async (p) => {
      for (const name of [/先不合/, /不回/]) await p.locator(".item:not(.gone)").first().getByRole("button", { name }).click();
      await p.locator("#side .row", { hasText: "我的助理" }).first().click();
      await p.locator("#tabs .tab", { hasText: "总览" }).click();
    },
  },
  { slug: "09-palette", ...app("#/?palette=") },
  { slug: "09-palette-dark", ...app("#/?palette=&theme=dark") },
  { slug: "09-palette-mobile", ...app("#/?palette="), ...M },
  { slug: "10-palette-query", ...app("#/?palette=502"), act: async (p) => p.keyboard.press("ArrowDown") },
  { slug: "11-palette-no-result", ...app("#/?palette=zzzz") },
  { slug: "12-new-agent", ...app("#/new") },
  { slug: "12-new-agent-dark", ...app("#/new?theme=dark") },
  { slug: "12-new-agent-mobile", ...app("#/new"), ...M },
  { slug: "13-new-who-menu", ...app("#/new"), act: async (p) => p.locator(".newv .pick").first().click() },
  { slug: "14-new-engine-where-menu", ...app("#/new?who=cc"), act: async (p) => p.locator(".newv .pick").nth(1).click() },
  { slug: "15-new-engine-ready", ...app("#/new?who=cc&project=relaydesk"), act: async (p) => p.locator(".newv textarea").fill("额度页加一行，写下次重置的时间") },
  { slug: "16-new-model-menu", ...app("#/new?who=cc&project=relaydesk"), act: async (p) => p.getByRole("button", { name: "模型" }).click() },
  { slug: "17-new-effort-menu", ...app("#/new?who=cc&project=relaydesk"), act: async (p) => p.getByRole("button", { name: /^强度/ }).click() },
  { slug: "18-new-mac-project", ...app("#/new?who=codex&project=prakta-desktop") },
  { slug: "19-session-main-dm", ...app("#/s/main") },
  { slug: "19-session-main-dm-dark", ...app("#/s/main?theme=dark") },
  { slug: "19-session-main-dm-mobile", ...app("#/s/main"), ...M },
  { slug: "20-session-main-dm-top", ...app("#/s/main"), act: scrollBody("top") },
  { slug: "21-session-main-work-open", ...app("#/s/main"), act: async (p) => { await scrollBody("top")(p); await p.locator(".wk summary").first().click(); } },
  {
    slug: "22-session-streaming-reply",
    ...app("#/s/main"),
    act: async (p) => { await p.locator(".comp textarea").fill("早报第 1 条细说下"); await p.keyboard.press("Enter"); await p.waitForTimeout(500); },
  },
  { slug: "23-session-group-chat", ...app("#/s/cs-group") },
  { slug: "23-session-group-chat-dark", ...app("#/s/cs-group?theme=dark") },
  { slug: "23-session-group-chat-mobile", ...app("#/s/cs-group"), ...M },
  { slug: "24-session-group-chat-top", ...app("#/s/cs-group"), act: scrollBody("top") },
  {
    slug: "25-session-group-after-merge",
    ...app("#/s/cs-group"),
    act: async (p) => { await p.locator(".ask").getByRole("button", { name: "合并并部署" }).click(); await p.waitForTimeout(1800); },
  },
  { slug: "26-session-dm-running", ...app("#/s/cs-user2") },
  { slug: "27-session-draft-ask", ...app("#/s/work-jia") },
  { slug: "28-session-note", ...app("#/s/work-rv") },
  { slug: "29-session-scheduled-job", ...app("#/s/rv-week") },
  { slug: "30-composer-menus-engine-model", ...app("#/s/w502?menu=model") },
  { slug: "31-worker-diff-pane", ...app("#/s/w502") },
  { slug: "31-worker-diff-pane-dark", ...app("#/s/w502?theme=dark") },
  { slug: "31-worker-diff-pane-mobile", ...app("#/s/w502"), ...M },
  { slug: "32-worker-files-pane", ...app("#/s/w502?pane=files") },
  { slug: "33-worker-term-pane", ...app("#/s/w502?pane=term") },
  { slug: "34-worker-browser-pane", ...app("#/s/w502?pane=browser") },
  { slug: "35-worker-pr-pane", ...app("#/s/w502?pane=pr") },
  { slug: "36-worker-running", ...app("#/s/wrewrite") },
  { slug: "37-worker-browser-empty", ...app("#/s/wrewrite?pane=browser") },
  { slug: "38-worker-terminal-readonly", ...app("#/s/tterm") },
  { slug: "39-worker-idle-branch", ...app("#/new?project=relaydesk&branch=quota-reset-hint") },
  { slug: "40-file-tab", ...app("#/file/w502/relay/forward.py?tabs=s:w502&pane=files") },
  { slug: "41-file-tab-toast", ...app("#/file/w502/relay/forward.py?tabs=s:w502&pane=files"), act: clickText(".docv .dh .btn", "改") },
  { slug: "42-diff-tab", ...app("#/diff/w502?tabs=s:w502&pane=diff") },
  { slug: "43-split-view", ...app("#/s/main?split=wrewrite") },
  { slug: "43-split-view-dark", ...app("#/s/main?split=wrewrite&theme=dark") },
  { slug: "44-split-view-wide", ...app("#/s/main"), width: 1680, height: 1000, act: async (p) => p.locator(".nl.a2a .chip", { hasText: "skeleton" }).first().click() },
  { slug: "45-tabs-many", ...app("#/s/cs-group?tabs=s:main,s:w502,trace:cs-group,usage"), act: async (p) => p.locator("#tabs .tab", { hasText: "fix-502" }).hover() },
  { slug: "46-agent-chat-things", ...app("#/s/dm-cs") },
  { slug: "46-agent-chat-things-dark", ...app("#/s/dm-cs?theme=dark") },
  { slug: "46-agent-chat-things-mobile", ...app("#/s/dm-cs"), ...M },
  { slug: "47-agent-files-pane", ...app("#/s/dm-cs?pane=afiles") },
  { slug: "48-agent-color-menu", ...app("#/s/dm-cs?menu=color") },
  { slug: "49-agent-model-menu", ...app("#/s/dm-cs?menu=amodel") },
  { slug: "50-agent-empty-things", ...app("#/s/dm-review") },
  { slug: "51-agent-pane-from-header", ...app("#/s/main?pane=afiles") },
  { slug: "59-trace-lanes", ...app("#/trace/cs-group") },
  { slug: "59-trace-lanes-dark", ...app("#/trace/cs-group?theme=dark") },
  { slug: "59-trace-lanes-mobile", ...app("#/trace/cs-group"), ...M },
  { slug: "60-trace-raw", ...app("#/trace/cs-group?raw=1") },
  { slug: "60-trace-raw-mobile", ...app("#/trace/cs-group?raw=1"), ...M },
  { slug: "61-trace-raw-only", ...app("#/trace/wrewrite") },
  {
    slug: "62-trace-after-answer",
    ...app("#/"),
    act: async (p) => { await answerFirst(p); await p.locator("#side .row", { hasText: "relaydesk 用户群" }).first().click(); await p.locator(".chead .gbtn", { hasText: "过程" }).click(); },
  },
  { slug: "63-trace-three-lanes", ...app("#/trace/work-jia") },
  { slug: "93-tree-expanded-hover", ...app("#/?tree=all"), act: async (p) => { await p.evaluate(() => { const t = document.querySelector(".tree"); if (t) t.scrollTop = t.scrollHeight; }); await p.locator("#side .row", { hasText: "noeta" }).first().hover(); } },
  { slug: "94-tree-collapsed", ...app("#/?tree=none") },
  { slug: "95-drawer-mobile", ...app("#/s/main?side=1"), ...M },
  { slug: "96-right-pane-sheet-mobile", ...app("#/s/w502?pane=diff"), ...M },
  { slug: "97-agent-pane-sheet-mobile", ...app("#/s/cs-group?pane=afiles"), ...M },
  // Settings / skills / plugins / market / usage / agent docs now live in
  // the app itself (hash query params carry the singleton-tab state).
  { slug: "52-doc-soul", ...app("#/doc/cs/agent") },
  { slug: "52-doc-soul-dark", ...app("#/doc/cs/agent?theme=dark") },
  { slug: "53-doc-soul-hash-mobile", ...app("#/doc/cs/agent"), ...M },
  { slug: "54-doc-soul-edit", ...app("#/doc/cs/agent"), act: async (p) => {
      await p.getByRole("button", { name: "改", exact: true }).first().click();
    } },
  { slug: "57-doc-user-md", ...app("#/doc/cs/owner") },
  { slug: "64-settings-general", ...app("#/set?page=gen") },
  { slug: "64-settings-general-dark", ...app("#/set?page=gen&theme=dark") },
  { slug: "64-settings-general-mobile", ...app("#/set?page=gen"), ...M },
  { slug: "65-settings-nav-mobile", ...app("#/set"), ...M },
  { slug: "67-settings-machines", ...app("#/set?page=mach") },
  { slug: "68-settings-machines-join", ...app("#/set?page=mach"), act: async (p) => { await p.locator('.pg .sh .btn', { hasText: "加一台" }).click(); } },
  { slug: "69-settings-models", ...app("#/set?page=model") },
  { slug: "70-settings-skills", ...app("#/set?page=skill") },
  { slug: "73-settings-appearance", ...app("#/set?page=look") },
  { slug: "74-settings-about", ...app("#/set?page=about") },
  { slug: "75-plugins-worker", ...app("#/plug?view=mine&id=cc") },
  { slug: "75-plugins-worker-dark", ...app("#/plug?view=mine&id=cc&theme=dark") },
  { slug: "75-plugins-worker-mobile", ...app("#/plug?view=mine&id=cc"), ...M },
  { slug: "76-plugins-nav-mobile", ...app("#/plug"), ...M },
  { slug: "77-plugins-channel", ...app("#/plug?view=mine&id=tg") },
  { slug: "79-plugins-update", ...app("#/plug?view=mine&id=news") },
  { slug: "80-plugins-error", ...app("#/plug?view=mine&id=fsdoc") },
  { slug: "81-plugins-off", ...app("#/plug?view=mine&id=acp") },
  { slug: "82-plugins-install-on-machine", ...app("#/plug?view=mine&id=codex"), act: async (p) => { await p.locator('.grp .btn', { hasText: "装到 Mac" }).first().click({ timeout: 4000 }).catch(() => {}); } },
  { slug: "85-plugins-uninstall-confirm", ...app("#/plug?view=mine&id=search"), act: async (p) => { await p.locator('.grp.acts .btn', { hasText: "卸载" }).click({ timeout: 4000 }).catch(() => {}); } },
  { slug: "86-market", ...app("#/plug?view=market") },
  { slug: "86-market-dark", ...app("#/plug?view=market&theme=dark") },
  { slug: "86-market-mobile", ...app("#/plug?view=market"), ...M },
  { slug: "87-market-sources-filter", ...app("#/plug?view=market"), act: async (p) => { await p.locator('.mkt .sh .btn', { hasText: "市场来源" }).click(); await p.locator('.chips .chip', { hasText: "连接" }).click(); } },
  { slug: "88-market-detail", ...app("#/plug?view=market&id=m-slack") },
  { slug: "90-usage", ...app("#/usage") },
  { slug: "90-usage-dark", ...app("#/usage?theme=dark") },
  { slug: "90-usage-mobile", ...app("#/usage"), ...M },
  { slug: "91-usage-table", ...app("#/usage"), act: async (p) => { await p.locator('.usg h3 .seg button', { hasText: "表" }).click(); } },
];

async function main() {
  fs.mkdirSync(OUT, { recursive: true });
  const exe = findChromium();
  const browser = await chromium.launch(exe ? { executablePath: exe } : undefined);
  const index = [];
  const filtered = SCREENS.filter(
    (s) => (!ONLY || s.slug.includes(ONLY)) && (!LOGIN_TOKEN || s.target === "app"),
  );
  // Action screens answer asks, install/uninstall plugins etc. against the
  // shared backend; run them after every read-only shot so their writes do
  // not fold cards or change rows in the other references. Their relative
  // order is preserved (05 answers before 06 observes the merge).
  const list = [
    ...filtered.filter((s) => !s.act),
    ...filtered.filter((s) => s.act),
  ];
  for (const spec of list) {
    const context = await browser.newContext({
      viewport: { width: spec.width, height: spec.height },
      deviceScaleFactor: spec.dsf ?? 1,
      isMobile: !!spec.dsf,
      hasTouch: !!spec.dsf,
      // The seeded world times are Asia/Shanghai wall clock.
      timezoneId: "Asia/Shanghai",
    });
    if (LOGIN_TOKEN) {
      const login = await context.request.post(new URL("api/auth/login", APP).href, {
        data: { token: LOGIN_TOKEN },
        headers: { Origin: new URL(APP).origin },
      });
      if (!login.ok()) throw new Error(`login failed: ${login.status()}`);
    }
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(realUrl(spec.url), { waitUntil: "networkidle" });
    await page.waitForTimeout(900);
    try {
      if (spec.act) await spec.act(page);
    } catch (e) {
      errors.push(`action: ${e.message.split("\n")[0]}`);
    }
    await page.waitForTimeout(400);
    // Freeze animations so spinners and cursors match the prototype's frozen frames.
    await page.addStyleTag({ content: "*,*::before,*::after{animation-play-state:paused!important;animation-delay:0s!important;transition:none!important}" });
    const outFile = path.join(OUT, `${spec.slug}.react.png`);
    await page.screenshot({ path: outFile });
    const ref = path.join(REF_DIR, `${spec.slug}.png`);
    const reference = fs.existsSync(ref) ? ref : null;
    const diff = reference ? await pixelDiff(browser, reference, outFile) : null;
    index.push({ slug: spec.slug, target: spec.target, react: outFile, reference, diff, errors });
    console.log(
      `${spec.slug.padEnd(34)} ${spec.target.padEnd(8)} ${diff == null ? "  (no reference)" : `${(diff * 100).toFixed(2).padStart(6)}% px differ`}${errors.length ? `  ERRORS: ${errors[0]}` : ""}`,
    );
    await context.close();
  }
  fs.writeFileSync(path.join(OUT, "compare-index.json"), JSON.stringify(index, null, 2));
  writeComparePage(index);
  await browser.close();
  console.log(`\nWrote ${index.length} shots to ${OUT}; open ${path.join(OUT, "compare.html")} for side-by-side review.`);
}

/** Share of pixels whose colour differs noticeably (any channel > 48), compared in a canvas. */
async function pixelDiff(browser, a, b) {
  const page = await browser.newPage();
  try {
    // Data URLs keep the canvas untainted (file:// images would be cross-origin).
    const data = (f) => `data:image/png;base64,${fs.readFileSync(f).toString("base64")}`;
    await page.setContent(`<img id=a src="${data(a)}"><img id=b src="${data(b)}">`);
    return await page.evaluate(async () => {
      const imgs = [...document.images];
      await Promise.all(imgs.map((i) => (i.complete ? null : new Promise((r) => (i.onload = r)))));
      const [x, y] = imgs;
      const w = Math.min(x.naturalWidth, y.naturalWidth);
      const h = Math.min(x.naturalHeight, y.naturalHeight);
      const px = (img) => {
        const c = document.createElement("canvas");
        c.width = w;
        c.height = h;
        const g = c.getContext("2d");
        g.drawImage(img, 0, 0);
        return g.getImageData(0, 0, w, h).data;
      };
      const p = px(x);
      const q = px(y);
      let bad = 0;
      for (let i = 0; i < p.length; i += 4) {
        if (Math.abs(p[i] - q[i]) > 48 || Math.abs(p[i + 1] - q[i + 1]) > 48 || Math.abs(p[i + 2] - q[i + 2]) > 48) bad += 1;
      }
      return bad / (w * h);
    });
  } finally {
    await page.close();
  }
}

function writeComparePage(index) {
  const rows = index
    .map((e) => {
      const react = path.relative(OUT, e.react);
      const pct = e.diff == null ? "" : ` — ${(e.diff * 100).toFixed(2)}% differ`;
      return `<figure><figcaption>${e.slug} (${e.target})${pct}${e.errors.length ? ` <b style="color:#b00">${e.errors[0]}</b>` : ""}</figcaption>
        <div class="pair"><img src="${e.reference ?? ""}"><img src="${react}"></div></figure>`;
    })
    .join("\n");
  const html = `<!doctype html><meta charset="utf-8"><title>Prakta parity compare</title>
<style>body{font:13px/1.4 system-ui;margin:20px;background:#eee}figure{margin:0 0 28px;background:#fff;padding:10px;border-radius:10px}
figcaption{font-weight:600;margin-bottom:8px}.pair{display:grid;grid-template-columns:1fr 1fr;gap:10px}
img{width:100%;border:1px solid #ccc;border-radius:6px}</style>
<h1>Prototype (left) vs app / gallery (right)</h1>${rows}`;
  fs.writeFileSync(path.join(OUT, "compare.html"), html);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
