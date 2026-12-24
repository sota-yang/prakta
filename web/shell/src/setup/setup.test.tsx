import { act, screen, waitFor, within } from "@testing-library/react";
import { delay, http, HttpResponse } from "msw";
import { afterEach, expect, test } from "vitest";
import type { AgentDetail } from "../api/types";
import { nameFrom } from "../bots/NewBotPage";
import type { MockWorld } from "../mock/world";
import { renderApp } from "../test/renderApp";
import { beside, click, page, retype, send, type, visit } from "../test/user";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const open = async (hash: string, prepare?: (world: MockWorld) => void) => {
  const r = await renderApp(hash, { prepare });
  cleanup = r.cleanup;
  return r;
};
const persona = (world: MockWorld) => world.get<AgentDetail>("/api/agents/cs").soul!.body_md;
const BOX = "输入配置要求";

test("a wish beside a Bot changes its instructions; the change stands in the conversation and is undone there", async () => {
  const r = await open("#/b/cs/soul");
  const before = persona(r.world);
  await send(await beside().findByRole("textbox", { name: BOX }), "每次回复不超过两句");
  expect(await beside().findByText("- 每次回复不超过两句")).toBeInTheDocument();
  expect(r.world.writes).toEqual([{ method: "POST", path: "/api/setup/bot/cs/messages", body: { text: "每次回复不超过两句" } }]);
  // The page beside it shows the new text by itself.
  await waitFor(() => expect(page().getByRole<HTMLTextAreaElement>("textbox", { name: "能用的" }).value).toContain("不超过两句"));

  await click(beside().getByRole("button", { name: "撤销" }));
  expect(await beside().findByText("已撤销")).toBeInTheDocument();
  expect(persona(r.world)).toBe(before);
  await waitFor(() => expect(page().getByRole<HTMLTextAreaElement>("textbox", { name: "能用的" }).value).not.toContain("不超过两句"));
});

test("a change that was written over since is not undone", async () => {
  const r = await open("#/b/cs/soul");
  await send(await beside().findByRole("textbox", { name: BOX }), "先道歉");
  await beside().findByText("- 先道歉");
  retype(page().getByRole("textbox", { name: "你是谁" }), "你只管退款。");
  await waitFor(() => expect(persona(r.world)).toContain("你只管退款。"));
  await click(beside().getByRole("button", { name: "撤销" }));
  expect(await beside().findByText("之后又改过：指令")).toBeInTheDocument();
  expect(persona(r.world)).toContain("先道歉");
});

test("it goes on where it was, on every tab but the chat", async () => {
  const r = await open("#/b/cs/tools");
  await click(await beside().findByRole("button", { name: "回复更简短，先说结论" }));
  await beside().findByText("已按要求修改。");
  await visit("#/b/cs/memory");
  await beside().findByText("已按要求修改。");
  await send(await beside().findByRole("textbox", { name: BOX }), "也说原因");
  expect(await beside().findByText("- 也说原因")).toBeInTheDocument();
  expect(r.world.writes.every((w) => w.path === "/api/setup/bot/cs/messages")).toBe(true);
  await visit("#/b/cs");
  expect(screen.queryByRole("textbox", { name: BOX })).not.toBeInTheDocument();
});

test("its conversation has no page of its own", async () => {
  await open("#/b/cs/soul");
  await send(await beside().findByRole("textbox", { name: BOX }), "先道歉");
  await beside().findByText("- 先道歉");
  await visit("#/c/setup-bot-cs");
  await waitFor(() => expect(window.location.hash).toBe("#/b/cs/soul"));
});

test("a new Bot is made from one sentence, and its page fills in while the main Bot writes", async () => {
  const r = await open("#/bots/new");
  await send(await page().findByRole("textbox", { name: /^描述职责/ }), "整理每周的退款记录，月底对账");
  await waitFor(() => expect(window.location.hash).toBe("#/b/bot-new-1/soul"));
  expect(r.world.writes).toEqual([
    { method: "POST", path: "/api/agents", body: { name: "整理每周的退款记录" } },
    { method: "POST", path: "/api/setup/bot/bot-new-1/messages", body: { text: "整理每周的退款记录，月底对账" } },
  ]);
  expect(await page().findByRole("textbox", { name: "职责" })).toHaveValue("整理每周的退款记录，月底对账");
  expect(beside().getByText("已按要求修改。")).toBeInTheDocument();
});

test("a wish that could not be sent waits beside the new Bot", async () => {
  const r = await open("#/bots/new");
  r.server.use(http.post("*/api/setup/*", () => HttpResponse.json({ error: { code: "x", message: "x" } }, { status: 500 })));
  await send(await page().findByRole("textbox", { name: /^描述职责/ }), "对账");
  expect(await screen.findByText("发送失败，请重试")).toBeInTheDocument();
  expect(await beside().findByRole("textbox", { name: BOX })).toHaveValue("对账");
});

test("the name is the first few words, whole ones", () => {
  expect(["对账", "回复用户群的问题，涉及退款先确认", "Review pull requests every day", "，", "替我看着 relaydesk 的群"].map(nameFrom)).toEqual([
    "对账",
    "回复用户群的问题",
    "Review pull",
    "新 Bot",
    "替我看着",
  ]);
});

/** Holds back what the main Bot is told until `go` is called. */
const slowly = (r: Awaited<ReturnType<typeof open>>, path: string) => {
  let go = () => {};
  const gone = new Promise<void>((done) => (go = done));
  r.server.use(http.post(path, () => gone.then(() => undefined)));
  return () => act(async () => {
    go();
    await delay(50);
  });
};
const told = (world: MockWorld) => world.writes.filter((w) => w.path.startsWith("/api/setup/"));

test("a second click starts nothing: not while it is on its way, nor while the Bot waits for an answer", async () => {
  const r = await open("#/plugins/telegram_own");
  const go = slowly(r, "*/api/setup/*/*/messages");
  const start = await page().findByRole("button", { name: "让主 Bot 配置" });
  await click(start);
  expect(await beside().findByRole("status")).toHaveTextContent("检查中");
  expect(beside().queryByRole("button", { name: "检查连接，修复异常" })).not.toBeInTheDocument();
  expect(page().getByRole("button", { name: "启用" })).toBeDisabled();
  await click(start);
  await go();
  await beside().findByRole("article", { name: /^待确认/ });
  await click(start);
  expect(told(r.world)).toHaveLength(1);
});

test("an example clicked twice is said once", async () => {
  const r = await open("#/b/cs/tools");
  const example = await beside().findByRole("button", { name: "回复更简短，先说结论" });
  await act(async () => {
    example.click();
    example.click();
    await Promise.resolve();
  });
  await beside().findByText("已按要求修改。");
  expect(told(r.world)).toHaveLength(1);
});

test("what is typed while the conversation begins goes on in its box", async () => {
  const r = await open("#/skills/cs%3Arelaydesk-ops");
  const go = slowly(r, "*/api/setup/*/*/messages");
  await click(beside().findByRole("button", { name: "精简步骤" }));
  const box = beside().getByRole("textbox", { name: BOX });
  act(() => box.focus());
  type(box, "先看测试");
  await go();
  await waitFor(() => expect(box).not.toBeInTheDocument());
  const now = beside().getByRole("textbox", { name: /^输入(配置要求|补充说明)$/ });
  expect(now).toHaveValue("先看测试");
  expect(now).toHaveFocus();
});

test("the buttons of the message box keep the cursor", async () => {
  await open("#/b/cs/soul");
  await send(await beside().findByRole("textbox", { name: BOX }), "先道歉");
  await beside().findByText("- 先道歉");
  const model = await beside().findByRole("button", { name: /^模型 / });
  act(() => model.focus());
  expect(model).toHaveFocus();
});

test("on a skill it opens the box and starts nothing by itself", async () => {
  const r = await open("#/skills/cs%3Arelaydesk-ops");
  await click(beside().findByRole("button", { name: "关闭右栏" }));
  await click(page().getByRole("button", { name: "让主 Bot 配置" }));
  await waitFor(() => expect(beside().getByRole("textbox", { name: BOX })).toHaveFocus());
  expect(r.world.writes).toEqual([]);
});

test("a Bot's page names what its closed right column is for", async () => {
  await open("#/b/cs/tools");
  await click(beside().findByRole("button", { name: "关闭右栏" }));
  await click(page().getByRole("button", { name: "让主 Bot 配置" }));
  await waitFor(() => expect(beside().getByRole("textbox", { name: BOX })).toHaveFocus());
  expect(page().queryByRole("button", { name: "让主 Bot 配置" })).not.toBeInTheDocument();
  expect(window.location.hash).toBe("#/b/cs/tools");
});

test("an example for a new Bot goes under the owner's own words, and in place of another one", async () => {
  await open("#/bots/new");
  const box = await page().findByRole("textbox", { name: /^描述职责/ });
  const [one, two] = [...document.querySelectorAll<HTMLButtonElement>("main .tries button")];
  await click(one!);
  await click(two!);
  expect(box).toHaveValue(two!.textContent);
  type(box, "叫它小助");
  await click(one!);
  expect(box).toHaveValue(`叫它小助\n${one!.textContent}`);
});

test("a link to its conversation opens the right column with it", async () => {
  await open("#/b/cs/soul");
  await send(await beside().findByRole("textbox", { name: BOX }), "先道歉");
  await beside().findByText("- 先道歉");
  await click(beside().getByRole("button", { name: "关闭右栏" }));
  await visit("#/c/setup-bot-cs");
  expect(await beside().findByText("- 先道歉")).toBeInTheDocument();
});

test("a slow answer does not take the owner off the page they went on to", async () => {
  const r = await open("#/bots/new");
  let go = slowly(r, "*/api/agents");
  await send(await page().findByRole("textbox", { name: /^描述职责/ }), "对账");
  await visit("#/tasks");
  await go();
  await waitFor(() => expect(told(r.world)).toHaveLength(1));
  expect(window.location.hash).toBe("#/tasks");

  await visit("#/plugins/telegram_own");
  go = slowly(r, "*/api/plugins/telegram_own/connect");
  await click(page().findByRole("button", { name: "启用" }));
  await visit("#/tasks");
  await go();
  expect(await screen.findByText(/尚不可用，主 Bot 正在配置$/)).toBeInTheDocument();
  await waitFor(() => expect(told(r.world)).toHaveLength(2));
  expect(window.location.hash).toBe("#/tasks");
});

test("trying again is only offered where it can help", async () => {
  const r = await open("#/b/cs/soul");
  await send(await beside().findByRole("textbox", { name: BOX }), "先道歉");
  await beside().findByText("- 先道歉");
  const message = "无法恢复：API Key。修改前的内容没有保存";
  r.server.use(http.post("*/api/setup/changes/*/undo", () => HttpResponse.json({ error: { code: "not_kept", message } }, { status: 409 })));
  await click(beside().getByRole("button", { name: "撤销" }));
  expect(await beside().findByText(message)).toBeInTheDocument();
  expect(within(beside().getByRole("region", { name: "变更" })).queryByRole("button")).not.toBeInTheDocument();
});
