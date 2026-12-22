import { fireEvent, waitFor, within } from "@testing-library/react";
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

const modelSlot = () => document.querySelector<HTMLElement>('[data-pane="main"] .comp .no-m');

describe("the composer's model", () => {
  test("with model choices it is a picker that writes the agent's model", async () => {
    const r = renderApp("#/s/dm-cs");
    cleanup = r.cleanup;
    const patched: unknown[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PATCH") void request.clone().json().then((b) => patched.push(b));
    });
    const pick = await waitFor(() => {
      const b = modelSlot()?.querySelector<HTMLButtonElement>("button.pick");
      if (!b) throw new Error("no model picker");
      return b;
    });
    fireEvent.click(pick);
    const menu = await waitFor(() => document.querySelector<HTMLElement>(".menu")!);
    fireEvent.click(within(menu).getByText("claude-sonnet-5-5"));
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
      const s = modelSlot();
      if (!s?.querySelector(".pick")) throw new Error("no model slot");
      return s;
    });
    expect(slot.querySelector("button")).toBeNull();
    expect(slot.querySelector(".pick.static")).toHaveAttribute("title", "没有其他可选模型，请先在 设置 → 模型 中添加");
    expect(slot.textContent).toContain("deepseek-v4.1-flash");
  });

  test("the right pane's model picker is disabled, with why, when there is nothing to pick", async () => {
    const r = renderApp("#/s/dm-cs?pane=afiles", { width: 1440 });
    cleanup = r.cleanup;
    r.server.use(
      http.get("*/api/models", () => HttpResponse.json({ ...example<object>("getModels"), agent_model_choices: [] })),
    );
    await waitFor(() => expect(r.client.getQueryData(qk.models)).toBeTruthy());
    const picker = await waitFor(() => {
      const b = document.querySelector<HTMLButtonElement>("#rp .rctx .pick");
      if (!b) throw new Error("no pane picker");
      return b;
    });
    expect(picker).toBeDisabled();
    expect(picker).toHaveAttribute("title", "没有其他可选模型，请先在 设置 → 模型 中添加");
  });
});
