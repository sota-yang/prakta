import { expect, test, type Page } from "@playwright/test";

// Workspace files in mock mode: the CodeMirror view, pro mode's preview and
// pinned tabs, Ctrl+P quick open, and comments on changed lines.

const main = (page: Page) => page.locator('[data-pane="main"]');
const pane = (page: Page) => page.locator("#rp");

test("opening a file from the tree keeps the pane and shows a highlighted editor", async ({ page }) => {
  await page.goto("/#/s/w502?mode=pro&pane=files");
  await expect(pane(page).locator(".ptree")).toBeVisible();

  // The demo tree has relay/forward.py under the open relay folder.
  await pane(page).getByText("forward.py", { exact: true }).first().click();

  await expect(page).toHaveURL(/#\/wf\/relaydesk\/fix-502\/relay\/forward\.py/);
  const editor = main(page).locator(".cm-editor").first();
  await expect(editor).toBeVisible();
  await expect(editor.locator(".cm-content")).toContainText("async def forward");
  // CM tokenizes into spans (highlighting is asserted more deeply in vitest).
  await expect(editor.locator(".cm-content .cm-line span").first()).toBeTruthy();
  // The file list stays beside the file.
  await expect(pane(page).locator(".rtabs")).toBeVisible();
  await expect(pane(page).locator(".rtab", { hasText: "文件" })).toBeVisible();
});

test("single-click opens an italic preview tab; double-click pins it", async ({ page }) => {
  await page.goto("/#/s/w502?mode=pro&pane=files");
  await expect(pane(page).locator(".ptree")).toBeVisible();

  await pane(page).getByText("forward.py", { exact: true }).first().click();
  const previewTab = page.locator("#tabs .tab.preview", { hasText: "forward.py" });
  await expect(previewTab).toBeVisible();

  // Opening another file replaces the preview tab rather than stacking.
  await pane(page).getByText("config.py", { exact: true }).first().click();
  await expect(page.locator("#tabs .tab", { hasText: "config.py" })).toBeVisible();
  await expect(page.locator("#tabs .tab", { hasText: "forward.py" })).toHaveCount(0);

  // Double-click pins the current preview (italic class removed).
  await page.locator("#tabs .tab.preview", { hasText: "config.py" }).dblclick();
  await expect(page.locator("#tabs .tab.preview", { hasText: "config.py" })).toHaveCount(0);
});

test("an empty file draft survives switching to another tab and back", async ({ page }) => {
  await page.goto("/#/s/w502?mode=pro&pane=files");
  await pane(page).getByText("forward.py", { exact: true }).first().click();
  const content = main(page).locator(".cm-content").first();
  await expect(content).toContainText("async def forward");

  await content.fill("");
  await expect(main(page).getByRole("button", { name: "保存" })).toBeVisible();
  await page.locator("#tabs .tab", { hasText: "新对话" }).click();
  await page.locator("#tabs .tab", { hasText: "forward.py" }).click();

  await expect(main(page).getByRole("button", { name: "保存" })).toBeVisible();
  await expect(content).toHaveText("");
});

test("simple mode keeps an unsaved edit while other views are open, and in pro mode after", async ({ page }) => {
  await page.goto("/#/s/w502?pane=changes");
  await page.goto("/#/wf/relaydesk/fix-502/relay/forward.py");
  const content = main(page).locator(".cm-content").first();
  await content.fill("unsaved change");
  const side = page.locator("#side");
  await side.getByText("新对话", { exact: true }).click();
  await expect(page.getByRole("heading", { name: "今天要做什么？" })).toBeVisible();
  await page.goBack();
  await expect(content).toHaveText("unsaved change");
  await expect(main(page).getByRole("button", { name: "保存" })).toBeVisible();

  await side.getByRole("group", { name: "界面模式" }).getByRole("button", { name: "专业" }).click();
  await expect(page.locator("#tabs .tab", { hasText: "forward.py" })).toBeVisible();
  await expect(content).toHaveText("unsaved change");
});

test("simple mode names work by its title, not its branch", async ({ page }) => {
  await page.goto("/#/wd/relaydesk/fix-502");
  await expect(page.getByText("修上游超时引起的 502 的改动", { exact: true })).toBeVisible();
  await expect(page.getByText("fix-502")).toHaveCount(0);

  // Another conversation in the same place: what it can go on with is named the same way.
  await page.goto("/#/?project=relaydesk&branch=fix-502");
  await page.getByTitle("在哪个分支上做").click();
  await expect(page.getByRole("menuitem", { name: "修上游超时引起的 502" })).toBeVisible();
  await expect(page.getByText("fix-502")).toHaveCount(0);
});

test("closing a dirty file tab asks before discarding the buffer", async ({ page }) => {
  await page.goto("/#/s/w502?mode=pro&pane=files");
  await pane(page).getByText("forward.py", { exact: true }).first().click();
  const content = main(page).locator(".cm-content").first();
  await content.fill("unsaved change");

  await page.getByRole("button", { name: "关闭 forward.py" }).click();
  const dialog = page.getByRole("dialog", { name: "保存修改？" });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "取消" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator("#tabs .tab", { hasText: "forward.py" })).toBeVisible();

  await page.getByRole("button", { name: "关闭 forward.py" }).click();
  await dialog.getByRole("button", { name: "不保存" }).click();
  await expect(page.locator("#tabs .tab", { hasText: "forward.py" })).toHaveCount(0);
});

test("mobile open-work switcher and Back close the navigation drawer", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#/s/w502?mode=pro&pane=files");
  await expect(pane(page).locator(".ptree")).toBeVisible();
  await pane(page).getByText("forward.py", { exact: true }).first().click();
  await expect(main(page).locator(".cm-editor")).toBeVisible();

  const switcher = page.getByLabel("已打开的页面");
  await expect(switcher).toBeVisible();
  await switcher.selectOption("home");
  await expect(page.getByRole("heading", { name: "今天要做什么？" })).toBeVisible();
  await page.goBack();
  await expect(main(page).locator(".cm-editor")).toBeVisible();

  await page.getByRole("button", { name: "菜单" }).click();
  const sidebar = page.locator("#side");
  await expect(sidebar).toBeVisible();
  await page.goBack();
  await expect(sidebar).toHaveAttribute("aria-hidden", "true");
  await expect(sidebar).not.toBeInViewport();
  await expect(main(page).locator(".cm-editor")).toBeVisible();
});

test("comments on changed lines go out as one message, keeping what is still being typed", async ({ page }) => {
  await page.goto("/#/s/w502?pane=changes");
  const file = (path: string) => pane(page).locator(`[data-path="${path}"]`);
  await expect(file("relay/forward.py").locator(".difflines")).toBeVisible();
  // A click anywhere on the line opens the field under it.
  await file("relay/forward.py").locator(".ln.a .tx").first().click();
  const field = page.getByPlaceholder("这里想怎么改？");
  await field.fill("给重试上限补一个回归测试");
  await pane(page).getByRole("button", { name: "添加", exact: true }).click();

  await file("relay/config.py").getByRole("button", { expanded: false }).click();
  await file("relay/config.py").locator(".ln.a .tx").first().click();
  await field.fill("超时默认值保持 30 秒");

  const sent = page.waitForRequest((r) => r.method() === "POST" && /\/api\/sessions\/.*\/messages$/.test(r.url()));
  await pane(page).getByRole("button", { name: "发送 2 条意见" }).click();
  const { text } = (await sent).postDataJSON() as { text: string };
  for (const part of ["relay/forward.py", "relay/config.py", "给重试上限补一个回归测试", "超时默认值保持 30 秒"]) {
    expect(text).toContain(part);
  }
  await expect(pane(page).getByRole("button", { name: /^发送 .* 条意见$/ })).toHaveCount(0);
});

test("commenting on a line fits a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#/s/w502?pane=changes");
  await pane(page).locator(".ln.a .tx").first().click();
  const field = page.getByRole("textbox", { name: /^对 relay\/forward\.py .* 行的意见$/ });
  await field.fill("窄屏也要能写意见");
  await expect(field).toBeInViewport({ ratio: 1 });
  await pane(page).getByRole("button", { name: "添加", exact: true }).click();
  await expect(pane(page).getByRole("button", { name: "发送 1 条意见" })).toBeInViewport({ ratio: 1 });
});

test("Ctrl+P quick-opens a workspace file", async ({ page }) => {
  await page.goto("/#/w/relaydesk/fix-502");
  // The shell and its global key listener are up once the conversation shows.
  await expect(main(page).getByRole("heading", { level: 1 })).toBeVisible();
  await page.keyboard.press("Control+p");
  const pal = page.locator(".pal");
  await expect(pal).toBeVisible();
  await pal.locator("input").fill("forward");
  await expect(pal.locator(".it", { hasText: "forward.py" }).first()).toBeVisible();
  await pal.locator(".it", { hasText: "forward.py" }).first().click();
  await expect(page).toHaveURL(/#\/wf\/.*forward\.py/);
  await expect(main(page).locator(".cm-editor")).toBeVisible();
});
