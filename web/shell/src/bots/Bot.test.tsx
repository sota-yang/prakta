import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { AgentDetail, ChatPerson, ChatsOverview, MemoryList } from "../api/types";
import type { MockWorld } from "../mock/world";
import { renderApp } from "../test/renderApp";
import { beside, choose, click, page, retype, send, visit } from "../test/user";
import { OWNER_SECTION } from "./soulSections";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const open = async (hash: string, prepare?: (world: MockWorld) => void) => {
  const r = await renderApp(hash, { prepare });
  cleanup = r.cleanup;
  return r;
};
const persona = (world: MockWorld) => world.get<{ soul: { body_md: string } }>("/api/agents/cs").soul.body_md;

describe("what a Bot is told", () => {
  test("a section is changed where it stands; the others keep their words", async () => {
    const r = await open("#/b/cs/soul");
    const before = persona(r.world);
    retype(await page().findByRole("textbox", { name: "你是谁" }), "你是 relaydesk 的客服小二。");
    await waitFor(() => expect(persona(r.world)).toContain("客服小二"));
    expect(persona(r.world).split("## 怎么回")[1]!.trim()).toBe(before.split("## 怎么回")[1]!.trim());
    expect(r.world.writes).toHaveLength(1);
  });

  test("who the owner is to this Bot is a part of its own text", async () => {
    const r = await open("#/b/cs/soul");
    retype(await page().findByRole("textbox", { name: "在此 Bot 中的身份" }), "叫我老板");
    await waitFor(() => expect(persona(r.world)).toContain(`## ${OWNER_SECTION}\n叫我老板`));
    // Not among the sections that say how it works.
    expect(page().queryByRole("textbox", { name: OWNER_SECTION })).not.toBeInTheDocument();
  });

  test("a heading without words is not drawn, and stays in the text", async () => {
    const r = await open("#/b/cs/soul", (world) => {
      const bot = world.get<AgentDetail>("/api/agents/cs");
      world.change("/api/agents/cs", { soul: { ...bot.soul!, body_md: "## 职责\n回复客户\n\n## 边界\n" } });
    });
    expect(await page().findByRole("textbox", { name: "职责" })).toBeInTheDocument();
    expect(page().queryByText("边界")).not.toBeInTheDocument();
    retype(page().getByRole("textbox", { name: "职责" }), "回复用户");
    await waitFor(() => expect(persona(r.world)).toBe("## 职责\n回复用户\n\n## 边界\n"));
  });

  test("its name, look, model and strength are set on the same page", async () => {
    const r = await open("#/b/cs/soul");
    retype(await page().findByRole("textbox", { name: "名称" }), "客服");
    await choose(page().getByRole("button", { name: "更换头像" }), "橄榄");
    await click(page().getByRole("button", { name: /^模型 / }));
    await click(screen.findByRole("button", { name: "高" }));
    await waitFor(() =>
      expect(r.world.writes.map((w) => w.body)).toEqual([{ name: "客服" }, { color: "olive" }, { effort: "high" }]),
    );
  });
});

describe("what a Bot remembers", () => {
  const PATH = "/api/agents/cs/memories";
  const many = (world: MockWorld) => {
    const { items } = world.get<MemoryList>(PATH);
    const rows = Array.from({ length: 200 }, (_, i) => ({
      ...items[0]!,
      file: `m${i}.md`,
      title: `记忆 ${i}`,
      about: `说明 ${i}`,
      folder: ["用户", "产品", ""][i % 3]!,
      unused: i < 5,
      contradicts: i === 1 ? ["m0.md"] : [],
    }));
    world.change<MemoryList>(PATH, { items: rows, total: 200 });
  };

  test("two hundred of them open by folder, in a list that is quick to show", async () => {
    await open("#/b/cs/memory", many);
    const start = performance.now();
    expect(await page().findByRole("heading", { name: "200 条记忆" })).toBeInTheDocument();
    expect(performance.now() - start).toBeLessThan(1000);
    expect(page().queryByText("记忆 0")).not.toBeInTheDocument();
    await click(page().getByRole("button", { name: /^用户67 条/ }));
    expect(page().getByRole("button", { name: /^记忆 0/ })).toBeInTheDocument();
  });

  test("two that say opposite things are asked about; those never used are forgotten together", async () => {
    const r = await open("#/b/cs/memory", many);
    expect(await page().findByText("两条记忆相互矛盾")).toBeInTheDocument();
    r.server.use(http.post(`*${PATH}/:file/keep`, ({ params }) => HttpResponse.json({ kept: params.file })));
    await click(page().getByRole("button", { name: "保留旧的" }));
    expect(await screen.findByText("已保留所选记忆，另一条已删除")).toBeInTheDocument();

    await click(page().getByRole("button", { name: /^长期未使用/ }));
    await click(page().getByRole("button", { name: "删除这 5 条" }));
    expect(await page().findByRole("heading", { name: "195 条记忆" })).toBeInTheDocument();
  });

  test("one opens beside the list and is forgotten there", async () => {
    await open("#/b/cs/memory");
    await click(page().findByRole("button", { name: /^额度按北京时间 0 点重置/ }));
    expect(window.location.hash).toContain("quota-resets-at-midnight.md");
    await click(beside().findByRole("button", { name: "删除" }));
    await waitFor(() => expect(page().queryByRole("button", { name: /^额度按北京时间/ })).not.toBeInTheDocument());
  });
});

describe("what a Bot may use", () => {
  test("a plugin's actions are allowed one by one, and the plugin's page shows the same", async () => {
    const r = await open("#/b/cs/tools");
    await click(page().findByRole("button", { name: /^GitHub.*合并/ }));
    await click(page().getAllByRole("button", { name: "禁用" })[0]!);
    expect(await page().findByText(/禁用：合并 PR/)).toBeInTheDocument();
    expect(r.world.writes).toEqual([{ method: "PATCH", path: "/api/agents/cs/plugins/github_prs", body: { actions: { merge: "off" } } }]);
    await visit("#/plugins/github_prs");
    expect(await page().findByRole("button", { name: /^relaydesk 客服.*禁用：合并 PR/ })).toBeInTheDocument();
    await click(page().getByRole("switch", { name: "允许 relaydesk 客服使用 GitHub" }));
    expect(await page().findByText("未启用")).toBeInTheDocument();
  });
});

describe("other people", () => {
  test("everyone in a group is found, each once", async () => {
    const complaints = vi.spyOn(console, "error");
    const r = await open("#/b/cs/talk");
    const [one] = r.world.get<{ items: ChatPerson[] }>("/api/agents/cs/chats/people").items;
    const asked = [
      { ...one!, session_id: "cs-group", person_id: "p:a", who: "甲", question: "怎么充值" },
      { ...one!, session_id: "cs-group", person_id: "p:b", who: "乙", question: "怎么退款" },
    ];
    r.server.use(
      http.get("*/api/agents/cs/chats/people", ({ request }) => {
        const q = new URL(request.url).searchParams.get("q") ?? "";
        return HttpResponse.json({ items: asked.filter((p) => p.question.includes(q)), next_cursor: null });
      }),
    );
    const box = await page().findByRole("searchbox", { name: "搜索" });
    retype(box, "怎么");
    expect(await page().findByRole("button", { name: /^怎么充值/ })).toBeInTheDocument();
    expect(page().getByRole("button", { name: /^怎么退款/ })).toBeInTheDocument();
    retype(box, "怎么退款");
    await waitFor(() => expect(page().queryByRole("button", { name: /^怎么充值/ })).toBeNull());
    expect(page().getAllByRole("button", { name: /^怎么退款/ })).toHaveLength(1);
    expect(complaints.mock.calls.flat().join(" ")).not.toContain("same key");
  });

  test("on a day nobody wrote, who asked before is there and can be searched", async () => {
    await open("#/b/cs/talk", (world) =>
      world.set("/api/agents/cs/chats", { ...world.get<ChatsOverview>("/api/agents/cs/chats"), people: 0, topics: [], look: [] }),
    );
    expect(await page().findByRole("heading", { name: "历史提问" })).toBeInTheDocument();
    expect(await page().findByRole("button", { name: /^额度是按天重置的吗/ })).toBeInTheDocument();
    expect(page().getByRole("searchbox", { name: "搜索" })).toBeInTheDocument();
  });

  test("their conversation opens beside; the owner tells the Bot or writes into the chat", async () => {
    const r = await open("#/b/cs/talk");
    await click(page().findByRole("button", { name: /^修 502/ }));
    expect(await beside().findByRole("heading", { name: "群「relaydesk 用户群」" })).toBeInTheDocument();
    let posted: unknown;
    r.server.use(
      http.post("*/api/sessions/cs-group/posts", async ({ request }) => {
        posted = await request.json();
        return HttpResponse.json({ ok: true }, { status: 201 });
      }),
    );
    await click(beside().getByRole("button", { name: "直接回复" }));
    await send(beside().getAllByRole("textbox").at(-1)!, "修好了，再试试");
    await waitFor(() => expect(posted).toEqual({ text: "修好了，再试试" }));
  });
});

test("a change to its files is taken back", async () => {
  const r = await open("#/b/cs/history");
  let undone = "";
  r.server.use(
    http.post("*/api/agents/cs/history/:id/undo", ({ params }) => {
      undone = String(params.id);
      return HttpResponse.json(r.world.get("/api/agents/cs"));
    }),
  );
  await click((await page().findAllByRole("button", { name: "撤销" }))[0]!);
  await waitFor(() => expect(undone).toBe(r.world.get<{ items: Array<{ id: string }> }>("/api/agents/cs/history").items[0]!.id));
});

test("the main Bot's empty chat suggests what to begin with; a click fills the box", async () => {
  const r = await open("#/b/main", (world) => world.set("/api/sessions/dm-main/entries", { items: [], next_cursor: null, prev_cursor: null }));
  await click(page().findByRole("button", { name: "连接飞书或 Telegram" }));
  expect(page().getByRole("textbox", { name: "给主 Bot 发消息" })).toHaveValue("连接飞书或 Telegram");
  expect(r.world.writes.filter((w) => w.path.endsWith("/messages"))).toEqual([]);
});
