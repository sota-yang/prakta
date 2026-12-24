import { act, fireEvent, screen, waitFor } from "@testing-library/react";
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

test("a skill of the Bot is put into what is being written", async () => {
  const r = await open("#/b/cs");
  await waitFor(() => expect(r.client.isFetching()).toBe(0));
  const box = await page().findByRole("textbox", { name: BOX });
  type(box, "看看 @user1，");
  await choose(page().findByRole("button", { name: "加上文件、技能或插件的操作" }), /^relaydesk-ops/);
  expect(box).toHaveValue("看看 @user1， 用「relaydesk-ops」技能：");
});

test("in a chat the parts its people cannot see stand apart; work before an answer is one line", async () => {
  await open("#/b/cs/talk/cs-group");
  const unseen = (await beside().findAllByText("群里的人看不到")).map((n) => n.parentElement!);
  expect(unseen.some((n) => n.textContent!.includes("Claude Code 接了"))).toBe(true);
  expect(unseen.some((n) => n.textContent!.includes("收到，在查了"))).toBe(false);
  const work = beside().getAllByRole("button", { name: /^运行 1 条命令/ })[0]!;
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
  await waitFor(() => expect(beside().getByRole("textbox", { name: "直接跟这个 Worker 说" })).toBeInTheDocument());
  act(() => void r.world.changeSession("wquota", { workspace_gone: true }));
  expect(await beside().findByText("它的目录已经删掉，这里只能看")).toBeInTheDocument();
  expect(beside().queryByRole("textbox")).not.toBeInTheDocument();
});
