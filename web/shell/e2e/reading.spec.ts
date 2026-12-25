import { expect, test, type Page } from "@playwright/test";

// Reading and commenting with a real pointer, which the unit tests' DOM has not.

const beside = (page: Page) => page.locator("#panel");
const main = (page: Page) => page.locator("#main");

test("words selected in a document take a comment, and the Bot's answer streams in", async ({ page }) => {
  await page.goto("/?tick=400#/t/k-feedback");
  const cell = beside(page).locator("td, li").first();
  await cell.scrollIntoViewIfNeeded();
  const box = (await cell.boundingBox())!;
  await page.mouse.move(box.x + 14, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + 60, box.y + box.height / 2, { steps: 5 });
  await page.mouse.up();
  await page.getByRole("button", { name: "添加批注" }).click();
  const note = page.getByRole("textbox", { name: "输入批注" });
  await expect(note).toBeFocused();
  await expect(note).toBeInViewport({ ratio: 1 });
  await note.fill("写短点");
  await page.getByRole("button", { name: "添加", exact: true }).click();
  await beside(page).getByRole("button", { name: "提交 1 条批注" }).click();
  await expect(main(page).getByText("写短点")).toBeVisible();
  await expect(main(page).getByText("记下了，我这就去办。")).toBeVisible();
});

test("on a phone what is beside a task covers it, and going back shows it again", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#/t/k-feedback");
  await expect(main(page).getByRole("textbox")).toBeVisible();
  await expect(beside(page).getByRole("heading", { name: "上周用户反馈" })).not.toBeInViewport();
  await main(page).getByRole("button", { name: /上周用户反馈/ }).first().click();
  await expect(beside(page).getByRole("heading", { name: "上周用户反馈" }).first()).toBeInViewport();
  await page.goBack();
  await expect(main(page).getByRole("textbox")).toBeInViewport();
  await expect(beside(page).getByRole("heading")).toHaveCount(0);

  // The overview covers it too, and what is opened from there stays open.
  await main(page).getByRole("button", { name: "打开右栏" }).click();
  await beside(page).getByRole("button", { name: "返回" }).click();
  await beside(page).getByRole("button", { name: /上周用户反馈/ }).click();
  await expect(beside(page).getByRole("heading", { name: "上周用户反馈" }).first()).toBeInViewport();
  await beside(page).getByRole("button", { name: "关闭右栏" }).click();
  await expect(main(page).getByRole("textbox")).toBeInViewport();
});

test("on a phone an address that names what is open shows it", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#/t/k-quota?open=w:wquota");
  await expect(beside(page).getByRole("heading", { name: "额度页加一行重置时间" })).toBeInViewport();
  await beside(page).getByRole("button", { name: "关闭右栏" }).click();
  await expect(main(page).getByRole("textbox")).toBeInViewport();
});

test("the bars of the usage chart are as high as their days", async ({ page }) => {
  await page.goto("/#/set/usage");
  const days = page.getByRole("list", { name: "每日 token 用量" }).getByRole("listitem");
  await expect(days).toHaveCount(7);
  await page.waitForTimeout(700); // the bars grow in
  const bars = await days.evaluateAll((all) =>
    all.map((day) => ({ tokens: Number.parseFloat(/([\d.]+) 万/.exec(day.getAttribute("aria-label")!)![1]!), height: day.querySelector("i")!.getBoundingClientRect().height })),
  );
  const most = bars.reduce((a, b) => (b.tokens > a.tokens ? b : a));
  for (const bar of bars) expect(bar.height / most.height).toBeCloseTo(bar.tokens / most.tokens, 1);
});

test("a long conversation opens at its end, and shows the way back down", async ({ page }) => {
  await page.setViewportSize({ width: 1100, height: 420 });
  await page.goto("/#/b/main");
  const thread = main(page).locator("[data-thread]");
  const fromEnd = () => thread.evaluate((el) => Math.round(el.scrollHeight - el.clientHeight - el.scrollTop));
  await expect.poll(fromEnd).toBeLessThan(3);
  await thread.evaluate((el) => el.scrollTo(0, 0));
  await expect.poll(fromEnd).toBeGreaterThan(200);
});

test("what is at work turns, in the open conversation and in the lists", async ({ page }) => {
  await page.goto("/?tick=5000#/");
  await page.locator(".tk", { has: page.locator(".dot.wait") }).first().click();
  await main(page).locator(".need button").first().click();
  const turning = (within: string) =>
    page.locator(`${within} .run`).evaluateAll((rings) => rings.map((r) => getComputedStyle(r).animationName));
  await expect.poll(() => turning("#main .work.live")).toEqual(["spin"]);
  await expect.poll(() => turning(".tk")).toEqual(["spin"]);
});

test("a page a Bot made is shown in its frame", async ({ page }) => {
  await page.goto("/#/t/k-traffic");
  await expect(page.frameLocator("iframe.web").getByRole("heading", { name: "一周请求量" })).toBeVisible();
});
