import { expect, test, type Page } from "@playwright/test";

// Route-level smoke for the settings / plugins / market / usage screens in
// mock mode. The mock serves schemas/examples behind MSW.

const main = (page: Page) => page.locator('[data-pane="main"]');

test("settings pages render and the join command copies", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/#/set?page=gen");
  await expect(main(page).getByRole("heading", { name: "通用" })).toBeVisible();
  await expect(main(page)).toContainText("Telegram 私聊");

  await page.goto("/#/set?page=mach");
  await expect(main(page)).toContainText("开发机");
  await expect(main(page)).toContainText("9 个项目");
  await main(page).getByRole("button", { name: /添加机器/ }).click();
  await expect(main(page).getByText(/prakta-machine install/)).toBeVisible();
  await main(page).getByRole("button", { name: "复制" }).first().click();
  await expect(page.locator("#toast")).toContainText("已复制");
  const clip = await page.evaluate(() => navigator.clipboard.readText());
  expect(clip).toContain("k7f2-9qxd");

  await page.goto("/#/set?page=model");
  await expect(main(page)).toContainText("relaydesk 中转站");
  await page.goto("/#/set?page=skill");
  await expect(main(page)).toContainText("relaydesk-ops");
  // Expand the plugin skill and open its SKILL.md.
  await main(page).getByText("lark-im", { exact: true }).first().click();
  const larkFiles = main(page).locator(".skv .ftree .n", { hasText: "SKILL.md" });
  await larkFiles.last().click();
  await expect(main(page).getByText("只读")).toBeVisible();
  await page.goto("/#/set?page=look");
  await main(page).getByRole("button", { name: "深色" }).click();
  await expect(page.locator("#app")).toHaveAttribute("data-theme", "dark");
  await page.goto("/#/set?page=about");
  await expect(main(page)).toContainText("2.0.0-dev");
});

test("plugins detail, settings form and market install flow", async ({ page }) => {
  await page.goto("/#/plug?view=mine&id=cc");
  await expect(main(page).getByRole("heading", { name: /Claude Code/ })).toBeVisible();
  await expect(main(page)).toContainText("2.1.4");

  // Channel plugin: bindings table.
  await page.goto("/#/plug?view=mine&id=tg");
  await expect(main(page)).toContainText("消息分配");
  await expect(main(page).locator(".btable .brow:not(.other):not(.unb)")).toHaveCount(2);

  // Plugin settings generated from manifest declarations.
  await page.goto("/#/plug?view=mine&id=news");
  await expect(main(page).getByText("早报", { exact: true }).last()).toBeVisible();
  await expect(main(page).locator('input[type="password"]').first()).toBeVisible();
  await expect(main(page).locator(".pgside")).toContainText("发行信息");

  // Market: filter, detail, install.
  await page.goto("/#/plug?view=market");
  await expect(main(page).getByText("Slack")).toBeVisible();
  await main(page).getByRole("button", { name: "连接", exact: true }).click();
  await expect(main(page).getByText("Linear")).toBeVisible();
  await expect(main(page).getByText("Slack")).toHaveCount(0);
  await main(page).getByRole("button", { name: "全部", exact: true }).click();
  await main(page).getByText("Slack").first().click();
  await expect(main(page).getByRole("heading", { name: "Slack" })).toBeVisible();
  await main(page).getByRole("button", { name: "安装", exact: true }).click();
  await page.getByRole("dialog", { name: /信任并安装 Slack/ }).getByRole("button", { name: "信任并安装" }).click();
  await expect(page.locator("#toast")).toContainText("还有一项需要填写");
});

test("usage chart and table toggle", async ({ page }) => {
  await page.goto("/#/usage");
  await expect(main(page).locator(".dcol")).toHaveCount(7);
  await expect(main(page)).toContainText("今天，按使用者");
  await main(page).getByRole("button", { name: "表" }).click();
  await expect(main(page).locator(".utable .crow")).toHaveCount(7);
});

test("agent SOUL route shows reviewer card and history", async ({ page }) => {
  await page.goto("/#/doc/cs/agent");
  await expect(main(page).getByText("评审 11:04 加了一行")).toBeVisible();
  await main(page).getByRole("button", { name: "历史" }).click();
  await expect(main(page).getByText("历史版本", { exact: true })).toBeVisible();
  await expect(main(page)).toContainText("补充客户报错先查上游状态");
});
