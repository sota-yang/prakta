import fs from "node:fs";
import path from "node:path";
import { expect, login, main, side, test } from "./fixtures";

// The demo world served by scripts/e2e-real-server.sh. Once seeding is over the
// replay model answers each agent with its canned reply. Tests run in file order
// on one server; the ask test answers an ask, so it runs last.
const world = JSON.parse(
  fs.readFileSync(path.resolve(import.meta.dirname, "../../../examples/demo-world/world.json"), "utf8"),
) as { canned_replies: Record<string, string> };

const openAsks = (page: Parameters<typeof main>[0]) => main(page).locator(".item:not(.gone)");

test("log in with the owner token and see asks waiting on the overview", async ({ page }) => {
  await login(page);
  await expect(openAsks(page).first()).toBeVisible();
  await expect(openAsks(page).first().getByRole("button").first()).toBeVisible();
  await expect(page).toHaveTitle(/^\(\d+\) Prakta$/);
});

test("a message to 我的助理 gets a reply without reload", async ({ page }) => {
  await login(page);
  await side(page).getByText("我的助理", { exact: true }).click();
  const composer = main(page).getByRole("textbox", { name: "给我的助理发消息…" });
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

test("new tasks with the same agent are separate sessions", async ({ page }) => {
  await login(page);
  const placeholder = "输入要做的事，例如：在额度页加一行，显示下次重置时间";
  const taskA = `任务甲 ${Date.now()}`;
  const taskB = `任务乙 ${Date.now()}`;

  await page.goto("/#/new?who=main");
  const newv = page.locator(".newv");
  await newv.getByText("我的助理").first().waitFor();
  const boxA = page.getByPlaceholder(placeholder);
  await boxA.waitFor();
  await boxA.fill(taskA);
  await boxA.press("Enter");
  await page.waitForURL(/#\/s\/task-main-/);
  const idA = new URL(page.url()).hash.split("#/s/")[1]!;
  await expect(main(page).getByText(taskA, { exact: true }).first()).toBeVisible();

  await page.goto("/#/new?who=main");
  await page.locator(".newv").getByText("我的助理").first().waitFor();
  const boxB = page.getByPlaceholder(placeholder);
  await boxB.waitFor();
  await boxB.fill(taskB);
  await boxB.press("Enter");
  await page.waitForURL(/#\/s\/task-main-/);
  const idB = new URL(page.url()).hash.split("#/s/")[1]!;
  expect(idA).not.toBe(idB);

  // Each task keeps its own first message when revisited.
  await page.goto(`/#/s/${idA}`);
  await expect(main(page).getByText(taskA, { exact: true }).first()).toBeVisible();
  await expect(main(page).getByText(taskB, { exact: true })).toHaveCount(0);
  await page.goto(`/#/s/${idB}`);
  await expect(main(page).getByText(taskB, { exact: true }).first()).toBeVisible();
});

test("a worker session opens a changed file's diff in a tab", async ({ page }) => {
  await login(page);
  await side(page).getByText("fix-502", { exact: true }).first().click();
  await expect(main(page).locator(".ws-bar")).toContainText("fix-502");
  const pane = page.locator("#rp");
  // The changes tab is the branch_panels plugin's panel.
  await expect(pane.locator(".rtab.on")).toHaveText("改动");
  await pane.getByRole("button").filter({ hasText: "seed-changes/fix-502.md" }).click();
  await expect(page.locator("#tabs").getByText("fix-502.md 的改动")).toBeVisible();
  await expect(main(page)).toContainText("seed-changes/fix-502.md");
  await expect(main(page).getByText(/^@@ -\d+(,\d+)? \+\d+(,\d+)? @@/).first()).toBeVisible();
});

test("a project added from the tree's + shows in the tree", async ({ page }) => {
  await login(page);
  await side(page).getByRole("button", { name: "添加项目" }).click();
  await expect(main(page).getByRole("heading", { name: "添加项目" })).toBeVisible();
  const name = `smoke-${Date.now().toString(36)}`;
  await main(page).getByLabel("项目的路径、git 地址或名字").fill(name);
  await main(page).getByRole("button", { name: "添加", exact: true }).click();
  await expect(side(page).getByText(name, { exact: true })).toBeVisible();
  // Straight on to a worker in it, on a new branch.
  await expect(main(page).getByRole("button", { name: "分支" })).toContainText("新分支");
});

test("a worker session's terminal is a shell in its worktree", async ({ page }) => {
  await login(page);
  await side(page).getByText("fix-502", { exact: true }).first().click();
  const pane = page.locator("#rp");
  await pane.getByRole("button", { name: "终端", exact: true }).click();
  const screen = pane.locator(".bterm .xterm-rows");
  await expect(pane.locator(".bterm")).toHaveAttribute("data-state", "open");
  await pane.locator(".bterm .xterm").click();
  await page.keyboard.type("echo wt-$((6*7)) && pwd");
  await page.keyboard.press("Enter");
  await expect(screen).toContainText("wt-42");
  await expect(screen).toContainText("fix-502");
});

test("workspace axis: run-bearing branches are named, base checkout tagged, one identity header", async ({ page }) => {
  await login(page);
  const rail = side(page);
  // A finished run's branch stays named in the rail instead of hiding in a count bucket.
  await expect(rail.getByText("fix-502", { exact: true }).first()).toBeVisible();
  // The synthetic base-checkout workspace is present and tagged.
  await expect(rail.locator(".base-tag", { hasText: "本地" }).first()).toBeVisible();

  await rail.locator(".row.wt", { hasText: "fix-502" }).first().click();
  const pane = page.locator("#rp");
  await expect(pane.locator(".rtabs")).toBeVisible();
  // The right pane no longer repeats the centre's project/branch identity bar.
  await expect(pane.locator(".rctx")).toHaveCount(0);
  // The workspace has one header row and names its branch once.
  await expect(main(page).locator(".ws-bar")).toHaveCount(1);
  // An untitled workspace shows its branch as the title; a titled one as secondary text.
  await expect(main(page).locator(".ws-bar")).toContainText("fix-502");
  await expect(main(page).locator(".chead")).not.toContainText("fix-502");
});

test("answering an ask on the overview takes it off 待处理", async ({ page }) => {
  await login(page);
  await expect(openAsks(page).first()).toBeVisible();
  const before = await openAsks(page).count();
  await expect(page).toHaveTitle(`(${before}) Prakta`);

  const ask = openAsks(page).filter({ hasText: "这样回客户甲？" });
  await ask.getByRole("button", { name: /不回/ }).click();

  await expect(openAsks(page).filter({ hasText: "这样回客户甲？" })).toHaveCount(0);
  await expect(main(page).locator(".item.gone")).toContainText("不回");
  await expect(openAsks(page)).toHaveCount(before - 1);
  await expect(page).toHaveTitle(before > 1 ? `(${before - 1}) Prakta` : "Prakta");
  await expect(page.getByRole("button", { name: new RegExp(`^${before - 1}\\s*(个)?待处理`) })).toBeVisible();
});
