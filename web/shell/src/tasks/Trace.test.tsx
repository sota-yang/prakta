import { act, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { SessionTrace, TraceStep } from "../api/types";
import { renderApp } from "../test/renderApp";
import { beside, click, visit } from "../test/user";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  vi.useRealTimers();
});

const open = async (opts?: Parameters<typeof renderApp>[1]) => {
  const r = await renderApp("#/t/k-quota?open=trace", opts);
  cleanup = r.cleanup;
  await beside().findByText("模型调用");
  return r;
};
const row = (name: RegExp) => beside().findByRole("button", { name });
/** What stands under an opened row. */
const under = (button: HTMLElement) => within(button.nextElementSibling as HTMLElement);

describe("what a task did", () => {
  test("a call holds its tools, a Worker stands under the one that started it", async () => {
    await open();
    expect(beside().getAllByText(/^第 \d+ 次调用$/)).toHaveLength(5);
    const call = await row(/第 1 次调用 我让 Claude Code 在单独的分支上改/);
    await click(call);
    const started = under(call).getByRole("button", { name: /额度页加一行重置时间/ });
    await click(started);
    expect(await under(started).findByText(/worker: claude_code/)).toBeInTheDocument();
    const worker = under(started).getByRole("button", { name: /Claude Code 额度页加一行重置时间/ });
    await click(worker);
    const bash = under(worker).getByRole("button", { name: /^Bash make check/ });
    await click(bash);
    await waitFor(() => expect(bash.nextElementSibling).toHaveTextContent("make check"));
    await click(under(worker).getByRole("button", { name: "打开 Worker 的对话" }));
    expect(window.location.hash).toBe("#/t/k-quota?open=w%3Awquota");
  });

  test("a call says how large its context was and what filled it", async () => {
    await open();
    const call = await row(/第 5 次调用/);
    await click(call);
    const context = under(call).getByRole("button", { name: "上下文" });
    await click(context);
    expect(await under(context).findByText(/按默认的上下文长度 12\.8 万 计算/)).toBeInTheDocument();
    const memory = under(context).getByRole("button", { name: /^记忆/ });
    await click(memory);
    expect(memory.nextElementSibling).not.toBeEmptyDOMElement();
    const messages = under(context).getByRole("button", { name: /^收到的消息/ });
    await click(messages);
    expect(under(messages).getByRole("button", { name: /额度页上写清楚每天几点重置/ })).toBeInTheDocument();
  });

  test("only failures leaves the failed step in sight, with what it is part of", async () => {
    await open({
      prepare: (world) => {
        const path = "/api/sessions/k-quota/trace";
        const trace = structuredClone(world.get<SessionTrace>(path));
        const tool = trace.steps.find((s) => s.text === "make check")!;
        tool.state = "failed";
        trace.totals.failed = 1;
        world.set(path, trace);
      },
    });
    expect(beside().queryByRole("button", { name: /^Bash make check/ })).toBeNull();
    await click(beside().getByRole("button", { name: "只看失败" }));
    expect(beside().getByRole("button", { name: /^Bash make check.*失败/ })).toBeInTheDocument();
    expect(beside().getAllByText(/^第 \d+ 次调用$/)).toHaveLength(1);
    expect(beside().queryByRole("button", { name: "上下文" })).toBeNull();
    await click(beside().getByRole("button", { name: "只看失败" }));
    expect(beside().getAllByText(/^第 \d+ 次调用$/)).toHaveLength(5);
  });

  test("it is read again while a Worker is at it, though the Bot is not", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const path = "/api/sessions/k-quota/trace";
    const r = await open({
      prepare: (world) => {
        world.changeSession("k-quota", { status: "idle" });
        world.changeTask("k-quota", { state: "running" });
      },
    });
    const trace = structuredClone(r.world.get<SessionTrace>(path));
    trace.steps.push({ ...trace.steps.at(-1)!, id: "k-quota:99", text: "看完报告了" });
    r.world.set(path, trace);
    await act(() => vi.advanceTimersByTimeAsync(4100));
    expect(await row(/第 6 次调用 看完报告了/)).toBeInTheDocument();
  });

  test("a task that did nothing yet, and one that cannot be read, say so", async () => {
    const nothing: SessionTrace = {
      session_id: "k-quota",
      started_at: null,
      ended_at: null,
      totals: { seconds: 0, calls: 0, tools: 0, failed: 0, tokens: { input: 0, cached: 0, output: 0 } },
      steps: [] as TraceStep[],
    };
    const first = await renderApp("#/t/k-quota?open=trace", { prepare: (world) => world.set("/api/sessions/k-quota/trace", nothing) });
    expect(await beside().findByText("暂无步骤")).toBeInTheDocument();
    first.cleanup();
    const second = await renderApp("#/t/k-quota");
    cleanup = second.cleanup;
    second.server.use(http.get("*/api/sessions/k-quota/trace", () => HttpResponse.json({ error: { code: "x", message: "x" } }, { status: 500 })));
    await visit("#/t/k-quota?open=trace");
    expect(await beside().findByText("加载失败，请稍后重试")).toBeInTheDocument();
  });
});
