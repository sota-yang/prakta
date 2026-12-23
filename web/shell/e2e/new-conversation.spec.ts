import { expect, test, type Page } from "@playwright/test";

// Starting work from the home page in mock mode, in both modes.

const main = (page: Page) => page.locator('[data-pane="main"]');
const model = (page: Page) => main(page).getByRole("button", { name: /^模型：/ });

test("simple mode: say it, see who takes it, pick how hard to think, start", async ({ page }) => {
  await page.goto("/#/");
  await main(page).getByRole("textbox", { name: "说说要做什么" }).fill("修一下 relaydesk 的超时报错");
  await expect(main(page).getByTitle("交给谁")).toHaveText("自动 · Claude Code");
  await expect(main(page).getByTitle("在哪个项目里做")).toHaveText("relaydesk");
  await expect(main(page).getByTitle("在哪个分支上做")).toHaveCount(0);
  await model(page).click();
  await page.getByRole("menuitem", { name: /^快速/ }).click();
  await expect(model(page)).toHaveText("快速");
  await main(page).getByRole("button", { name: "开始", exact: true }).click();
  await expect(page).toHaveURL(/#\/w\/relaydesk\//);
  await expect(main(page).locator(".me")).toContainText("修一下 relaydesk 的超时报错");
});

test("pro mode: any model and effort, and the picker stays on screen", async ({ page }) => {
  await page.goto("/#/?mode=pro&who=cc&project=relaydesk");
  await model(page).click();
  const picker = page.getByRole("dialog", { name: "选择模型" });
  await picker.getByRole("textbox", { name: "搜索模型" }).fill("fable");
  await picker.getByRole("button", { name: "Fable 5.2" }).click();
  await picker.getByRole("radio", { name: "极高" }).click();
  await expect(picker).toBeInViewport({ ratio: 1 });
  await picker.getByRole("button", { name: "完成" }).click();
  await expect(model(page)).toHaveText("Fable 5.2 · 极高");
  await expect(main(page).getByTitle("在哪个分支上做")).toHaveText("新分支");

  // On a phone it still fits.
  await page.setViewportSize({ width: 390, height: 844 });
  await model(page).click();
  await expect(picker).toBeInViewport({ ratio: 1 });
});
