import { act, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { Session, Task, Worker } from "../api/types";
import { renderApp } from "../test/renderApp";
import { beside, choose, click, dialog, left, page, send, type, visit } from "../test/user";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const open = async (hash: string, opts?: Parameters<typeof renderApp>[1]) => {
  const r = await renderApp(hash, opts);
  cleanup = r.cleanup;
  return r;
};

describe("a task's page", () => {
  test("beside it stand what is wanted, what came of it with the code changes, and its Workers", async () => {
    await open("#/t/k-quota");
    expect(await beside().findByText("额度页上写清楚每天几点重置，问的人太多了")).toBeInTheDocument();
    expect(await beside().findByRole("button", { name: /\+12 −3/ })).toBeInTheDocument();
    await click(beside().getByRole("button", { name: /额度页加一行重置时间/ }));
    expect(await beside().findByRole("heading", { name: "额度页加一行重置时间" })).toBeInTheDocument();
    expect(await beside().findByRole("textbox", { name: "给 Worker 发消息" })).toBeInTheDocument();
    expect(window.location.hash).toBe("#/t/k-quota?open=w%3Awquota");
  });

  test("beside a finished one stands its whole result", async () => {
    await open("#/t/k-traffic?open=all", {
      prepare: (world) => world.changeTask("k-traffic", { state: "done", result: `**做好了**\n\n${"说明很长。".repeat(120)}\n\n最后一句。` }),
    });
    const result = within(await beside().findByRole("region", { name: "结果" }));
    expect(result.getByText("最后一句。")).toBeInTheDocument();
    expect(result.getByText("做好了").tagName).toBe("STRONG");
    expect(result.getByRole("button", { name: "展开全部" })).toBeInTheDocument();
  });

  test("its question is answered where the owner types", async () => {
    const r = await open("#/t/k-quota");
    await send(await page().findByRole("textbox", { name: "输入回复" }), "先不合，字太小");
    expect(await page().findByText("先不合，字太小")).toBeInTheDocument();
    expect(r.world.writes).toContainEqual({ method: "POST", path: "/api/asks/ask-k-quota/answer", body: { text: "先不合，字太小" } });
    expect(await page().findByText("记下了，我这就去办。")).toBeInTheDocument();
    expect(await page().findByRole("textbox", { name: "输入后续要求" })).toBeInTheDocument();
  });

  test("a finished one counts as seen once it is open, and keeps its place in the left column", async () => {
    const r = await open("#/t/k-traffic");
    const titles = () => [...document.querySelectorAll<HTMLElement>("#side .tk")].map((row) => row.dataset.row);
    await left().findByRole("button", { name: /^做一页一周请求量/ });
    const before = titles();
    await waitFor(() => expect(r.world.writes).toContainEqual({ method: "PATCH", path: "/api/tasks/k-traffic", body: { seen: true } }));
    await click(left().getByRole("button", { name: "新任务" }));
    expect(titles()).toEqual(before);
    expect(document.querySelector('#side [data-row="k-traffic"] .dot.new')).toBeNull();
  });

  test("a single result is shown beside it at once, and the answer streams in while it works", async () => {
    await open("#/t/k-feedback");
    expect(await beside().findByRole("heading", { name: "上周用户反馈" })).toBeInTheDocument();
    await send(await page().findByRole("textbox", { name: "输入后续要求" }), "按天排");
    expect(await page().findByText("记下了，我这就去办。")).toBeInTheDocument();
    expect(page().getAllByText("记下了，我这就去办。")).toHaveLength(1);
  });

  test("while it runs an empty box stops it; words typed go in instead", async () => {
    const r = await open("#/t/k-feedback", {
      prepare: (world) => {
        world.changeSession("k-feedback", { status: "running" });
        world.changeTask("k-feedback", { state: "running" });
      },
    });
    const box = await page().findByRole("textbox", { name: "输入补充说明" });
    type(box, "快点");
    expect(page().getByRole("button", { name: "发送" })).toBeEnabled();
    type(box, "");
    await click(page().getByRole("button", { name: "停止" }));
    await waitFor(() => expect(r.world.writes).toContainEqual({ method: "POST", path: "/api/sessions/k-feedback/stop", body: {} }));
    expect(await page().findByRole("textbox", { name: "输入补充说明" })).toBeInTheDocument();
  });

  describe("stopping it whole, from its menu", () => {
    const menu = async (task: Partial<Task>, items?: Array<{ id: string; goes_on: string | null }>) => {
      const r = await open("#/t/k-quota", { prepare: (world) => world.changeTask("k-quota", task) });
      if (items) r.server.use(http.post("*/api/tasks/k-quota/stop", () => HttpResponse.json({ items })));
      await click(page().findByRole("button", { name: "更多操作" }));
      return { ...r, menu: within(screen.getByRole("menu")) };
    };
    const worker = (status: string) => [{ id: "wquota", title: "额度页", actor: { kind: "worker", id: "claude_code", name: "Claude Code" }, status }] as Task["workers"];

    test("its Bot and its Workers stop", async () => {
      const r = await menu({ state: "running", workers: worker("running") });
      await click(r.menu.getByRole("menuitem", { name: "停止" }));
      await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("已停止"));
      expect(r.world.writes).toContainEqual({ method: "POST", path: "/api/tasks/k-quota/stop", body: {} });
    });

    test("one that goes on is said", async () => {
      const r = await menu({ state: "running" }, [
        { id: "k-quota", goes_on: null },
        { id: "wquota", goes_on: "it did not end within 15s" },
      ]);
      await click(r.menu.getByRole("menuitem", { name: "停止" }));
      await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("1 项未能停止，请重试"));
    });

    test("a Worker at work can be stopped while the task waits for the owner", async () => {
      const r = await menu({ state: "waiting", workers: worker("running") });
      expect(r.menu.getByRole("menuitem", { name: "停止" })).toBeInTheDocument();
    });

    test("a Worker that waits for an answer is stopped only when the owner is sure", async () => {
      const r = await menu({ state: "waiting", workers: worker("waiting") });
      await click(r.menu.getByRole("menuitem", { name: "停止" }));
      const sure = await dialog();
      expect(r.world.writes).toEqual([]);
      await click(sure.getByRole("button", { name: "停止" }));
      await waitFor(() => expect(r.world.writes).toContainEqual({ method: "POST", path: "/api/tasks/k-quota/stop", body: {} }));
    });

    test("one that ended by itself meanwhile has stopped", async () => {
      const r = await menu({ state: "running" });
      r.server.use(http.post("*/api/tasks/k-quota/stop", () => HttpResponse.json({ error: { code: "not_running", message: "the task is not running" } }, { status: 409 })));
      await click(r.menu.getByRole("menuitem", { name: "停止" }));
      await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("已停止"));
    });

    test("nothing is offered where nothing is at work", async () => {
      const r = await menu({ state: "waiting", workers: worker("done") });
      expect(r.menu.queryByRole("menuitem", { name: "停止" })).not.toBeInTheDocument();
    });
  });

  test("a Worker that failed is not reported as done", async () => {
    await open("#/t/k-quota", {
      prepare: (world) => {
        const entries = world.get<{ items: Array<{ handoff?: Record<string, unknown>; text?: string }> }>("/api/sessions/k-quota/entries");
        const ended = entries.items.find((e) => e.handoff?.direction === "child_ended")!;
        ended.text = "Claude Code 在 quota-reset-hint 上失败了。\n\n磁盘满了";
        world.changeSession("wquota", { status: "failed" } as Partial<Session>);
        const task = world.get<Task>("/api/tasks/k-quota");
        world.changeTask("k-quota", { workers: task.workers.map((w) => ({ ...w, status: "failed" })) });
      },
    });
    expect(await page().findByRole("button", { name: /^额度页加一行重置时间.*，失败$/ })).toBeInTheDocument();
    expect(page().queryByText(/全部完成/)).not.toBeInTheDocument();
    await click(page().getByRole("button", { name: /收到 1 份报告/ }));
    expect(page().getByRole("button", { name: /失败了：磁盘满了$/ })).toBeInTheDocument();
  });

  test("several Workers stand in the conversation one by one, and each opens there", async () => {
    await open("#/t/k-quota", {
      prepare: (world) => {
        const [first] = world.get<Task>("/api/tasks/k-quota").workers;
        const more = Array.from({ length: 7 }, (_, i) => ({ ...first!, id: `w${i}`, title: `第 ${i + 1} 份`, status: "running" }));
        world.changeTask("k-quota", { state: "running", workers: [first!, ...more] });
      },
    });
    const card = within(await page().findByRole("region", { name: "Worker" }));
    expect(card.getByRole("button", { name: "8 个 Worker，已完成 1 个" })).toBeInTheDocument();
    expect(card.getByRole("button", { name: /^第 1 份.*，运行中$/ })).toBeInTheDocument();
    expect(card.queryByText("第 6 份")).not.toBeInTheDocument();
    await click(card.getByRole("button", { name: /^额度页加一行重置时间/ }));
    expect(window.location.hash).toBe("#/t/k-quota?open=w%3Awquota");
    await click(card.getByRole("button", { name: "查看其余 2 个" }));
    expect(await beside().findByRole("button", { name: /第 6 份/ })).toBeInTheDocument();
  });

  test("a running one is only said to run, whatever it does", async () => {
    await open("#/tasks/running", { prepare: (world) => world.changeTask("k-feedback", { state: "running" }) });
    expect(await page().findByText("运行中", { selector: "small" })).toBeInTheDocument();
    const row = document.querySelector('#side [data-row="k-feedback"]')!;
    expect(row).toHaveTextContent(/^整理上周的用户反馈$/);
    expect(row.querySelector(".run")).not.toBeNull();
  });

  test("strength and model picked one after the other are both kept", async () => {
    const r = await open("#/t/k-feedback", {
      prepare: (world) => {
        const models = ["fast-1", "deep-2"].map((id) => ({ id, title: id, source: "demo", usual: true, context_window: null, context_window_from: null }));
        world.change("/api/models", { models, default_model: "fast-1" });
      },
    });
    await click(page().findByRole("button", { name: /^模型 / }));
    await click(screen.getByRole("button", { name: "最高" }));
    await click(screen.getByRole("menuitem", { name: "deep-2" }));
    const picked = r.world.writes.filter((w) => w.path === "/api/sessions/k-feedback" && w.method === "PATCH").map((w) => w.body);
    expect(picked).toEqual([{ effort: "max" }, { model: "deep-2" }]);
  });

  test("a Worker's box shows the model it runs on, not its Bot's", async () => {
    const r = await open("#/t/k-quota?open=w:wquota", {
      prepare: (world) => {
        const workers = world.get<{ items: Worker[] }>("/api/workers").items;
        const engine = workers.find((w) => w.id === "claude_code")!;
        Object.assign(engine, { models: [{ id: "s-1", name: "S" }, { id: "o-1", name: "O" }], default_model: "s-1", default_effort: "medium" });
        world.changeSession("wquota", { model: "s-1", effort: "medium" });
      },
    });
    await choose(beside().findByRole("button", { name: /^模型 S，/ }), "O");
    expect(await beside().findByRole("button", { name: /^模型 O，/ })).toBeInTheDocument();
    expect(r.world.writes.at(-1)).toMatchObject({ path: "/api/sessions/wquota", body: { model: "o-1" } });
  });

  test("one that finishes in a tab behind others is not seen yet", async () => {
    const seen = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    const r = await open("#/t/k-quota");
    act(() => void r.world.changeTask("k-quota", { state: "done", seen: false }));
    await act(() => new Promise((done) => setTimeout(done, 20)));
    expect(r.world.writes).toEqual([]);
    seen.mockReturnValue("visible");
    act(() => void document.dispatchEvent(new Event("visibilitychange")));
    await waitFor(() => expect(r.world.writes).toContainEqual({ method: "PATCH", path: "/api/tasks/k-quota", body: { seen: true } }));
    seen.mockRestore();
  });

  test("its menu renames it, hands it to another Bot and puts it away", async () => {
    const r = await open("#/t/k-feedback");
    const more = () => page().findByRole("button", { name: "更多操作" });
    await choose(more(), "重命名");
    const box = await dialog();
    type(box.getByRole("textbox", { name: "名称" }), "用户反馈周报");
    await click(box.getByRole("button", { name: "确定" }));
    expect(await page().findByText("用户反馈周报")).toBeInTheDocument();
    await choose(more(), "更换 Bot");
    await click(screen.getByRole("menuitem", { name: "评审" }));
    await choose(more(), "归档");
    await waitFor(() => expect(r.world.writes.filter((w) => w.method === "PATCH").map((w) => w.body)).toEqual([{ title: "用户反馈周报" }, { bot_id: "review" }, { archived: true }]));
    expect(window.location.hash).toBe("#/");
  });
});

describe("the list of tasks", () => {
  test("shows every one that is not archived, by day; a tab, a Bot and words narrow it on the server", async () => {
    await open("#/tasks");
    expect(await page().findByRole("button", { name: /^额度页写清楚重置时间/ })).toBeInTheDocument();
    expect(page().getByRole("button", { name: /^整理上周的用户反馈/ })).toBeInTheDocument();
    await click(page().getByRole("button", { name: "已完成" }));
    await waitFor(() => expect(page().queryByRole("button", { name: /^额度页写清楚重置时间/ })).not.toBeInTheDocument());
    expect(page().getByRole("button", { name: /^整理上周的用户反馈/ })).toBeInTheDocument();
    await choose(page().getByRole("button", { name: "Bot" }), "主 Bot");
    await waitFor(() => expect(page().queryByRole("button", { name: /^整理上周的用户反馈/ })).not.toBeInTheDocument());
    type(page().getByRole("searchbox", { name: "搜索任务" }), "没有这样的");
    expect(await page().findByText("无匹配结果")).toBeInTheDocument();
  });

  test("what Bots do on their own stands in one list, whoever does it", async () => {
    await open("#/tasks");
    await click(page().findByRole("button", { name: "自动化" }));
    expect(await page().findByRole("button", { name: /^早报/ })).toBeInTheDocument();
    // A plugin's own chore is on the plugin's page.
    expect(page().queryByRole("button", { name: /^检查 PR 更新/ })).not.toBeInTheDocument();
    await choose(page().getByRole("button", { name: "Bot" }), /客服/);
    expect(page().queryByRole("button", { name: /^早报/ })).not.toBeInTheDocument();
    await click(page().getByRole("button", { name: /^relaydesk 日报/ }));
    expect(window.location.hash).toBe("#/b/cs/auto");
  });

  test("a list that cannot be read says so instead of being empty", async () => {
    const r = await open("#/new");
    r.server.use(http.get("*/api/tasks", () => HttpResponse.json({ error: { code: "x", message: "x" } }, { status: 500 })));
    await visit("#/tasks/done");
    expect(await screen.findByText("部分内容加载失败")).toBeInTheDocument();
    r.server.resetHandlers();
  });
});
