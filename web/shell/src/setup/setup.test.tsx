import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, expect, test } from "vitest";
import type { AgentDetail } from "../api/types";
import { nameFrom } from "../bots/NewBotPage";
import type { MockWorld } from "../mock/world";
import { renderApp } from "../test/renderApp";
import { beside, click, page, retype, send, visit } from "../test/user";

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
  expect(await beside().findByText("已有更新的修改，无法撤销")).toBeInTheDocument();
  expect(persona(r.world)).toContain("先道歉");
});

test("it goes on where it was, on every tab but the chat", async () => {
  const r = await open("#/b/cs/tools");
  await click(await beside().findByRole("button", { name: "回复更简短，先说结论" }));
  expect(await beside().findByText("已按要求修改。")).toBeInTheDocument();
  await visit("#/b/cs/memory");
  expect(await beside().findByText("已按要求修改。")).toBeInTheDocument();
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
