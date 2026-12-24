import fs from "node:fs";
import path from "node:path";
import { expect, test as base, type APIRequestContext, type Page } from "@playwright/test";

export { expect };

const env = (name: string) => {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is unset; run through playwright.real.config.ts`);
  return value;
};
/** The demo instance and the empty one. */
export const demo = { dir: env("PRAKTA_E2E_DIR"), url: `http://127.0.0.1:${env("PRAKTA_E2E_PORT")}` };
export const empty = { dir: env("PRAKTA_E2E_EMPTY_DIR"), url: `http://127.0.0.1:${env("PRAKTA_E2E_EMPTY_PORT")}` };
type Instance = typeof demo;

const token = (at: Instance) => fs.readFileSync(path.join(at.dir, "owner-token"), "utf8").trim();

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

export const main = (page: Page) => page.locator("#main");
export const side = (page: Page) => page.locator("#side");
export const beside = (page: Page) => page.locator("#panel");

/** Logs in through the login page with the owner token, and goes on to `route`. */
export async function login(page: Page, route = "", at: Instance = demo) {
  await page.goto(`${at.url}/#/${route}`);
  await page.getByLabel("登录令牌").fill(token(at));
  await page.getByRole("button", { name: "登录" }).click();
  await expect(page.getByLabel("登录令牌")).toHaveCount(0);
}

/** The server's answer to the owner, for what a test has to set up or look up. */
export async function call<T>(request: APIRequestContext, method: string, route: string, data?: unknown, at: Instance = demo): Promise<T> {
  const answer = await request.fetch(`${at.url}${route}`, {
    method,
    headers: { Authorization: `Bearer ${token(at)}`, ...(typeof data === "string" ? { "Content-Type": "application/octet-stream" } : {}) },
    data: data as string,
  });
  expect(answer.ok(), `${method} ${route}: ${answer.status()} ${await answer.text()}`).toBe(true);
  return (answer.status() === 204 ? undefined : await answer.json()) as T;
}

interface Named {
  id: string;
  title: string;
}
export async function taskId(request: APIRequestContext, title: string): Promise<string> {
  const { items } = await call<{ items: Named[] }>(request, "GET", "/api/tasks");
  const found = items.find((t) => t.title === title);
  if (!found) throw new Error(`no task ${title}`);
  return found.id;
}

/** Drags over the first words of a text. */
export async function selectIn(page: Page, at: ReturnType<Page["locator"]>) {
  await at.scrollIntoViewIfNeeded();
  const box = (await at.boundingBox())!;
  await page.mouse.move(box.x + 14, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + 70, box.y + box.height / 2, { steps: 5 });
  await page.mouse.up();
}
