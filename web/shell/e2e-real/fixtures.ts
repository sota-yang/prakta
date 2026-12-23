import { expect, test as base, type Page } from "@playwright/test";

export { expect };

/** Every test fails on an uncaught page error or an `/api` response >= 500. */
export const test = base.extend<{ serverAndPageErrors: void }>({
  serverAndPageErrors: [
    async ({ page }, provide) => {
      const errors: string[] = [];
      page.on("pageerror", (e) => errors.push(`page error: ${e.message}`));
      page.on("response", (r) => {
        if (r.status() >= 500 && new URL(r.url()).pathname.startsWith("/api/")) {
          errors.push(`${r.status()} ${r.request().method()} ${r.url()}`);
        }
      });
      await provide();
      expect(errors, "uncaught page errors and /api 5xx responses").toEqual([]);
    },
    { auto: true },
  ],
});

export const main = (page: Page) => page.locator('[data-pane="main"]');
export const side = (page: Page) => page.locator("#side");

/** Logs in through the login screen with the owner token and lands on the home page. */
export async function login(page: Page) {
  const token = process.env.PRAKTA_E2E_TOKEN;
  if (!token) throw new Error("PRAKTA_E2E_TOKEN is unset; the global setup reads it");
  await page.goto("/");
  await page.getByLabel("主人令牌").fill(token);
  await page.getByRole("button", { name: "登录" }).click();
  await expect(page.getByRole("heading", { name: "今天要做什么？" })).toBeVisible();
}
