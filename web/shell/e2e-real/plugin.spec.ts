import fs from "node:fs";
import path from "node:path";
import { beside, call, demo, expect, login, main, side, taskId, test } from "./fixtures";

// A plugin the server and the shell have never heard of brings a view, an
// action, an event and an opener, and all four show.
test("a plugin put into the plugins folder shows everything it brings", async ({ page, request }) => {
  fs.cpSync(path.join(import.meta.dirname, "sample-plugin"), path.join(demo.dir, "server/data/plugins/sample"), { recursive: true });
  await call(request, "POST", "/api/plugins/sample/reload");

  await login(page, "plugins/sample");
  await expect(main(page).getByRole("heading", { name: "借书单" })).toBeVisible();
  await main(page).getByRole("button", { name: "启用", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "启用" }).click();
  await expect(main(page).getByRole("button", { name: "停用" })).toBeVisible();

  // The event: a rule on it, made from the plugin's own page.
  await expect(main(page).getByText("借了一本书")).toBeVisible();
  await main(page).getByRole("button", { name: "添加自动化" }).click();
  const rule = page.getByRole("dialog");
  await rule.getByRole("textbox", { name: "执行内容" }).fill("提醒我两周后还");
  await rule.getByRole("button", { name: "保存" }).click();
  await expect(rule).toHaveCount(0);

  // The view, on the day's page and as a page of its own, and the action it offers.
  await page.goto(`${demo.url}/#/`);
  await expect(main(page).getByText("借着的书")).toBeVisible();
  await side(page).getByRole("button", { name: "借着的书" }).click();
  await main(page).getByRole("button", { name: "借一本" }).click();
  await page.getByRole("dialog").getByRole("textbox", { name: "书名" }).fill("海边的卡夫卡");
  await page.getByRole("dialog").getByRole("button", { name: "借一本" }).click();
  await expect(main(page).getByText("海边的卡夫卡")).toBeVisible();
  // What it reported opened a task, named after it.
  await side(page).getByRole("button", { name: /海边的卡夫卡/ }).click();
  await expect(main(page).getByText(/提醒我两周后还/).first()).toBeVisible();

  // The action, for one Bot and not for another.
  await page.goto(`${demo.url}/#/b/main/tools`);
  await expect(main(page).getByText("借书单")).toBeVisible();

  // The opener: its kind of file is shown its way, though it is plain text.
  const task = await taskId(request, "做一页一周请求量");
  const made = await call<{ id: string }>(request, "POST", `/api/sessions/${task}/outputs?name=list.book`, "第一章\n第二章");
  await page.goto(`${demo.url}/#/t/${task}?open=o:${made.id}`);
  const chapter = beside(page).getByRole("region", { name: "第 2 页：第二章" });
  await expect(chapter).toBeVisible();
  // With the picture the opener drew for it.
  await expect.poll(() => chapter.locator("img").evaluate((img: HTMLImageElement) => img.naturalWidth)).toBe(160);

  // Switched off, all of it is gone.
  await page.goto(`${demo.url}/#/plugins/sample`);
  await main(page).getByRole("button", { name: "停用" }).click();
  await expect(side(page).getByRole("button", { name: "借着的书" })).toHaveCount(0);
});
