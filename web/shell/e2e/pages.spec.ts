import { expect, test } from "@playwright/test";
import { faults, PAGES } from "./world";

// Every page of the shell in a real browser, on the recorded demo world:
// nothing throws, nothing is wider than the screen, no control is nameless.

test.use({ contextOptions: { reducedMotion: "reduce" } });

const WIDTHS = { wide: { width: 1440, height: 900 }, middle: { width: 1100, height: 800 }, phone: { width: 390, height: 844 } };

/** A Worker that shows no page answers so. */
const KNOWN_MISSING = /\/api\/sessions\/[^/]+\/preview$/;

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
