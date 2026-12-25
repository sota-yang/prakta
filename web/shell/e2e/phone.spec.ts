import { expect, test, type Page } from "@playwright/test";
import { faults, PAGES } from "./world";

// The shell in the hand: fingers, a keyboard that covers half the screen, and
// a screen whose edges are not all free.

test.use({ viewport: { width: 393, height: 852 }, hasTouch: true, isMobile: true, contextOptions: { reducedMotion: "reduce" } });

const main = (page: Page) => page.locator("#main");
const box = (page: Page) => main(page).getByRole("textbox").last();

/** What fingers miss, and what makes Safari zoom in. */
const small = (page: Page) =>
  page.evaluate(() => {
    const seen = (selector: string) => [...document.querySelectorAll<HTMLElement>(selector)].filter((el) => el.checkVisibility());
    return [
      ...seen("input:not([type=file]), textarea, select, .cm-content").filter((el) => parseFloat(getComputedStyle(el).fontSize) < 16),
      ...seen(".mh .ib, .ph .ib, .cb .ib, .send, .btn, .nv, .tk").filter((el) => el.offsetHeight < 36),
    ].map((el) => el.outerHTML.slice(0, 120));
  });

test("every page can be used with fingers", async ({ page }) => {
  test.setTimeout(90_000);
  await page.goto("/");
  await expect(main(page)).toBeVisible();
  for (const route of PAGES) {
    await page.evaluate((hash) => void (window.location.hash = hash), `#/${route}`);
    await page.waitForTimeout(150);
    expect.soft(await faults(page), `#/${route}`).toEqual([]);
    expect.soft(await small(page), `#/${route}`).toEqual([]);
  }
});

test("the left column lies over the page and closes by a tap beside it", async ({ page }) => {
  await page.goto("/#/t/k-feedback");
  await main(page).getByRole("button", { name: "展开左栏" }).tap();
  const column = page.getByRole("navigation", { name: "左栏" });
  await expect(column.getByRole("button", { name: "收起任务" })).toHaveCSS("opacity", "1");
  await page.touchscreen.tap(380, 400);
  await expect(column).toBeHidden();
  expect(page.url()).toContain("#/t/k-feedback");
});

test("the box to type in stays above the keyboard", async ({ page }) => {
  await page.goto("/#/t/k-feedback");
  await box(page).tap();
  const type = (height: number, offsetTop: number) =>
    page.evaluate(
      (seen) => {
        for (const [key, value] of Object.entries(seen)) Object.defineProperty(window.visualViewport, key, { value, configurable: true });
        window.visualViewport!.dispatchEvent(new Event("resize"));
      },
      { height, offsetTop },
    );
  const ends = async () => {
    const { y, height } = (await page.locator(".comp").boundingBox())!;
    return y + height;
  };
  const before = await ends();
  // Safari moved the page up by 60 px to show the box, and covers the rest.
  await type(500, 60);
  await expect.poll(ends).toBeLessThanOrEqual(560);
  expect(await ends()).toBeGreaterThan(500);
  await expect(main(page).getByRole("button", { name: "展开左栏" })).toBeInViewport();
  // What is said about it is said where it can be seen.
  expect((await page.locator("#toast").boundingBox())!.y).toBeGreaterThanOrEqual(60);
  await type(852, 0);
  await expect.poll(ends).toBe(before);
});

test("nothing lies under the notch or the home indicator", async ({ page }) => {
  await page.goto("/#/t/k-feedback?open=all");
  await page.addStyleTag({ content: ":root{--et:59px;--eb:34px}" });
  const pane = page.locator("#panel");
  const top = async (part: ReturnType<Page["locator"]>) => (await part.boundingBox())!.y;
  await expect.poll(() => top(pane.getByRole("button", { name: "关闭右栏" }))).toBeGreaterThanOrEqual(59);
  expect(await top(pane.getByRole("button", { name: "关闭右栏" }))).toBeLessThan(59 + 20);
  expect(await pane.locator(".pin").boundingBox()).toEqual({ x: 0, y: 0, width: 393, height: 852 });
  await pane.getByRole("button", { name: "关闭右栏" }).tap();
  const comp = (await page.locator(".comp").boundingBox())!;
  expect(comp.y + comp.height).toBeLessThanOrEqual(852 - 34);
  expect(await top(main(page).getByRole("button", { name: "展开左栏" }))).toBeGreaterThanOrEqual(59);
  await main(page).getByRole("button", { name: "展开左栏" }).tap();
  expect(await top(page.getByRole("button", { name: "收起左栏" }))).toBeGreaterThanOrEqual(59);
});

test("what is unfolded at the end stays under the finger", async ({ page }) => {
  await page.goto("/#/b/main");
  await box(page).fill(Array.from({ length: 60 }, (_, n) => `第 ${n + 1} 行`).join("\n"));
  await main(page).getByRole("button", { name: "发送" }).tap();
  await expect(main(page).getByText("记下了，我这就去办。").last()).toBeVisible();
  await expect(main(page).getByRole("button", { name: "停止" })).toBeHidden();
  const message = main(page).getByRole("log").locator(".me").last();
  const before = (await message.boundingBox())!;
  await message.getByRole("button", { name: "展开全部" }).tap();
  await expect.poll(async () => (await message.boundingBox())!.height).toBeGreaterThan(before.height + 300);
  expect((await message.boundingBox())!.y).toBeCloseTo(before.y, 0);
});

test("on its side it is still a phone", async ({ page }) => {
  await page.setViewportSize({ width: 852, height: 393 });
  await page.goto("/#/t/k-feedback?open=all");
  await page.addStyleTag({ content: ":root{--el:59px;--er:59px;--eb:21px}" });
  const close = page.locator("#panel").getByRole("button", { name: "关闭右栏" });
  await expect.poll(async () => (({ x, width }) => x + width)((await close.boundingBox())!)).toBeLessThanOrEqual(852 - 59);
  await close.tap();
  await box(page).fill("第一行");
  await box(page).press("Enter");
  await expect(box(page)).toHaveValue("第一行\n");
});

test("Return begins a new line, and a picture is chosen from the phone", async ({ page }) => {
  await page.goto("/#/b/main");
  await box(page).fill("第一行");
  await box(page).press("Enter");
  await box(page).pressSequentially("第二行");
  await expect(box(page)).toHaveValue("第一行\n第二行");

  await main(page).getByRole("button", { name: "添加文件、技能或操作" }).tap();
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("menuitem", { name: "添加图片" }).tap();
  await (await chooser).setFiles("src/brand/icon-180.png");
  await expect(main(page).getByRole("button", { name: "查看 icon-180.png" })).toBeVisible();
  await main(page).getByRole("button", { name: "发送" }).tap();
  const sent = main(page).getByRole("log").getByRole("button", { name: "查看 icon-180.png" });
  // Its middle opens it; the cross in the box to type in does not reach that far.
  await sent.tap();
  await expect(page.getByRole("dialog", { name: "icon-180.png" }).locator("img")).toBeInViewport({ ratio: 1 });
  await page.getByRole("button", { name: "关闭图片" }).tap();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("it can be put on the home screen", async ({ page, request }) => {
  await page.goto("/");
  const linked = (rel: string) => page.locator(`link[rel="${rel}"]`).evaluate((link) => (link as HTMLLinkElement).href);
  const icon = await request.get(await linked("apple-touch-icon"));
  expect(icon.headers()["content-type"]).toBe("image/png");
  expect((await (await request.get(await linked("manifest"))).json()).display).toBe("standalone");
});
