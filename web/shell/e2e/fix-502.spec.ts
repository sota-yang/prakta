import { expect, test, type Page } from "@playwright/test";

// The "fix 502" story in mock mode: the question is answered on the home page,
// the coding agent merges and deploys live over /api/live, the assistant posts
// back to the group and the trace follows. `?tick=` shortens the scripted
// story's 2.4 s steps.

const side = (page: Page) => page.locator("#side");
const main = (page: Page) => page.locator('[data-pane="main"]');
const TITLE = "修上游超时引起的 502";

test("answer 合并并部署 on the home page and follow the merge to done", async ({ page }) => {
  await page.goto("/?tick=250#/");

  // Two questions wait, one of them the 502 one.
  const waiting = main(page).getByRole("region", { name: "需要你", exact: true });
  await expect(waiting.locator(".ask")).toHaveCount(2);
  await expect(page).toHaveTitle("(2) Prakta");
  const ask = waiting.getByRole("region", { name: /合并 PR #41 并部署？/ });
  await ask.getByRole("button", { name: /合并并部署/ }).click();

  // Answered in place: one question left and the agent back at work.
  await expect(waiting.locator(".ask")).toHaveCount(1);
  await expect(page).toHaveTitle("(1) Prakta");
  await expect(main(page).getByRole("region", { name: "进行中" })).toContainText(TITLE);

  // Its conversation: the answer, then the live merge and deploy.
  await side(page).getByText(TITLE).click();
  await expect(main(page)).toContainText("可以合了：合并 PR #41，然后部署。");
  await expect(main(page)).toContainText("合并了，已部署。重启后没有新的 502。", { timeout: 15_000 });

  // The group chat: the question is answered and the assistant told the group.
  await side(page).getByText("群「relaydesk 用户群」").click();
  await expect(main(page).locator(".answered")).toContainText("合并并部署");
  await expect(main(page)).toContainText("修好了，已经上线，再有问题叫我。");
  await expect(main(page)).toContainText("好了，谢谢", { timeout: 10_000 });

  // Pro mode keeps the page, and adds the whole trace: the pending step became what followed.
  await side(page).getByRole("group", { name: "界面模式" }).getByRole("button", { name: "专业" }).click();
  await expect(main(page)).toContainText("好了，谢谢");
  await main(page).getByRole("button", { name: "更多操作" }).click();
  await page.getByRole("menuitem", { name: "查看完整过程" }).click();
  await expect(main(page).locator(".lanes")).toContainText("回群里：「修好了，已经上线，再有问题叫我。」");
  await expect(main(page).locator(".lanes .ev.pending")).toHaveCount(0);
});

test("a message to the assistant streams its reply over /api/live", async ({ page }) => {
  // A slow tick keeps the short reply streaming long enough to see.
  await page.goto("/?tick=20000#/s/main");
  const box = main(page).getByRole("textbox");
  await box.fill("在吗");
  await box.press("Enter");
  await expect(main(page).locator(".me").filter({ hasText: "在吗" })).toHaveCount(1);
  await expect(main(page).locator("[data-stream]")).toBeVisible();
  await expect(main(page).getByRole("button", { name: "停止" })).toBeVisible();
  await expect(main(page).locator("[data-stream]")).toHaveCount(0, { timeout: 10_000 });
  await expect(main(page).getByText("好，我来办，有结果告诉你。").last()).toBeVisible();
  await expect(main(page).getByRole("button", { name: "停止" })).toHaveCount(0);
});

test("deep links reach screens and states directly", async ({ page }) => {
  await page.goto("/#/s/w502?pane=files");
  await expect(page.locator("#rp .rtab[aria-selected=true]")).toHaveText("文件");
  await page.goto("/#/trace/cs-group?raw=1");
  await expect(page.locator(".raw")).toContainText("channel.in from=@user1");
  // Signed out, a login lands on the home page.
  await page.evaluate(() => localStorage.removeItem("prakta-tabs"));
  await page.goto("/?login=1#/");
  await expect(page.getByLabel("主人令牌")).toBeVisible();
  await page.getByLabel("主人令牌").fill("ptok_demo");
  await page.getByRole("button", { name: "登录" }).click();
  await expect(page.getByRole("heading", { name: "今天要做什么？" })).toBeVisible();
});
