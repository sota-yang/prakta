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

test("an address, a key and a model lead to a working chat, every question skipped", async ({ page }) => {
  await login(page, "", empty);
  await expect(main(page).getByRole("heading", { name: "先给它接上模型" })).toBeVisible();
  const fields = main(page).locator("form input");
  await fields.first().fill(relay.url);
  await fields.last().fill("sk-wrong");
  await main(page).getByRole("button", { name: "接上" }).click();
  await expect(main(page).getByRole("alert")).toContainText("密钥不对");
  await fields.last().fill(KEY);
  await main(page).getByRole("button", { name: "接上" }).click();

  await expect(main(page).getByRole("heading", { name: "接好了，先用哪个模型？" })).toBeVisible();
  await expect(main(page).getByRole("radio")).toHaveCount(MODELS.length);
  await main(page).getByRole("radio", { name: "small-1" }).click();
  await main(page).getByRole("button", { name: "就用它" }).click();
  await main(page).getByRole("button", { name: "后面都跳过" }).click();

  const box = main(page).getByRole("textbox", { name: "跟主 Bot 说" });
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
