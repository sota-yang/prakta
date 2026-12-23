import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import type { Machine } from "../api/types";
import { example } from "../mock/examples";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const main = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;

async function boot(hash = "#/bots") {
  const r = renderApp(hash);
  cleanup = r.cleanup;
  await waitFor(() => expect(main()).not.toBeNull());
  return r;
}

const card = async (name: string) => (await within(main()).findByRole("button", { name })).closest<HTMLElement>(".assistant")!;

async function pick(name: string, item: string) {
  fireEvent.click(await within(await card(name)).findByRole("button", { name: `${name}的更多操作` }));
  fireEvent.click(await screen.findByText(item, { selector: ".menu *" }));
}

describe("assistants page", () => {
  test("everyone who can be asked, everyday ones apart from the coding ones", async () => {
    await boot();
    const names = async (title: string) =>
      [...((await within(main()).findByRole("heading", { name: title })).nextElementSibling!.querySelectorAll(".opens"))].map(
        (b) => b.textContent,
      );
    await card("Claude Code");
    expect(await names("日常")).toEqual(["我的助理", "relaydesk 客服", "工作", "评审"]);
    expect(await names("写代码")).toEqual(["Claude Code", "Codex", "noeta"]);
  });

  test("a card says where the assistant is used, on what, and whether it is at work", async () => {
    await boot();
    const support = await card("relaydesk 客服");
    await waitFor(() => expect(support.textContent).toContain("管着 2 处聊天"));
    expect(support.textContent).toContain("等你答复");
    expect((await card("评审")).textContent).toMatch(/在这里用.*空闲/);
    const coder = await card("Codex");
    await waitFor(() => expect(coder.textContent).toMatch(/开发机.*GPT-5\.6-Sol · 中.*空闲/));
    expect(coder.textContent).not.toContain("Mac");
  });

  test("a coding assistant is called not installed only once a machine said so", async () => {
    const machine = example<{ items: Machine[] }>("listMachines")!.items[0]!;
    const missing = { worker_id: "codex", machine_id: machine.id, name: "Codex", state: "missing" as const };
    const r = renderApp("#/bots");
    cleanup = r.cleanup;
    r.server.use(http.get("*/api/machines", () => HttpResponse.json({ items: [{ ...machine, workers: [missing] }] })));
    await waitFor(() => expect(main()).not.toBeNull());
    const codex = await card("Codex");
    await waitFor(() => expect(codex.textContent).toContain("还没安装"));
    expect((await card("Claude Code")).textContent).not.toContain("还没安装");
  });

  test("a card starts a conversation with that assistant", async () => {
    await boot();
    fireEvent.click(within(await card("工作")).getByRole("button", { name: "工作" }));
    await waitFor(() => expect(window.location.hash).toBe("#/?who=work"));
    expect(await within(main()).findByText("工作", { selector: ".pick, .pick *" })).toBeInTheDocument();
  });

  test("editing, a schedule and the files are in the card's menu", async () => {
    await boot();
    await pick("工作", "编辑");
    await waitFor(() => expect(window.location.hash).toBe("#/editbot/work"));
    cleanup?.();
    await boot();
    await pick("工作", "定时任务");
    await waitFor(() => expect(window.location.hash).toBe("#/newsched/work"));
    cleanup?.();
    await boot();
    await pick("工作", "文件");
    expect(await within(document.getElementById("rp")!).findByText("SOUL.md")).toBeInTheDocument();
    cleanup?.();
    await boot();
    await pick("Codex", "默认模型和设置");
    await waitFor(() => expect(window.location.hash).toBe("#/plug?id=codex"));
  });

  test("新建助手 opens its page", async () => {
    await boot();
    fireEvent.click(await within(main()).findByRole("button", { name: "新建助手" }));
    await waitFor(() => expect(window.location.hash).toBe("#/newbot"));
  });

  test("without a coding assistant it says where to get one", async () => {
    const r = await boot();
    await card("Codex");
    r.server.use(http.get("*/api/workers", () => HttpResponse.json({ ...example<object>("listWorkers"), items: [] })));
    await r.client.invalidateQueries({ queryKey: ["workers"] });
    fireEvent.click(await within(main()).findByRole("button", { name: "去连接一个" }));
    await waitFor(() => expect(window.location.hash).toBe("#/plug?kind=worker"));
    expect(await screen.findByRole("button", { name: "写代码" })).toHaveAttribute("aria-pressed", "true");
  });
});
