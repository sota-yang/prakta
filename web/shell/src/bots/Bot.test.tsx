import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { ChatPerson, ChatsOverview, MemoryList } from "../api/types";
import type { MockWorld } from "../mock/world";
import { renderApp } from "../test/renderApp";
import { beside, choose, click, page, retype, send, visit } from "../test/user";
import { OWNER_SECTION } from "./soulSections";
import { sectionChanges } from "./TrialPane";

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
    retype(await page().findByRole("textbox", { name: "在它这里，你是谁" }), "叫我老板");
    await waitFor(() => expect(persona(r.world)).toContain(`## ${OWNER_SECTION}\n叫我老板`));
    // Not among the sections that say how it works.
    expect(page().queryByRole("textbox", { name: OWNER_SECTION })).not.toBeInTheDocument();
  });

  test("its name, look, model and strength are set on the same page", async () => {
    const r = await open("#/b/cs/soul");
    retype(await page().findByRole("textbox", { name: "名字" }), "客服");
    await choose(page().getByRole("button", { name: "换头像和颜色" }), "橄榄");
    await click(page().getByRole("button", { name: /^模型 / }));
    await click(screen.findByRole("button", { name: "高" }));
    await waitFor(() =>
      expect(r.world.writes.map((w) => w.body)).toEqual([{ name: "客服" }, { color: "olive" }, { effort: "high" }]),
    );
  });

  test("a wish becomes a change to take or leave", async () => {
    const r = await open("#/b/cs/soul");
    const reworded = `${persona(r.world)}\n- 每次回复不超过两句`;
    r.server.use(http.post("*/api/agents/cs/reworded", () => HttpResponse.json({ persona: reworded })));
    await click(beside().findByRole("button", { name: "说哪里要改" }));
    await send(beside().getByRole("textbox", { name: "比如：退款都先问我" }), "回复短一点");
    expect(await beside().findByText("- 每次回复不超过两句")).toBeInTheDocument();
    expect(persona(r.world)).not.toContain("不超过两句");
    await click(beside().getByRole("button", { name: "就这样改" }));
    await waitFor(() => expect(persona(r.world)).toContain("不超过两句"));
  });

  test("changed lines are told by section", () => {
    expect(sectionChanges("## 怎么回\n- 先查\n- 说短话\n", "## 怎么回\n- 说短话\n- 先回一句\n\n## 不做\n- 退款\n")).toEqual([
      { title: "怎么回", gone: ["- 先查"], added: ["- 先回一句"] },
      { title: "不做", gone: [], added: ["- 退款"] },
    ]);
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
    expect(await page().findByRole("heading", { name: "relaydesk 客服记得 200 件事" })).toBeInTheDocument();
    expect(performance.now() - start).toBeLessThan(1000);
    expect(page().queryByText("记忆 0")).not.toBeInTheDocument();
    await click(page().getByRole("button", { name: /^用户67 条/ }));
    expect(page().getByRole("button", { name: /^记忆 0/ })).toBeInTheDocument();
  });

  test("two that say opposite things are asked about; those never used are forgotten together", async () => {
    const r = await open("#/b/cs/memory", many);
    expect(await page().findByText("有两条说法对不上")).toBeInTheDocument();
    r.server.use(http.post(`*${PATH}/:file/keep`, ({ params }) => HttpResponse.json({ kept: params.file })));
    await click(page().getByRole("button", { name: "留旧的" }));
    expect(await screen.findByText("留下了这一条，另一条忘掉了")).toBeInTheDocument();

    await click(page().getByRole("button", { name: /^很久没用到/ }));
    await click(page().getByRole("button", { name: "忘掉这 5 条" }));
    expect(await page().findByRole("heading", { name: "relaydesk 客服记得 195 件事" })).toBeInTheDocument();
  });

  test("one opens beside the list and is forgotten there", async () => {
    await open("#/b/cs/memory");
    await click(page().findByRole("button", { name: /^额度按北京时间 0 点重置/ }));
    expect(window.location.hash).toContain("quota-resets-at-midnight.md");
    await click(beside().findByRole("button", { name: /忘掉/ }));
    await waitFor(() => expect(page().queryByRole("button", { name: /^额度按北京时间/ })).not.toBeInTheDocument());
  });
});

describe("what a Bot may use", () => {
  test("a plugin's actions are allowed one by one, and the plugin's page shows the same", async () => {
    const r = await open("#/b/cs/tools");
    await click(page().findByRole("button", { name: /^GitHub/ }));
    await click(page().getAllByRole("button", { name: "不让用" })[0]!);
    expect(await page().findByText("不让它：合并 PR")).toBeInTheDocument();
    expect(r.world.writes).toEqual([{ method: "PATCH", path: "/api/agents/cs/plugins/github_prs", body: { actions: { merge: "off" } } }]);
    await visit("#/plugins/github_prs");
    expect(await page().findByRole("button", { name: /^relaydesk 客服不让它：合并 PR/ })).toBeInTheDocument();
    await click(page().getByRole("switch", { name: "relaydesk 客服能用 GitHub" }));
    expect(await page().findByText("没让它用")).toBeInTheDocument();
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
    const box = await page().findByRole("searchbox", { name: "搜人或问题" });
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
    expect(await page().findByRole("heading", { name: "以前问过的" })).toBeInTheDocument();
    expect(await page().findByRole("button", { name: /^额度是按天重置的吗/ })).toBeInTheDocument();
    expect(page().getByRole("searchbox", { name: "搜人或问题" })).toBeInTheDocument();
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
    await click(beside().getByRole("button", { name: "我自己回" }));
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
  await click((await page().findAllByRole("button", { name: "退回" }))[0]!);
  await waitFor(() => expect(undone).toBe(r.world.get<{ items: Array<{ id: string }> }>("/api/agents/cs/history").items[0]!.id));
});
