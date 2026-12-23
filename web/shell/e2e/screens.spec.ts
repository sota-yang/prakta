import { expect, test, type Page } from "@playwright/test";

// Route-level smoke for the settings, plugins and usage pages in mock mode.
// The mock serves schemas/examples behind MSW.

const main = (page: Page) => page.locator('[data-pane="main"]');

test("the settings page: machines, models, skills and the look", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/#/set");
  await expect(main(page).getByRole("heading", { name: "设置" })).toBeVisible();
  await expect(main(page)).toContainText("Telegram 私聊");
  await expect(main(page)).toContainText("relaydesk 中转站");

  await main(page).getByRole("button", { name: /^更多设置/ }).click();
  await expect(main(page)).toContainText("9 个项目");
  await main(page).getByRole("button", { name: "添加机器" }).click();
  await expect(main(page).getByText(/prakta-machine install/)).toBeVisible();
  await main(page).getByRole("button", { name: "复制" }).first().click();
  await expect(page.locator("#toast")).toContainText("已复制");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain("k7f2-9qxd");

  await page.goto("/#/set?page=skill");
  await expect(main(page)).toContainText("relaydesk-ops");
  await main(page).getByText("lark-im", { exact: true }).first().click();
  await main(page).locator(".skv .ftree .n", { hasText: "SKILL.md" }).last().click();
  await expect(main(page).getByText("只读")).toBeVisible();

  await page.goto("/#/set?page=look");
  await main(page).getByRole("group", { name: "外观" }).getByRole("button", { name: "深色" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.goto("/#/set?page=about");
  await expect(main(page)).toContainText("2.0.0-dev");
});

test("plugins: what is connected, then connecting one", async ({ page }) => {
  await page.goto("/#/plug");
  await expect(main(page).getByRole("button", { name: "重新连接 飞书文档" })).toBeVisible();
  await main(page).getByRole("button", { name: "Telegram", exact: true }).click();
  await expect(main(page).getByRole("heading", { name: "Telegram" })).toBeVisible();
  await expect(main(page)).toContainText("谁来回复");

  // Settings generated from the manifest's declarations.
  await page.goto("/#/plug?id=news");
  await main(page).getByRole("button", { name: "设置", exact: true }).click();
  await expect(main(page).locator('input[type="password"]').first()).toBeVisible();

  await page.goto("/#/plug");
  await main(page).getByRole("textbox", { name: "搜索插件" }).fill("slack");
  await main(page).getByRole("button", { name: "连接 Slack" }).click();
  // Named after its current step.
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("第三方插件");
  await dialog.getByRole("button", { name: "连接", exact: true }).click();
  await dialog.getByLabel("Bot token").fill("xoxb-1");
  await dialog.getByRole("button", { name: "完成连接" }).click();
  await expect(dialog.getByRole("heading", { name: "Slack 已连接" })).toBeVisible();
});

test("usage by day, as bars and as a table", async ({ page }) => {
  await page.goto("/#/usage");
  await expect(main(page).locator(".dcol")).toHaveCount(7);
  await expect(main(page)).toContainText("今天，按助手");
  await main(page).getByRole("button", { name: "表" }).click();
  await expect(main(page).locator(".daytable .rowline")).toHaveCount(7);
});

test("agent SOUL route shows reviewer card and history", async ({ page }) => {
  await page.goto("/#/doc/cs/agent");
  await expect(main(page).getByText("评审 11:04 加了一行")).toBeVisible();
  await main(page).getByRole("button", { name: "历史" }).click();
  await expect(main(page).getByText("历史版本", { exact: true })).toBeVisible();
  await expect(main(page)).toContainText("补充客户报错先查上游状态");
});
