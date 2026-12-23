import fs from "node:fs";
import path from "node:path";
import type { Page } from "@playwright/test";
import { expect, login, main, side, test } from "./fixtures";

// The demo world served by scripts/e2e-real-server.sh. Once seeding is over the
// replay model answers each agent with its canned reply. Tests run in file order
// on one server; the ask test answers an ask, so it runs last.
const world = JSON.parse(
  fs.readFileSync(path.resolve(import.meta.dirname, "../../../examples/demo-world/world.json"), "utf8"),
) as { canned_replies: Record<string, string> };

const openAsks = (page: Page) => main(page).getByRole("region", { name: "需要你", exact: true }).locator(".ask");
const newText = (page: Page) => main(page).getByRole("textbox", { name: "说说要做什么" });
const pane = (page: Page) => page.locator("#rp");

/** Switches with the sidebar's own control; the choice is the server's, so later tests start from it. */
async function useMode(page: Page, name: "普通" | "专业") {
  const button = side(page).getByRole("group", { name: "界面模式" }).getByRole("button", { name });
  await button.click();
  await expect(button).toHaveAttribute("aria-pressed", "true");
}

test("log in with the owner token and see what waits on the home page", async ({ page }) => {
  await login(page);
  await expect(openAsks(page).first().getByRole("button").first()).toBeVisible();
  await expect(page).toHaveTitle(/^\(\d+\) Prakta$/);
});

test("a message to 我的助理 gets a reply without reload", async ({ page }) => {
  await login(page);
  await side(page).getByText("我的助理", { exact: true }).click();
  const composer = main(page).getByRole("textbox", { name: "给「我的助理」发消息" });
  await expect(composer).toBeVisible();
  await expect(main(page).getByText("第 3 条细说下", { exact: true })).toBeVisible();
  const replies = main(page).getByText(world.canned_replies.main!, { exact: true });
  const before = await replies.count();

  const text = `冒烟测试 ${Date.now()}`;
  await composer.fill(text);
  await composer.press("Enter");
  // Once: the optimistic bubble gives way to the server's entry.
  await expect(main(page).getByText(text, { exact: true })).toHaveCount(1);
  await expect(replies).toHaveCount(before + 1);
});

test("new tasks with the same assistant are separate conversations", async ({ page }) => {
  await login(page);
  const start = async (text: string) => {
    await page.goto("/#/?who=main");
    await expect(main(page).getByTitle("交给谁")).toHaveText("我的助理");
    await newText(page).fill(text);
    await newText(page).press("Enter");
    await page.waitForURL(/#\/s\/task-main-/);
    await expect(main(page).getByText(text, { exact: true }).first()).toBeVisible();
    return new URL(page.url()).hash;
  };
  const taskA = `任务甲 ${Date.now()}`;
  const taskB = `任务乙 ${Date.now()}`;
  const a = await start(taskA);
  const b = await start(taskB);
  expect(a).not.toBe(b);

  // Each keeps its own first message when revisited.
  await page.goto(`/${a}`);
  await expect(main(page).getByText(taskA, { exact: true }).first()).toBeVisible();
  await expect(main(page).getByText(taskB, { exact: true })).toHaveCount(0);
});

test("without a usable model the owner's assistant would take it; a project hands it to a coding agent on its own branch", async ({ page }) => {
  await login(page);
  // The replay model's canned reply names nobody.
  await newText(page).fill("修一下超时报错");
  await expect(main(page).getByTitle("交给谁")).toHaveText("自动 · 我的助理");

  await page.goto("/#/?project=relaydesk");
  await expect(main(page).getByTitle("交给谁")).toHaveText("自动 · Claude Code");
  const text = `修一下超时报错 ${Date.now()}`;
  await newText(page).fill(text);
  await newText(page).press("Enter");
  await page.waitForURL(/#\/w\/relaydesk\/work-/);
  await expect(main(page).locator(".me")).toContainText(text);
  await expect(main(page).getByText(world.canned_replies.cc!, { exact: true })).toBeVisible();
});

test("a coding conversation's changes open beside it, file by file", async ({ page }) => {
  await login(page);
  await side(page).getByText("fix-502", { exact: true }).click();
  await expect(main(page).getByRole("heading", { level: 1 })).toHaveText("fix-502");
  await main(page).getByRole("button", { name: /^改动/ }).click();
  await expect(pane(page).getByRole("tab", { selected: true })).toHaveText("改动");
  const file = pane(page).locator('[data-path="seed-changes/fix-502.md"]');
  await file.getByRole("button", { expanded: false }).click();
  await expect(file.getByText(/^第 \d+ 行起/).first()).toBeVisible();
  // Simple mode leaves out what only makes sense to someone who works with git.
  await expect(pane(page).getByRole("tab", { name: "终端" })).toHaveCount(0);
});

test("pro mode: work by project, with its branches and the owner's checkout", async ({ page }) => {
  await login(page);
  await useMode(page, "专业");
  await side(page).getByRole("group", { name: "分组方式" }).getByRole("button", { name: "项目" }).click();
  const group = side(page).getByRole("region", { name: "relaydesk", exact: true });
  await group.getByText("fix-502", { exact: true }).first().click();
  await expect(main(page).getByText("relaydesk / fix-502")).toBeVisible();
  // One header names the workspace, and the panel does not repeat whose it is.
  await expect(main(page).getByRole("heading", { level: 1 })).toHaveCount(1);
  await expect(pane(page).locator(".rctx")).toHaveCount(0);
});

test("a project added from the list is ready for a first conversation", async ({ page }) => {
  await login(page);
  await useMode(page, "专业");
  await side(page).getByRole("group", { name: "分组方式" }).getByRole("button", { name: "项目" }).click();
  await side(page).getByRole("button", { name: "添加项目" }).click();
  await expect(main(page).getByRole("heading", { name: "要添加哪个项目？" })).toBeVisible();
  const name = `smoke-${Date.now().toString(36)}`;
  await main(page).getByLabel("项目的路径、git 地址或名字").fill(name);
  await main(page).getByRole("button", { name: "添加", exact: true }).click();
  await expect(main(page).getByTitle("在哪个项目里做")).toHaveText(name);
  await expect(main(page).getByTitle("在哪个分支上做")).toHaveText("新分支");
});

test("a coding conversation's terminal is a shell in its worktree", async ({ page }) => {
  await login(page);
  await useMode(page, "专业");
  await page.goto("/#/w/relaydesk/fix-502?pane=term");
  const screen = pane(page).locator(".bterm .xterm-rows");
  await expect(pane(page).locator(".bterm")).toHaveAttribute("data-state", "open");
  await pane(page).locator(".bterm .xterm").click();
  await page.keyboard.type("echo wt-$((6*7)) && pwd");
  await page.keyboard.press("Enter");
  await expect(screen).toContainText("wt-42");
  await expect(screen).toContainText("fix-502");
});

test("the mode is kept by the server, and simple mode comes back the same way", async ({ page }) => {
  await login(page);
  await expect(page.locator("#tabs [role=tab]").first()).toBeVisible();
  await useMode(page, "普通");
  await expect(page.locator("#tabs [role=tab]")).toHaveCount(0);
});

test("answering a question on the home page takes it off 需要你", async ({ page }) => {
  await login(page);
  await expect(openAsks(page).first()).toBeVisible();
  const before = await openAsks(page).count();
  await expect(page).toHaveTitle(`(${before}) Prakta`);

  const ask = openAsks(page).filter({ hasText: "这样回客户甲？" });
  await ask.getByRole("button", { name: /不回/ }).click();

  await expect(ask).toHaveCount(0);
  await expect(openAsks(page)).toHaveCount(before - 1);
  await expect(page).toHaveTitle(before > 1 ? `(${before - 1}) Prakta` : "Prakta");
});
