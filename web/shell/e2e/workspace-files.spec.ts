import { expect, test, type Page } from "@playwright/test";

// Workspace files UX in mock mode: CodeMirror preview, preview/pinned tabs,
// Ctrl+P quick open, and the right pane staying open when a file opens.

const main = (page: Page) => page.locator('[data-pane="main"]');
const pane = (page: Page) => page.locator("#rp");

test("opening a file from the tree keeps the pane and shows a highlighted editor", async ({ page }) => {
  await page.goto("/#/s/w502?pane=files");
  await expect(pane(page).locator(".ptree")).toBeVisible();

  // The demo tree has relay/forward.py under the open relay folder.
  await pane(page).getByText("forward.py", { exact: true }).first().click();

  await expect(page).toHaveURL(/#\/wf\/relaydesk\/fix-502\/relay\/forward\.py/);
  const editor = main(page).locator(".cm-editor").first();
  await expect(editor).toBeVisible();
  await expect(editor.locator(".cm-content")).toContainText("async def forward");
  // CM tokenizes into spans (highlighting is asserted more deeply in vitest).
  await expect(editor.locator(".cm-content .cm-line span").first()).toBeTruthy();
  // The right pane did not disappear (the old file-open bug).
  await expect(pane(page).locator(".rtabs")).toBeVisible();
  await expect(pane(page).locator(".rtab", { hasText: "文件" })).toBeVisible();
});

test("single-click opens an italic preview tab; double-click pins it", async ({ page }) => {
  await page.goto("/#/s/w502?pane=files");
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
  await page.goto("/#/s/w502?pane=files");
  await pane(page).getByText("forward.py", { exact: true }).first().click();
  const content = main(page).locator(".cm-content").first();
  await expect(content).toContainText("async def forward");

  await content.fill("");
  await expect(main(page).getByRole("button", { name: "保存" })).toBeVisible();
  await page.locator("#tabs .tab", { hasText: "总览" }).click();
  await page.locator("#tabs .tab", { hasText: "forward.py" }).click();

  await expect(main(page).getByRole("button", { name: "保存" })).toBeVisible();
  await expect(content).toHaveText("");
});

test("closing a dirty file tab asks before discarding the buffer", async ({ page }) => {
  await page.goto("/#/s/w502?pane=files");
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
  await page.goto("/#/s/w502?pane=files");
  await expect(pane(page).locator(".ptree")).toBeVisible();
  await pane(page).getByText("forward.py", { exact: true }).first().click();
  await expect(main(page).locator(".cm-editor")).toBeVisible();

  const switcher = page.getByLabel("已打开的工作");
  await expect(switcher).toBeVisible();
  await switcher.selectOption("home");
  await expect(page.locator(".ov")).toBeVisible();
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

test("line comments across files are sent as one worker review", async ({ page }) => {
  await page.goto("/#/wd/relaydesk/fix-502");
  await expect(page.locator(".diffs")).toBeVisible();
  const forwardLine = page.locator('.diff-review-add[aria-label^="在 relay/forward.py"]').first();
  await expect(forwardLine).toBeVisible();
  await forwardLine.click();
  const comment = page.getByPlaceholder("输入批注…");
  await comment.fill("给重试上限补一个回归测试");
  await page.getByRole("button", { name: "加入反馈" }).click();

  const configLine = page.locator('.diff-review-add[aria-label^="在 relay/config.py"]').first();
  await configLine.scrollIntoViewIfNeeded();
  await configLine.click();
  await comment.fill("超时默认值保持 30 秒");
  await page.getByRole("button", { name: "加入反馈" }).click();

  const requestPromise = page.waitForRequest(
    (request) => request.method() === "POST" && /\/api\/sessions\/.*\/messages$/.test(request.url()),
  );
  await page.getByRole("button", { name: "发送 2 条反馈" }).click();
  const request = await requestPromise;
  const body = request.postDataJSON() as { text: string };
  expect(body.text).toContain("relay/forward.py");
  expect(body.text).toContain("relay/config.py");
  expect(body.text).toContain("给重试上限补一个回归测试");
  expect(body.text).toContain("超时默认值保持 30 秒");
  await expect(page.getByRole("button", { name: /发送 .* 条反馈/ })).toHaveCount(0);
});

test("the line review composer fits a phone viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/#/wd/relaydesk/fix-502");
  await expect(page.locator(".diffs")).toBeVisible();
  await page.locator('.diff-review-add[aria-label^="在 relay/forward.py"]').first().click();
  const box = page.getByRole("textbox", { name: /relay\/forward\.py .* 行的批注/ });
  await expect(box).toBeVisible();
  await box.fill("窄屏也要能写批注");
  await page.getByRole("button", { name: "加入反馈" }).click();
  const send = page.getByRole("button", { name: "发送 1 条反馈" });
  await expect(send).toBeInViewport();
  const composer = await page.locator(".review-composer").boundingBox();
  expect(composer).not.toBeNull();
  expect(composer!.x).toBeGreaterThanOrEqual(0);
  expect(composer!.x + composer!.width).toBeLessThanOrEqual(390);
});

test("Ctrl+P quick-opens a workspace file", async ({ page }) => {
  await page.goto("/#/w/relaydesk/fix-502");
  // Wait for the shell and its global key listener to be attached.
  await expect(page.locator("#tabs")).toBeVisible();
  await page.waitForTimeout(200);
  await page.keyboard.press("Control+p");
  const pal = page.locator(".pal");
  await expect(pal).toBeVisible();
  await pal.locator("input").fill("forward");
  await expect(pal.locator(".it", { hasText: "forward.py" }).first()).toBeVisible();
  await pal.locator(".it", { hasText: "forward.py" }).first().click();
  await expect(page).toHaveURL(/#\/wf\/.*forward\.py/);
  await expect(main(page).locator(".cm-editor")).toBeVisible();
});
