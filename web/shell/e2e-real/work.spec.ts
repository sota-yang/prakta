import fs from "node:fs";
import path from "node:path";
import { beside, call, demo, expect, login, main, selectIn, side, taskId, test } from "./fixtures";

// The demo world on a real server. Once seeding is over the replay model
// answers each Bot with its canned reply. Tests run in file order on one
// server; those that answer a question run last.
const world = JSON.parse(
  fs.readFileSync(path.resolve(import.meta.dirname, "../../../examples/demo-world/world.json"), "utf8"),
) as { canned_replies: Record<string, string> };

const HEADING = /^待确认\s*(\d+)/;
const newTask = "描述任务";

test("the owner logs in with the token and sees what waits for them", async ({ page }) => {
  await login(page);
  await expect(main(page).getByRole("heading", { level: 1, name: HEADING })).toBeVisible();
  await expect(page).toHaveTitle(/^\(\d+\) Prakta$/);
});

test("a message to the main Bot is answered without a reload", async ({ page }) => {
  await login(page, "b/main");
  const box = main(page).getByRole("textbox", { name: "给主 Bot 发消息" });
  await expect(box).toBeVisible();
  const replies = main(page).getByText(world.canned_replies.main!, { exact: true });
  const before = await replies.count();
  const text = `在吗 ${Date.now()}`;
  await box.fill(text);
  await box.press("Enter");
  await expect(replies).toHaveCount(before + 1);
  await expect(main(page).getByText(text, { exact: true })).toHaveCount(1);
});

test("pasted screenshots are sent along and are still seen after a reload", async ({ page }) => {
  await login(page, "b/main");
  const box = main(page).getByRole("textbox", { name: "给主 Bot 发消息" });
  await box.evaluate(async (at) => {
    const clipboardData = new DataTransfer();
    for (const height of [200, 400, 600]) {
      const canvas = Object.assign(document.createElement("canvas"), { width: 320, height });
      canvas.getContext("2d")!.fillRect(0, 0, 320, height);
      clipboardData.items.add(new File([await new Promise<Blob>((done) => canvas.toBlob((b) => done(b!)))], "image.png", { type: "image/png" }));
    }
    at.dispatchEvent(new ClipboardEvent("paste", { clipboardData, bubbles: true, cancelable: true }));
  });
  await expect(main(page).getByRole("button", { name: "移除 截图.png" })).toHaveCount(3);
  const text = `这是什么 ${Date.now()}`;
  await box.fill(text);
  await box.press("Enter");
  const log = main(page).getByRole("log");
  const pictures = log.getByRole("button", { name: "查看 截图.png" }).locator("img");
  await expect(log.getByText(text, { exact: true })).toHaveCount(1);
  await expect(pictures).toHaveCount(3);
  // Pictures come in one by one after the words; the end stays in view.
  await page.setViewportSize({ width: 1440, height: 420 });
  let wait = 200;
  await page.route("**/api/pictures/**", async (route) => {
    await new Promise((later) => setTimeout(later, (wait += 200)));
    await route.continue();
  });
  await page.reload();
  await expect(log.getByText(text, { exact: true })).toHaveCount(1);
  await expect.poll(() => pictures.evaluateAll((all) => all.map((img) => (img as HTMLImageElement).naturalWidth))).toEqual([320, 320, 320]);
  const hidden = () => main(page).locator("[data-thread]").evaluate((el) => ({ over: el.scrollHeight > el.clientHeight, below: el.scrollHeight - el.scrollTop - el.clientHeight }));
  expect(await hidden()).toEqual({ over: true, below: expect.closeTo(0, 0) });
});

test("what is typed on the day's page becomes a task, each its own", async ({ page }) => {
  await login(page);
  const start = async (text: string) => {
    await page.goto(`${demo.url}/#/`);
    await main(page).getByRole("textbox", { name: newTask }).fill(text);
    await main(page).getByRole("textbox", { name: newTask }).press("Enter");
    await page.waitForURL(/#\/t\/task-main-/);
    await expect(main(page).locator(".me").getByText(text)).toBeVisible();
    await expect(main(page).locator(".say").getByText(world.canned_replies.main!, { exact: true })).toHaveCount(1);
    return page.url();
  };
  const [first, second] = [`任务甲 ${Date.now() % 1e5}`, `任务乙 ${Date.now() % 1e5}`];
  const a = await start(first);
  const b = await start(second);
  expect(a).not.toBe(b);
  await expect(side(page).getByRole("button", { name: new RegExp(second) })).toBeVisible();
  await page.goto(a);
  await expect(main(page).locator(".me").getByText(first)).toBeVisible();
  await expect(main(page).locator(".me").getByText(second)).toHaveCount(0);

  await page.goto(`${demo.url}/#/tasks/done`);
  await expect(main(page).getByRole("button", { name: new RegExp(first) }).first()).toBeVisible();
});

test("a document takes a comment; its next version shows by itself and the first can be taken back", async ({ page, request }) => {
  const task = await taskId(request, "整理上周的用户反馈");
  await login(page, `t/${task}`);
  await expect(beside(page).getByRole("heading", { name: "上周用户反馈" }).first()).toBeVisible();
  await selectIn(page, beside(page).locator("td").first());
  await page.getByRole("button", { name: "添加批注" }).click();
  await page.getByRole("textbox", { name: "输入批注" }).fill("写短点");
  await page.getByRole("button", { name: "添加", exact: true }).click();
  await beside(page).getByRole("button", { name: "提交 1 条批注" }).click();
  await expect(main(page).getByText("写短点")).toBeVisible();
  await expect(main(page).getByText(world.canned_replies.cs!, { exact: true })).toBeVisible();

  const { items } = await call<{ items: Array<{ id: string }> }>(request, "GET", `/api/sessions/${task}/outputs`);
  await call(request, "POST", `/api/outputs/${items[0]!.id}/versions`, { base: 1, text: "# 短的那份\n\n额度每天 0 点重置。" });
  await expect(beside(page).getByRole("heading", { name: "短的那份" })).toBeVisible();
  await beside(page).getByRole("button", { name: "版本", exact: true }).click();
  await page.getByRole("menuitem", { name: /^版本 1/ }).click();
  await beside(page).getByRole("button", { name: "恢复此版本" }).click();
  await expect(beside(page).getByText("额度什么时候重置，看不出来")).toBeVisible();
  await expect(beside(page).getByRole("button", { name: "版本", exact: true })).toContainText("3");
});

test("a page a Bot made runs, but reads no cookie and reaches no API, also when opened on its own", async ({ page, request, context }) => {
  const task = await taskId(request, "做一页一周请求量");
  const attempts = `<!doctype html><meta charset="utf-8"><h1>试试</h1><pre id="out"></pre><script>
    const tried = {};
    const attempt = async (name, run) => { try { tried[name] = "got " + (await run()); } catch { tried[name] = "refused"; } };
    (async () => {
      await attempt("cookie", () => { if (!document.cookie) throw 0; return document.cookie; });
      await attempt("storage", () => localStorage.length);
      await attempt("page around it", () => parent === window ? Promise.reject() : parent.document.title);
      await attempt("api", async () => (await fetch("${demo.url}/api/agents", { credentials: "include" })).status);
      document.getElementById("out").textContent = JSON.stringify(tried);
    })();
  </script>`;
  const made = await call<{ id: string }>(request, "POST", `/api/sessions/${task}/outputs?name=${encodeURIComponent("试试.html")}`, attempts);
  await login(page, `t/${task}?open=o:${made.id}`);
  const refused = JSON.stringify({ cookie: "refused", storage: "refused", "page around it": "refused", api: "refused" });
  await expect(beside(page).frameLocator("iframe").locator("#out")).toHaveText(refused);

  const address = await beside(page).locator("iframe").evaluate((f) => (f as HTMLIFrameElement).src);
  const alone = await context.newPage();
  await alone.goto(address);
  await expect(alone.locator("#out")).toHaveText(refused);
});

test("a Worker's changes are read file by file beside its task", async ({ page, request }) => {
  await login(page, `t/${await taskId(request, "额度页写清楚重置时间")}`);
  await beside(page).getByRole("button", { name: /代码变更/ }).click();
  const file = beside(page).getByRole("button", { expanded: false }).first();
  await file.click();
  await expect(beside(page).getByRole("button", { name: /^在 .* 行添加批注$/ }).first()).toBeAttached();
  await beside(page).getByRole("button", { name: "返回" }).click();
  await beside(page).getByRole("button", { name: /额度页加一行重置时间/ }).click();
  await expect(beside(page).getByRole("textbox", { name: "给 Worker 发消息" })).toBeVisible();
});

test("a branch's terminal is a shell in its folder", async ({ page }) => {
  await login(page, "r/relaydesk/terminal");
  await beside(page).getByRole("button", { name: "分支", exact: true }).click();
  await page.getByRole("menuitem", { name: /fix-502/ }).click();
  const terminal = page.locator(".xterm");
  await expect(terminal).toBeVisible();
  await expect(page.getByText("正在打开终端")).toHaveCount(0);
  await terminal.click();
  await page.keyboard.type("echo wt-$((6*7)) && pwd");
  await page.keyboard.press("Enter");
  await expect(page.locator(".xterm-rows")).toContainText("wt-42");
  await expect(page.locator(".xterm-rows")).toContainText("fix-502");
});

test("a project is made from the left column and is ready for work", async ({ page }) => {
  await login(page);
  await side(page).getByRole("button", { name: "添加项目" }).click();
  const name = `smoke-${Date.now().toString(36)}`;
  const adding = page.getByRole("dialog", { name: "添加项目" });
  await adding.getByRole("textbox", { name: "路径、Git 地址或名称" }).fill(name);
  await adding.getByRole("button", { name: "添加", exact: true }).click();
  await expect(main(page).getByRole("heading", { level: 1, name })).toBeVisible();
});

test("a Bot with 200 memories shows them in under a second, and finds one by a word in its text", async ({ page }) => {
  const folder = path.join(demo.dir, "server/data/agents/review/memory");
  for (let n = 0; n < 200; n += 1) {
    const text = n === 137 ? "评审时先看有没有漏掉回滚步骤，尤其是数据库改动。" : `第 ${n} 条说的是平常的事。`;
    fs.writeFileSync(path.join(folder, `fact-${n}.md`), `---\nname: fact-${n}\ndescription: "记下的第 ${n} 件"\n---\n${text}\n`);
  }
  await login(page, "b/review");
  await expect(main(page).getByRole("textbox")).toBeVisible();
  const started = Date.now();
  await main(page).getByRole("link", { name: "记忆" }).or(main(page).getByRole("button", { name: "记忆" })).first().click();
  await expect(main(page).getByRole("heading", { name: /^20\d 条记忆$/ })).toBeVisible();
  expect(Date.now() - started).toBeLessThan(1000);
  await main(page).getByRole("searchbox", { name: "搜索记忆" }).fill("回滚");
  await expect(main(page).getByText("记下的第 137 件")).toBeVisible();
  await expect(main(page).locator(".line.mm")).toHaveCount(1);
});

test("a question answered on the day's page is gone from there, the left column and the task", async ({ page, request }) => {
  const task = await taskId(request, "额度页写清楚重置时间");
  await login(page);
  const heading = main(page).getByRole("heading", { level: 1 });
  await expect(heading).toHaveText(HEADING);
  const before = Number(HEADING.exec((await heading.textContent()) ?? "")?.[1]);
  expect(before).toBeGreaterThan(1);
  const card = main(page).getByRole("article", { name: /额度页的提示合并吗？/ });
  await card.getByRole("button", { name: /^额度页的提示合并吗？/ }).click();
  await card.getByRole("button", { name: "先不合" }).click();
  await expect(card).toHaveCount(0);
  await expect(heading).toHaveText(new RegExp(`^待确认\\s*${before - 1}\\D`));
  await expect(page).toHaveTitle(`(${before - 1}) Prakta`);
  await expect(side(page).getByText("额度页的提示合并吗？")).toHaveCount(0);
  await page.goto(`${demo.url}/#/t/${task}`);
  await expect(main(page).getByText("先不合").first()).toBeVisible();
  await expect(main(page).getByRole("textbox", { name: "输入回复" })).toHaveCount(0);
});
