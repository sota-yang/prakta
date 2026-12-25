#!/usr/bin/env node
// Draws the pictures in docs/assets from the real shell on the demo data
// (mock mode), each in light and dark: `pnpm --filter @prakta/shell pictures`.
// social-preview.png is the one set in the repository's settings on GitHub.
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";
import { createServer } from "vite";
import { findChromium } from "./chromium.mjs";

const shell = path.resolve(import.meta.dirname, "..");
const out = path.resolve(shell, "../../docs/assets");
const only = process.argv.slice(2);

// ---------------------------------------------------------------- the data

/** The recording the shell's tests run on, with what a picture shows filled in. */
function staged(theme) {
  const world = JSON.parse(fs.readFileSync(path.join(shell, "src/mock/world.json"), "utf8"));
  const answers = world.answers;
  answers["/api/settings/appearance"].theme = theme;

  const prs = answers["/api/views/github_prs.prs"];
  prs.error = undefined;
  prs.data = { type: "rows", title: "", actions: [], rows: [
    ["#41 转发层重试改成退避", "relaydesk", "检查通过", "ok"],
    ["#128 首页放得下插件的卡片", "noeta，待你评审", "检查运行中", ""],
    ["#17 文章页支持脚注", "blog", "检查通过", "ok"],
  ].map(([text, sub, aside, tone]) => ({ text, sub, aside, tone, href: "", body: "", actions: [] })) };

  const lines = [
    " export function Quota({ usage }: { usage: Usage }) {",
    "-  const used = usage.used / usage.limit;",
    "-  return <Meter value={used} />;",
    "-}",
    "+  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;",
    "+  const reset = nextReset(usage.resetsAt, zone);",
    "+  return (",
    "+    <section>",
    "+      <Meter value={usage.used / usage.limit} />",
    "+      <p className=\"hint\">",
    "+        每天 {format(reset, \"HH:mm\")} 重置，",
    "+        还有 {until(reset)}",
    "+      </p>",
    "+    </section>",
    "+  );",
    "+}",
  ];
  let before = 24;
  let after = 24;
  const hunks = [{ type: "hunk", text: "@@ -24,4 +24,13 @@" }, ...lines.map((text) => {
    if (text[0] === "-") return { type: "remove", text, old_line: before++ };
    if (text[0] === "+") return { type: "add", text, new_line: after++ };
    return { type: "context", text, old_line: before++, new_line: after++ };
  })];
  answers["/api/projects/relaydesk/branches/quota-reset-hint/diff"].files = [
    { path: "web/quota.tsx", status: "modified", added: 12, removed: 3, hunks },
  ];
  return JSON.stringify(world);
}

// -------------------------------------------------------------- the pictures

const DESK = { width: 1360, height: 850 };
const PHONE = { width: 390, height: 792 };

/** name -> what stands in it. */
const PICTURES = {
  hero: { desk: "", phone: "t/k-quota" },
  review: { desk: "t/k-quota?open=o:changes-wquota" },
  channel: { desk: "b/cs/talk/cs-group" },
  trace: { desk: "t/k-quota?open=trace" },
  memory: { desk: "b/cs/memory" },
  plugins: { desk: "plugins" },
};

const GROUND = {
  light: "radial-gradient(90% 120% at 8% 0%,#d9f2e6 0,transparent 60%),radial-gradient(80% 110% at 100% 100%,#ffe3cc 0,transparent 55%),#eaf5ef",
  dark: "radial-gradient(90% 120% at 8% 0%,#0d5b45 0,transparent 60%),radial-gradient(80% 110% at 100% 100%,#5a3216 0,transparent 55%),#0a1613",
};

const frame = (theme, desk, phone) => `<!doctype html><style>
  *{box-sizing:border-box;margin:0} body{background:transparent}
  #card{position:relative;width:1600px;padding:${phone ? "76px 150px 76px 90px" : "64px 90px"};border-radius:28px;background:${GROUND[theme]}}
  img{display:block;width:100%}
  .desk{border-radius:16px;overflow:hidden;box-shadow:0 0 0 1px ${theme === "dark" ? "#ffffff1f" : "#0b3a2a1f"},0 40px 90px -20px ${theme === "dark" ? "#000c" : "#0b3a2a59"}}
  .phone{position:absolute;right:56px;bottom:44px;width:290px;padding:9px;border-radius:44px;background:#0c0f0e;box-shadow:0 0 0 1.5px #3b4642,0 40px 80px -14px ${theme === "dark" ? "#000" : "#0b3a2a8c"}}
  .screen{overflow:hidden;padding-top:38px;border-radius:35px;background:${theme === "dark" ? "oklch(.212 .01 170)" : "#fff"}}
  .screen::before{content:"";position:absolute;top:20px;left:50%;width:78px;height:21px;margin-left:-39px;border-radius:11px;background:#0c0f0e}
</style><div id="card"><div class="desk"><img src="${desk}"></div>${phone ? `<div class="phone"><div class="screen"><img src="${phone}"></div></div>` : ""}</div>`;

const social = (logo, desk) => `<!doctype html><style>
  @font-face{font-family:Geist;src:url(data:font/woff2;base64,${fs.readFileSync(path.join(shell, "src/theme/fonts/Geist-Variable.woff2"), "base64")});font-weight:100 900}
  *{box-sizing:border-box;margin:0}
  #card{position:relative;overflow:hidden;width:1280px;height:640px;padding:84px 0 0 76px;background:${GROUND.dark};font-family:Geist;color:#eef3f0}
  svg{height:58px;display:block} h1{margin-top:52px;white-space:nowrap;font-size:50px;line-height:1.1;letter-spacing:-.03em;font-weight:600}
  p{margin-top:26px;width:440px;font-size:23px;line-height:1.42;color:#a9beb5}
  img{position:absolute;left:640px;top:92px;width:1000px;border-radius:14px;box-shadow:0 0 0 1px #ffffff24,0 40px 90px -10px #000}
</style><div id="card">${logo}<h1>Agents that remember,<br>and ship code.</h1><p>Self-hosted. In your chats, on your machines, in branches you review.</p><img src="${desk}"></div>`;

// ---------------------------------------------------------------- drawing

process.env.VITE_PRAKTA_MOCK = "1";
const server = await createServer({ root: shell, logLevel: "error", server: { host: "127.0.0.1", port: 0 } });
await server.listen();
const base = `http://127.0.0.1:${server.httpServer.address().port}/`;
const executablePath = findChromium();
const browser = await chromium.launch(executablePath ? { executablePath } : {});

async function shoot(theme, viewport, hash) {
  const context = await browser.newContext({ viewport, deviceScaleFactor: 2, reducedMotion: "reduce", colorScheme: theme, hasTouch: viewport === PHONE, isMobile: viewport === PHONE });
  const page = await context.newPage();
  await page.route(/mock\/world\.json/, (route) => route.fulfill({ contentType: "text/javascript", body: `export default ${JSON.stringify(staged(theme))}` }));
  await page.goto(`${base}#/${hash}`);
  await page.locator("#main").waitFor();
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => document.activeElement?.blur());
  await page.waitForTimeout(600);
  const png = await page.screenshot();
  await context.close();
  return `data:image/png;base64,${png.toString("base64")}`;
}

/** The composed page as a picture; Chromium writes WebP, so nothing else is needed. */
async function draw(html, file, scale) {
  const page = await browser.newPage({ viewport: { width: 1600, height: 1200 }, deviceScaleFactor: scale });
  await page.setContent(html);
  await page.evaluate(() => Promise.all([document.fonts.ready, ...[...document.images].map((i) => i.decode())]));
  const png = await page.locator("#card").screenshot({ omitBackground: true });
  if (file.endsWith(".png")) fs.writeFileSync(path.join(out, file), png);
  else {
    const webp = await page.evaluate(async (src) => {
      const image = Object.assign(new Image(), { src });
      await image.decode();
      const canvas = Object.assign(document.createElement("canvas"), { width: image.width, height: image.height });
      canvas.getContext("2d").drawImage(image, 0, 0);
      return canvas.toDataURL("image/webp", 0.86).split(",")[1];
    }, `data:image/png;base64,${png.toString("base64")}`);
    fs.writeFileSync(path.join(out, file), Buffer.from(webp, "base64"));
  }
  await page.close();
  console.log(file, `${Math.round(fs.statSync(path.join(out, file)).size / 1024)} KB`);
}

try {
  const jobs = Object.entries(PICTURES).flatMap(([name, what]) => ["light", "dark"].map((theme) => async () => {
    const desk = await shoot(theme, DESK, what.desk);
    const phone = what.phone === undefined ? "" : await shoot(theme, PHONE, what.phone);
    await draw(frame(theme, desk, phone), `${name}-${theme}.webp`, 1.5);
  }));
  jobs.push(async () => draw(social(fs.readFileSync(path.join(out, "logo-dark.svg"), "utf8"), await shoot("dark", DESK, "")), "social-preview.png", 1));
  const names = [...Object.keys(PICTURES).flatMap((name) => [name, name]), "social-preview"];
  const wanted = jobs.filter((_, i) => !only.length || only.includes(names[i]));
  // A few at a time: each opens a browser context at twice the size.
  await Promise.all(Array.from({ length: 4 }, async () => {
    for (let job; (job = wanted.shift()); ) await job();
  }));
} finally {
  await browser.close();
  await server.close();
}
