import { expect, test, type Page } from "@playwright/test";

// The "fix 502" story in mock mode: the ask is answered on the overview, the
// worker merges and deploys live over /api/live, the agent posts back to the
// group, and the thing's trace and the done list follow. `?tick=` shortens
// the scripted story's 2.4 s steps.

const side = (page: Page) => page.locator("#side");
const main = (page: Page) => page.locator('[data-pane="main"]');

test("answer 合并并部署 on the overview and follow the merge to done", async ({ page }) => {
  await page.goto("/?tick=250#/");

  // Overview: two asks waiting, the 502 one first.
  await expect(page.locator(".figs .fig").first()).toContainText("2");
  const ask = page.locator(".item").filter({ hasText: "合并 PR #41 并部署？" });
  await expect(ask).toBeVisible();
  await expect(page).toHaveTitle("(2) Prakta");

  await ask.getByRole("button", { name: /合并并部署/ }).click();

  // Answered in place: the dashed line, one ask left, the worker running.
  await expect(page.locator(".item.gone")).toContainText("合并并部署");
  await expect(page).toHaveTitle("(1) Prakta");
  await expect(page.locator("#ov-run ~ .lrow").filter({ hasText: "修 502" })).toBeVisible();

  // The worker session: live merge and deploy, then the hand-back.
  await side(page).getByText("fix-502").first().click();
  await expect(main(page)).toContainText("可以合了：合并 PR #41，然后部署。");
  await expect(main(page)).toContainText("合并了，已部署。重启后没有新的 502。", { timeout: 15_000 });
  await page.locator("#rp .rtab", { hasText: "PR" }).click();
  await expect(page.locator("#rp .prp")).toContainText("合并了");

  // The group chat: the ask is done and the agent told the group.
  await side(page).getByText("群「relaydesk 用户群」").click();
  await expect(main(page).locator(".ask.done")).toContainText("合并并部署");
  await expect(main(page)).toContainText("修好了，已经上线，再有问题叫我。");
  await expect(main(page)).toContainText("好了，谢谢", { timeout: 10_000 });

  // The trace swapped the pending step for what followed the answer.
  await main(page).getByRole("button", { name: "过程" }).click();
  await expect(main(page).locator(".lanes")).toContainText("回群里：「修好了，已经上线，再有问题叫我。」");
  await expect(main(page).locator(".lanes .ev.pending")).toHaveCount(0);

  // Back on the overview: done today gained the story.
  await page.locator("#tabs .tab", { hasText: "总览" }).click();
  await expect(page.locator(".lrow").filter({ hasText: "合并了，已部署，回了群里" })).toBeVisible();
  await expect(page.locator(".item.gone")).toHaveCount(0);
});

test("a message to the assistant streams its reply over /api/live", async ({ page }) => {
  // A slow tick keeps the short reply streaming long enough to see.
  await page.goto("/?tick=20000#/s/main");
  const box = main(page).locator("textarea");
  await box.fill("在吗");
  await box.press("Enter");
  await expect(main(page).locator(".me").filter({ hasText: "在吗" })).toHaveCount(1);
  await expect(main(page).locator("[data-stream]")).toBeVisible();
  await expect(main(page).getByRole("button", { name: /停止/ })).toBeVisible();
  await expect(main(page).locator("[data-stream]")).toHaveCount(0, { timeout: 10_000 });
  await expect(main(page).locator(".b.agent").last()).toHaveText("好，我来办，有结果告诉你。");
  await expect(main(page).getByRole("button", { name: /停止/ })).toHaveCount(0);
});

test("deep links reach screens and states directly", async ({ page }) => {
  await page.goto("/#/s/w502?pane=files");
  await expect(page.locator("#rp .rtab.on")).toContainText("文件");
  await page.goto("/#/trace/cs-group?raw=1");
  await expect(page.locator(".raw")).toContainText("channel.in from=@user1");
  // Tabs are restored across loads (prakta-tabs); start signed-out from a
  // clean browser so the login lands on 总览.
  await page.evaluate(() => localStorage.removeItem("prakta-tabs"));
  await page.goto("/?login=1#/");
  await expect(page.getByLabel("主人令牌")).toBeVisible();
  await page.getByLabel("主人令牌").fill("ptok_demo");
  await page.getByRole("button", { name: "登录" }).click();
  await expect(page.locator(".figs")).toBeVisible();
});
