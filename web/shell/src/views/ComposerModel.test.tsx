import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import { qk } from "../api/liveCache";
import { example } from "../mock/examples";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  cleanup = undefined;
});

const inMain = <T extends HTMLElement>(css: string) => document.querySelector<T>(`[data-pane="main"] ${css}`);
const composerModel = () => inMain<HTMLButtonElement>(".comp button.modelchip");

describe("the composer's model", () => {
  test("an assistant's model is a picker that changes the assistant", async () => {
    const r = renderApp("#/s/dm-cs");
    cleanup = r.cleanup;
    const patched: unknown[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PATCH") void request.clone().json().then((b) => patched.push(b));
    });
    const pick = await waitFor(() => {
      const b = composerModel();
      if (!b) throw new Error("no model picker");
      return b;
    });
    fireEvent.click(pick);
    const picker = await screen.findByRole("dialog");
    expect(picker).toHaveTextContent("「relaydesk 客服」的所有对话都用它");
    fireEvent.click(within(picker).getByText("claude-sonnet-5-5"));
    await waitFor(() => expect(patched).toEqual([{ model: "claude-sonnet-5-5" }]));
  });

  test("with no model to switch to it is not a button, and says why", async () => {
    const r = renderApp("#/s/dm-cs");
    cleanup = r.cleanup;
    r.server.use(
      http.get("*/api/models", () => HttpResponse.json({ ...example<object>("getModels"), agent_model_choices: [] })),
    );
    await waitFor(() => expect(r.client.getQueryData(qk.models)).toBeTruthy());
    const slot = await waitFor(() => {
      const s = inMain(".comp .pick.static");
      if (!s) throw new Error("no model");
      return s;
    });
    expect(slot.closest("button")).toBeNull();
    expect(slot).toHaveAttribute("title", "还没有别的模型可选，在 设置 → 模型来源 里添加");
    expect(slot.textContent).toContain("deepseek-v4.1-flash");
  });

  test("a coding agent's conversation changes its own model from the next message on", async () => {
    const r = renderApp("#/s/w502?mode=pro");
    cleanup = r.cleanup;
    const patched: unknown[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PATCH") void request.clone().json().then((b) => patched.push(b));
    });
    await waitFor(() => expect(composerModel()).toHaveTextContent("Opus 5.5 · 高"));
    fireEvent.click(composerModel()!);
    const picker = await screen.findByRole("dialog");
    fireEvent.click(within(picker).getByRole("radio", { name: "极高" }));
    await waitFor(() => expect(patched).toEqual([{ model: "claude-opus-5-5", effort: "xhigh" }]));
    await waitFor(() => expect(composerModel()).toHaveTextContent("Opus 5.5 · 极高"));
  });

  test("another agent's model says it starts a new conversation, and does so on the next message", async () => {
    // Its work is done: only then can someone else take the branch over.
    const r = renderApp("#/s/r502?mode=pro");
    cleanup = r.cleanup;
    const created: Record<string, unknown>[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && /\/api\/sessions$/.test(request.url)) void request.clone().json().then((b) => created.push(b as Record<string, unknown>));
    });
    await waitFor(() => expect(composerModel()).not.toBeNull());
    fireEvent.click(composerModel()!);
    fireEvent.click(within(await screen.findByRole("dialog")).getByText("Sonnet 5.5"));
    const note = await screen.findByText(/下一条消息会交给 Claude Code，另开一个对话/);
    expect(note).toBeInTheDocument();
    expect(created).toHaveLength(0);
    const box = inMain<HTMLTextAreaElement>(".comp textarea")!;
    fireEvent.change(box, { target: { value: "接着补测试" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(created).toHaveLength(1));
    expect(created[0]).toMatchObject({
      worker: "cc",
      prompt: "接着补测试",
      model: "claude-sonnet-5-5",
      branch: { mode: "existing", name: "fix-502" },
    });
  });
});
