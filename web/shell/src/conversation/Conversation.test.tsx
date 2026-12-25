import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, expect, test } from "vitest";
import { qk } from "../api/liveCache";
import type { SessionEntry } from "../api/types";
import { renderApp } from "../test/renderApp";
import { beside, choose, click, left, page, send, type, visit } from "../test/user";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const open = async (hash: string) => {
  const r = await renderApp(hash);
  cleanup = r.cleanup;
  return r;
};
const BOX = "给 relaydesk 客服发消息";

test("what was typed waits where it was typed, and comes back when it was not sent", async () => {
  const r = await open("#/b/cs");
  type(await page().findByRole("textbox", { name: BOX }), "写了一半");
  await visit("#/b/main");
  expect(await page().findByRole("textbox", { name: "给主 Bot 发消息" })).toHaveValue("");
  await visit("#/b/cs");
  const box = await page().findByRole("textbox", { name: BOX });
  expect(box).toHaveValue("写了一半");
  r.server.use(http.post("*/api/sessions/:id/messages", () => HttpResponse.json({ error: { code: "x", message: "模型没有回答" } }, { status: 502 }), { once: true }));
  await send(box, "写完了");
  expect(await screen.findByText("模型没有回答")).toBeInTheDocument();
  await waitFor(() => expect(box).toHaveValue("写完了"));
});

test("Enter that ends a word being composed does not send", async () => {
  const r = await open("#/b/cs");
  const box = await page().findByRole("textbox", { name: BOX });
  type(box, "ni hao");
  fireEvent.keyDown(box, { key: "Enter", isComposing: true });
  fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
  fireEvent.keyDown(box, { key: "Enter", keyCode: 229 });
  expect(r.world.writes).toEqual([]);
  expect(box).toHaveValue("ni hao");
});

const shot = (name = "image.png", type = "image/png") => new File([name], name, { type });
const paste = (box: HTMLElement, files: File[], text = "") => act(async () => void fireEvent.paste(box, { clipboardData: { files, getData: () => text } }));

test("pasted pictures go along with the words, wait with them, and come back when they were not sent", async () => {
  const r = await open("#/b/cs");
  const box = await page().findByRole("textbox", { name: BOX });
  await paste(box, [shot(), shot("页面.webp", "image/webp")]);
  await page().findByRole("button", { name: "查看 截图.png" });
  await click(page().findByRole("button", { name: "移除 页面.webp" }));
  await visit("#/b/main");
  expect(page().queryByRole("button", { name: "查看 截图.png" })).not.toBeInTheDocument();
  await visit("#/b/cs");
  expect(await page().findByRole("button", { name: "查看 截图.png" })).toBeInTheDocument();

  r.server.use(http.post("*/api/sessions/:id/messages", () => HttpResponse.json({ error: { code: "x", message: "没有连上" } }, { status: 502 }), { once: true }));
  await send(await page().findByRole("textbox", { name: BOX }), "哪里不对");
  await screen.findByText("没有连上");
  expect(await page().findByRole("button", { name: "移除 截图.png" })).toBeInTheDocument();

  await send(page().getByRole("textbox", { name: BOX }), "哪里不对");
  await waitFor(() => expect(page().queryByRole("button", { name: "移除 截图.png" })).not.toBeInTheDocument());
  const log = within(page().getByRole("log"));
  expect(await log.findByText("哪里不对")).toBeInTheDocument();
  expect(log.getAllByRole("button", { name: "查看 截图.png" })).toHaveLength(1);
  expect(r.world.writes.at(-1)!.body).toEqual({ text: expect.stringMatching(/^哪里不对\n\[received file: .*截图\.png\]$/) });
});

test("a picture alone is a message; words that come with a picture of themselves are words", async () => {
  const r = await open("#/b/cs");
  const box = await page().findByRole("textbox", { name: BOX });
  await paste(box, [shot()], "从表格里复制的字");
  expect(r.world.writes).toEqual([]);
  await paste(box, [shot("a.svg", "image/svg+xml")]);
  expect(await screen.findByText(/^只支持 20 MB 以内的/)).toBeInTheDocument();
  expect(page().getByRole("button", { name: "发送" })).toBeDisabled();
  await paste(box, [shot()]);
  await page().findByRole("button", { name: "查看 截图.png" });
  await click(page().getByRole("button", { name: "发送" }));
  await waitFor(() => expect(r.world.writes.at(-1)!.path).toBe("/api/sessions/dm-cs/messages"));
});

test("a picture still on its way holds the message back, also for a box that was left; it can be called off", async () => {
  const r = await open("#/b/cs");
  let arrive = () => {};
  const held = (name: string) =>
    http.post("*/api/pictures", async () => {
      await new Promise<void>((done) => (arrive = done));
      return HttpResponse.json({ name, url: `/api/pictures/web/${name}`, mention: `[received file: /received/web/1-${name}]` });
    }, { once: true });
  r.server.use(held("a.png"));
  const box = () => page().findByRole("textbox", { name: BOX });
  type(await box(), "看这张");
  await paste(await box(), [shot("a.png")]);
  await visit("#/b/main");
  await visit("#/b/cs");
  expect(await page().findByRole("status", { name: "图片上传中" })).toBeInTheDocument();
  expect(page().getByRole("button", { name: "发送" })).toBeDisabled();
  await act(async () => arrive());
  expect(await page().findByRole("button", { name: "移除 a.png" })).toBeInTheDocument();
  expect(page().getByRole("button", { name: "发送" })).toBeEnabled();

  r.server.use(held("b.png"));
  await paste(await box(), [shot("b.png")]);
  await click(page().findByRole("button", { name: "取消上传" }));
  expect(page().getByRole("button", { name: "发送" })).toBeEnabled();
  expect(await box()).toHaveFocus();
  await act(async () => arrive());
  expect(page().queryByRole("button", { name: "移除 b.png" })).not.toBeInTheDocument();
});

test("a picture copied from a folder comes with its name, which is not what was meant", async () => {
  await open("#/b/cs");
  const box = await page().findByRole("textbox", { name: BOX });
  await paste(box, [shot("首页.png")], "首页.png");
  expect(await page().findByRole("button", { name: "移除 首页.png" })).toBeInTheDocument();
});

test("no picture goes where the owner speaks to others themselves", async () => {
  const r = await open("#/b/cs/talk/cs-group");
  await click(beside().findByRole("button", { name: "直接回复" }));
  await paste(beside().getByRole("textbox"), [shot()]);
  expect(await screen.findByText("此处不能发送图片")).toBeInTheDocument();
  expect(r.world.writes.filter((w) => w.path === "/api/pictures")).toEqual([]);
});

test("a skill of the Bot is put into what is being written", async () => {
  const r = await open("#/b/cs");
  await waitFor(() => expect(r.client.isFetching()).toBe(0));
  const box = await page().findByRole("textbox", { name: BOX });
  type(box, "看看 @user1，");
  await choose(page().findByRole("button", { name: "添加文件、技能或操作" }), /^relaydesk-ops/);
  expect(box).toHaveValue("看看 @user1， 使用「relaydesk-ops」技能：");
});

test("in a chat the parts its people cannot see stand apart; work before an answer is one line", async () => {
  await open("#/b/cs/talk/cs-group");
  const unseen = (await beside().findAllByText("群内不可见")).map((n) => n.parentElement!);
  expect(unseen.some((n) => n.textContent!.includes("派 Claude Code："))).toBe(true);
  expect(unseen.some((n) => n.textContent!.includes("收到，在查了"))).toBe(false);
  const work = beside().getAllByRole("button", { name: /^执行 1 条命令/ })[0]!;
  expect(beside().queryByText(/relaydesk logs/)).not.toBeInTheDocument();
  await click(work);
  expect(await beside().findByRole("button", { name: /^Bash relaydesk logs/ })).toBeInTheDocument();
});

test("words stream in and give way to the recorded ones; a conversation on screen is read", async () => {
  const r = await open("#/b/cs");
  await page().findByRole("textbox", { name: BOX });
  const partial = (text: string, reset = false) => act(() => r.world.emit("session:dm-cs", "upsert", { session_id: "dm-cs", partial: { type: "said", text }, reset }));
  partial("今天", true);
  partial("有 6 个人");
  expect(await page().findByText("今天有 6 个人")).toBeInTheDocument();
  const speaker = { kind: "agent", id: "cs", name: "relaydesk 客服" } as SessionEntry["speaker"];
  const entry = { id: "dm-cs#1", seq: 1, at: new Date().toISOString(), session_id: "dm-cs", kind: "message", speaker, text: "今天有 6 个人找过我。" };
  act(() => r.world.emit("session:dm-cs", "append", entry));
  expect(await page().findByText("今天有 6 个人找过我。")).toBeInTheDocument();
  expect(page().queryByText("今天有 6 个人")).not.toBeInTheDocument();
});

test("a page of entries and the live frames may cross on the way", async () => {
  const r = await open("#/b/cs");
  await page().findByRole("textbox", { name: BOX });
  const live = (op: "upsert" | "append", data: unknown) => act(() => r.world.emit("session:dm-cs", op, data));
  const speaker = { kind: "agent", id: "cs", name: "relaydesk 客服" } as SessionEntry["speaker"];
  const message = (seq: number, text: string) => ({ id: `dm-cs#${seq}`, seq, at: new Date().toISOString(), session_id: "dm-cs", kind: "message", speaker, text }) as SessionEntry;
  const serve = (...items: SessionEntry[]) => r.server.use(http.get("*/api/sessions/dm-cs/entries", () => HttpResponse.json({ items, next_cursor: null, prev_cursor: null })));
  const reread = () =>
    act(async () => {
      await r.client.refetchQueries({ queryKey: qk.entries("dm-cs") });
      await new Promise((drawn) => setTimeout(drawn));
    });

  // The page already has the reply whose stream has not ended here.
  live("upsert", { session_id: "dm-cs", partial: { type: "said", text: "查好了，没问题。" }, reset: true });
  expect(await page().findByText("查好了，没问题。")).toBeInTheDocument();
  serve(message(1, "查好了，没问题。"));
  await reread();
  expect(page().getAllByText("查好了，没问题。")).toHaveLength(1);

  // The page was read before what came live meanwhile.
  live("append", message(1, "查好了，没问题。"));
  live("append", message(2, "还有一件事。"));
  await reread();
  expect(page().getByText("还有一件事。")).toBeInTheDocument();
});

test("a new message elsewhere marks its Bot in the left column", async () => {
  await open("#/new");
  const row = await left().findByRole("button", { name: "主 Bot" });
  expect(row.querySelector(".dot")).not.toBeNull();
  await click(row);
  await waitFor(() => expect(left().getByRole("button", { name: "主 Bot" }).querySelector(".dot")).toBeNull());
});

test("a Worker whose folder is gone can only be read", async () => {
  const r = await open("#/c/wquota");
  expect(window.location.hash).toContain("/t/k-quota");
  await waitFor(() => expect(beside().getByRole("textbox", { name: "给 Worker 发消息" })).toBeInTheDocument());
  act(() => void r.world.changeSession("wquota", { workspace_gone: true }));
  expect(await beside().findByText("工作目录已删除，此处只读")).toBeInTheDocument();
  expect(beside().queryByRole("textbox")).not.toBeInTheDocument();
});
