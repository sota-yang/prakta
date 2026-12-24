import type { Page } from "@playwright/test";
import { empty, expect, login, main, side, test } from "./fixtures";
import { startRelay } from "./relay";

// A new owner on an instance with nothing in it.
const KEY = "sk-e2e";
const MODELS = ["small-1", "large-2"];

let relay: Awaited<ReturnType<typeof startRelay>>;
test.beforeAll(async () => {
  relay = await startRelay(KEY, MODELS, "large-2");
});
test.afterAll(() => relay.stop());

const pickModel = (page: Page) => main(page).getByRole("button", { name: /^模型 / });
const asked = (words: string) => relay.asked.filter((a) => JSON.stringify(a.messages.filter((m) => m.role === "user").at(-1)).includes(words));

test("an address, a key and a model lead to a working chat", async ({ page }) => {
  await login(page, "", empty);
  await expect(main(page).getByRole("heading", { name: "连接模型服务" })).toBeVisible();
  await expect(side(page)).toHaveCount(0);
  const fields = main(page).locator("form input");
  await fields.first().fill(relay.url);
  await fields.last().fill("sk-wrong");
  await main(page).getByRole("button", { name: "连接", exact: true }).click();
  await expect(main(page).getByRole("alert")).toContainText("API Key 不正确");
  await fields.last().fill(KEY);
  await main(page).getByRole("button", { name: "连接", exact: true }).click();

  await expect(main(page).getByRole("heading", { name: "完成设置" })).toBeVisible();
  await pickModel(page).click();
  await expect(page.getByRole("menuitem")).toHaveCount(MODELS.length);
  await page.getByRole("menuitem", { name: "small-1" }).click();
  // Whatever the machine that runs this is signed in to is not to be used.
  await expect(main(page).getByText("正在检测已登录的账号")).toHaveCount(0, { timeout: 60_000 });
  const on = main(page).getByRole("switch", { checked: true });
  while (await on.count()) await on.first().click();
  await main(page).getByRole("button", { name: "完成" }).click();

  const box = main(page).getByRole("textbox", { name: "给主 Bot 发消息" });
  await box.fill("第一句话");
  await box.press("Enter");
  await expect(main(page).getByText(/^收到：.*第一句话/)).toBeVisible();
  expect(asked("第一句话")[0]!.model).toBe("small-1");
});

test("the main chat, a new task and a running one each use the model and strength in their box", async ({ page }) => {
  await login(page, "b/main", empty);
  const say = async (text: string) => {
    const box = main(page).getByRole("textbox");
    await box.fill(text);
    await box.press("Enter");
    await expect(main(page).locator(".say").getByText(new RegExp(`^收到：.*${text}`))).toBeVisible();
    return asked(text);
  };
  const choose = async (model: string, effort: string) => {
    await pickModel(page).click();
    await page.getByRole("menu").getByRole("button", { name: effort, exact: true }).click();
    await page.getByRole("menuitem", { name: model }).click();
    await expect(pickModel(page)).toContainText(model);
  };
  await choose("large-2", "低");
  expect((await say("主对话里问")).at(-1)).toMatchObject({ model: "large-2", reasoning_effort: "low" });

  await page.goto(`${empty.url}/#/new`);
  await choose("small-1", "高");
  const box = main(page).getByRole("textbox");
  await box.fill("新任务里问");
  await box.press("Enter");
  await page.waitForURL(/#\/t\//);
  await expect(main(page).locator(".say").getByText(/^收到：.*新任务里问/)).toBeVisible();
  // Naming the task is a call of its own, without a strength.
  expect(asked("新任务里问").filter((a) => a.reasoning_effort === "high").map((a) => a.model)).toContain("small-1");

  // One that refuses the strength still answers, with a lower one.
  await choose("large-2", "最高");
  const calls = await say("任务中途问");
  expect(calls[0]).toMatchObject({ model: "large-2", reasoning_effort: "max" });
  expect(calls.at(-1)).toMatchObject({ model: "large-2", reasoning_effort: "xhigh" });
  await expect(side(page)).toBeVisible();
});
