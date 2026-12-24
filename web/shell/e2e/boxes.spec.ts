import { expect, test, type Page } from "@playwright/test";

// Boxes, menus in them and the right column, as a browser lays them over each
// other: a modal box takes the pointer from everything beside it.

const beside = (page: Page) => page.locator("#panel");
const main = (page: Page) => page.locator("#main");
const box = (page: Page) => page.getByRole("dialog");
const menu = (page: Page) => page.getByRole("menu");

const newRule = async (page: Page) => {
  await page.goto("/#/b/cs/auto");
  await main(page).getByRole("button", { name: "添加" }).click();
  await box(page).getByRole("textbox", { name: "做什么" }).fill("看看哪里坏了");
};

test("a menu in a box is picked from with the pointer and with the keys", async ({ page }) => {
  await newRule(page);
  await box(page).getByRole("button", { name: "什么时候" }).click();
  await menu(page).getByRole("menuitem").nth(1).click();
  await expect(menu(page)).toHaveCount(0);
  await expect(box(page).getByRole("textbox", { name: "做什么" })).toHaveValue("看看哪里坏了");
  await expect(box(page).getByRole("button", { name: "哪天" })).toHaveCount(0);

  await box(page).getByRole("button", { name: "什么时候" }).click();
  await expect(menu(page).getByRole("menuitem").first()).toBeFocused();
  // Closes the menu only.
  await page.keyboard.press("Escape");
  await expect(menu(page)).toHaveCount(0);
  await expect(box(page)).toBeVisible();
  await box(page).getByRole("button", { name: "什么时候" }).click();
  await page.keyboard.press("Enter");
  await expect(box(page).getByRole("button", { name: "哪天" })).toBeVisible();
});

test("a slip of the pointer closes no box with something in it", async ({ page }) => {
  await newRule(page);
  const edges = (await box(page).boundingBox())!;
  await page.mouse.click(edges.x + 8, edges.y + 8);
  await page.mouse.click(edges.x - 30, edges.y + 40);
  await expect(box(page)).toBeVisible();

  // Selecting text that ends outside.
  await page.keyboard.press("Escape");
  await expect(box(page)).toHaveCount(0);
  await main(page).getByRole("button", { name: "添加" }).click();
  const again = (await box(page).boundingBox())!;
  await page.mouse.move(again.x + 60, again.y + 60);
  await page.mouse.down();
  await page.mouse.move(again.x - 40, again.y + 60, { steps: 4 });
  await page.mouse.up();
  await expect(box(page)).toBeVisible();
  await page.mouse.click(again.x - 40, again.y + 60);
  await expect(box(page)).toHaveCount(0);
  await expect(main(page).getByRole("button", { name: "添加" })).toBeFocused();
});

test("pressing Escape again and again does not hide a box that is sending", async ({ page }) => {
  await page.goto("/#/skills");
  // The mock answers in a service worker, where `page.route` does not reach.
  await page.evaluate(() => {
    const send = window.fetch;
    window.fetch = async (asked, init) => {
      const request = new Request(asked, init);
      if (request.method !== "POST" || !request.url.endsWith("/api/skills")) return send(request);
      await new Promise((done) => window.addEventListener("answer", done, { once: true }));
      return Response.json({ error: { code: "x", message: "名字用过了" } }, { status: 422 });
    };
  });
  await main(page).getByRole("button", { name: "写一个" }).click();
  await box(page).getByRole("textbox", { name: "名字" }).fill("对账");
  await box(page).getByRole("textbox", { name: "什么时候用" }).fill("月底");
  await box(page).getByRole("button", { name: "写好了" }).click();
  await expect(box(page).getByRole("button", { name: "取消" })).toBeDisabled();
  for (let i = 0; i < 4; i++) await page.keyboard.press("Escape");
  await expect(box(page)).toBeVisible();
  await page.evaluate(() => window.dispatchEvent(new Event("answer")));
  await expect(box(page).getByRole("alert")).toHaveText("名字用过了");
});

for (const width of [1100, 390]) {
  test(`files and branches open in one step and close in one: ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 820 });
    await page.goto("/#/r/relaydesk");
    await main(page).getByRole("button", { name: "「relaydesk」的更多操作" }).click();
    await menu(page).getByRole("menuitem", { name: "看文件" }).click();
    await beside(page).getByRole("button", { name: "relay", exact: true }).click();
    await beside(page).getByRole("button", { name: "config.py" }).click();
    await expect(beside(page).getByRole("heading", { name: "config.py" })).toBeInViewport();
    await beside(page).getByRole("button", { name: "关上右栏" }).click();
    await expect(beside(page).getByRole("heading")).toHaveCount(0);

    await main(page).getByRole("button", { name: "「relaydesk」的更多操作" }).click();
    await menu(page).getByRole("menuitem", { name: "分支" }).click();
    await beside(page).locator(".line").first().click();
    await expect(beside(page).getByRole("button", { name: "返回" })).toBeInViewport();
    await page.goBack();
    await expect(beside(page).getByRole("heading")).toHaveCount(0);
    expect(new URL(page.url()).hash).toBe("#/r/relaydesk");
  });
}

test("an address that names what is beside a page shows it, also where the column was closed", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#/skills/cs%3Arelaydesk-ops");
  await expect(beside(page).getByRole("heading").first()).toBeInViewport();
  await beside(page).getByRole("button", { name: "关上右栏" }).click();
  await expect(beside(page).getByRole("heading")).toHaveCount(0);

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/#/t/k-quota");
  await page.reload();
  await beside(page).getByRole("button", { name: "关上右栏" }).click();
  await main(page).getByRole("button", { name: "更多操作" }).click();
  await menu(page).getByRole("menuitem", { name: "过程" }).click();
  await expect(beside(page).getByRole("heading").first()).toBeVisible();
});

for (const width of [1440, 390]) {
  test(`what the address names already opens again when it is asked for again: ${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/#/t/k-quota?open=trace");
    for (let i = 0; i < 2; i++) {
      await expect(beside(page).getByRole("heading").first()).toBeInViewport();
      await beside(page).getByRole("button", { name: "关上右栏" }).click();
      await expect(beside(page).getByRole("heading")).toHaveCount(0);
      await main(page).getByRole("button", { name: "更多操作" }).click();
      await menu(page).getByRole("menuitem", { name: "过程" }).click();
    }
    await expect(beside(page).getByRole("heading").first()).toBeInViewport();
  });
}

test("going back from an output leads to the conversation it was opened in", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#/t/k-feedback");
  await main(page).locator(".ocard, .oc, button").filter({ hasText: "上周用户反馈" }).last().click();
  await expect(beside(page).getByRole("heading", { name: "上周用户反馈", level: 2 })).toBeInViewport();
  await beside(page).getByRole("button", { name: "返回" }).click();
  await page.goBack();
  await expect(beside(page).getByRole("heading")).toHaveCount(0);
  expect(new URL(page.url()).hash).toBe("#/t/k-feedback");
});
