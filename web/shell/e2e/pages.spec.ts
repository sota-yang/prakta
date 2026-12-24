import { expect, test, type Page } from "@playwright/test";

// Every page of the shell in a real browser, on the recorded demo world:
// nothing throws, nothing is wider than the screen, no control is nameless.

const PAGES = [
  "",
  "focus",
  "new",
  "tasks",
  "tasks/done",
  "tasks/running",
  "tasks/archived",
  "t/k-feedback",
  "t/k-feedback?open=all",
  "t/k-traffic",
  "t/k-quota",
  "t/k-quota?open=trace",
  "t/k-quota?open=w:wquota",
  "t/k-quota?open=o:changes-wquota",
  "bots",
  "bots/new",
  "b/main",
  "b/cs",
  "b/cs/soul",
  "b/cs/memory",
  "b/cs/tools",
  "b/cs/talk",
  "b/cs/talk/cs-group",
  "b/cs/auto",
  "b/cs/history",
  "projects",
  "r/relaydesk",
  "r/relaydesk/files",
  "plugins",
  "plugins/new",
  "plugins/github_prs",
  "skills",
  "skills/cs%3Arelaydesk-ops",
  "skills/cs%3Arelaydesk-ops/scripts%2Fusage.py",
  "set/me",
  "set/look",
  "set/model",
  "set/note",
  "set/machine",
  "set/usage",
  "set/about",
  "start",
];

test.use({ contextOptions: { reducedMotion: "reduce" } });

const WIDTHS = { wide: { width: 1440, height: 900 }, middle: { width: 1100, height: 800 }, phone: { width: 390, height: 844 } };

/** A Worker that shows no page answers so. */
const KNOWN_MISSING = /\/api\/sessions\/[^/]+\/preview$/;

/** What a person would see as broken, in words. */
const faults = (page: Page) =>
  page.evaluate(() => {
    const out: string[] = [];
    const describe = (el: Element) => `${el.tagName.toLowerCase()}.${el.className} "${(el.textContent ?? "").trim().slice(0, 30)}"`;
    if (document.documentElement.scrollWidth > window.innerWidth) out.push(`the page is ${document.documentElement.scrollWidth} px wide`);
    for (const column of document.querySelectorAll("#main, #main .page, #main .thread, #panel, #side")) {
      if (column.clientWidth && column.scrollWidth > column.clientWidth + 1) out.push(`${describe(column)} is ${column.scrollWidth - column.clientWidth} px too wide`);
    }
    for (const control of document.querySelectorAll("button, a[href], input, textarea, select")) {
      if (!(control as HTMLElement).checkVisibility()) continue;
      const labels = (control as HTMLInputElement).labels;
      const name = control.getAttribute("aria-label") ?? control.getAttribute("title") ?? labels?.[0]?.textContent ?? (control.textContent || control.getAttribute("placeholder"));
      if (!name?.trim()) out.push(`${describe(control)} has no name: ${control.outerHTML.slice(0, 120)}`);
    }
    if (!document.querySelector("#main")?.textContent?.trim()) out.push("nothing is on it");
    return out;
  });

for (const [name, size] of Object.entries(WIDTHS)) {
  test(`every page stands: ${name}`, async ({ page }) => {
    test.setTimeout(120_000);
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("console", (m) => m.type() === "error" && !KNOWN_MISSING.test(m.location().url) && errors.push(`${m.text()} ${m.location().url}`));
    await page.setViewportSize(size);
    await page.goto("/");
    await expect(page.locator("#main")).toBeVisible();
    for (const route of PAGES) {
      await page.evaluate((hash) => void (window.location.hash = hash), `#/${route}`);
      await page.waitForTimeout(150);
      await expect(page.locator("#app")).toBeVisible();
      expect.soft(await faults(page), `#/${route}`).toEqual([]);
      expect.soft(errors.splice(0), `#/${route}`).toEqual([]);
    }
  });
}

for (const [name, size] of Object.entries(WIDTHS)) {
  test(`the login page stands in one column: ${name}`, async ({ page }) => {
    await page.setViewportSize(size);
    await page.goto("/?login=1");
    await expect(page.getByLabel("登录令牌")).toBeVisible();
    expect(await faults(page)).toEqual([]);
    const off = await page.locator("form > *").evaluateAll((parts) =>
      parts.map((part) => {
        // Of the words, not of the paragraph around them.
        const words = document.createRange();
        words.selectNodeContents(part);
        const { left, width } = (part.matches("p, h1") ? words : part).getBoundingClientRect();
        return Math.round(Math.abs(left + width / 2 - document.documentElement.clientWidth / 2));
      }),
    );
    expect(Math.max(...off)).toBeLessThanOrEqual(1);
  });
}

for (const [name, size] of Object.entries(WIDTHS)) {
  test(`the way in stands without the rest: ${name}`, async ({ page }) => {
    await page.setViewportSize(size);
    await page.goto("/?fresh=1&tick=50#/plugins");
    await expect(page.getByRole("heading", { name: "连接模型服务" })).toBeVisible();
    await expect(page.locator("#side")).toHaveCount(0);
    expect(await faults(page)).toEqual([]);
    for (const [i, value] of ["https://relay.example/v1", "k-1"].entries()) await page.locator("form input").nth(i).fill(value);
    await page.getByRole("button", { name: "连接", exact: true }).click();
    await expect(page.getByRole("switch", { name: "启用 Codex" })).toBeChecked();
    expect(await faults(page)).toEqual([]);
    await page.getByRole("button", { name: "完成" }).click();
    await expect(page).toHaveURL(/#\/b\/main$/);
  });
}
