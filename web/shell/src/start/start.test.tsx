import { screen, waitFor, within } from "@testing-library/react";
import { delay, http, HttpResponse } from "msw";
import { afterEach, expect, test } from "vitest";
import type { ModelsConfig, Plugin } from "../api/types";
import type { MockWorld } from "../mock/world";
import { renderApp } from "../test/renderApp";
import { choose, click, left, page, type } from "../test/user";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const start = async (opts: Parameters<typeof renderApp>[1] = {}, hash = "#/") => {
  const r = await renderApp(hash, { fresh: true, ...opts });
  cleanup = r.cleanup;
  return r;
};
const fill = () => {
  for (const [key, value] of [["address", "https://relay.example/v1"], ["API_KEY", "k-1"]]) type(document.querySelector(`main [name="${key}"]`)!, value!);
};
/** A model is there, and none was picked. */
const withModels = (world: MockWorld) =>
  world.change<ModelsConfig>("/api/models", {
    models: ["a-1", "b-2"].map((id) => ({ id, title: id, source: "demo", usual: false, context_window: null, context_window_from: null })),
    default_model: "a-1",
    suggested_model: "b-2",
  });
const enabled = (world: MockWorld, id: string) => world.get<Plugin>(`/api/plugins/${id}`).enabled;

test("a new instance takes an address and a key, turns on what the machine is signed in to, and leads to the main Bot", async () => {
  const r = await start();
  expect(await page().findByRole("heading", { name: "连接模型服务" })).toBeInTheDocument();
  expect(screen.queryByRole("navigation", { name: "左栏" })).not.toBeInTheDocument();
  await click(page().findByRole("button", { name: "连接" }));
  expect(await page().findAllByText("必填")).toHaveLength(2);
  expect(r.world.writes).toEqual([]);
  fill();
  await click(page().getByRole("button", { name: "连接" }));

  expect(await page().findByRole("button", { name: /^模型 example-large/ })).toBeInTheDocument();
  // The button that was pressed is gone.
  expect(page().getByRole("heading", { name: "完成设置" })).toHaveFocus();
  await choose(page().getByRole("button", { name: /^模型 example-large/ }), "example-code");
  // What acts as the owner in their chats is only turned on by hand.
  expect(await page().findByRole("switch", { name: "启用 飞书" })).toHaveAttribute("aria-checked", "false");
  await click(page().getByRole("switch", { name: "启用 Codex" }));
  await click(page().getByRole("button", { name: "完成" }));
  await waitFor(() => expect(window.location.hash).toBe("#/b/main"));
  expect(r.world.get<ModelsConfig>("/api/models")).toMatchObject({ default_model: "example-code", default_picked: true });
  expect(["claude_code", "github_prs", "codex", "feishu"].map((id) => enabled(r.world, id))).toEqual([true, true, false, false]);
  expect(screen.getByRole("navigation", { name: "左栏" })).toBeInTheDocument();
});

test("a service that does not work says why, and keeps what was typed", async () => {
  const r = await start();
  await page().findByRole("button", { name: "连接" });
  fill();
  r.server.use(http.post("*/api/plugins/model_relay/connect", () => HttpResponse.json({ plugin: r.world.get("/api/plugins/model_relay"), ok: false, text: "API Key 无效" } as never)));
  await click(page().getByRole("button", { name: "连接" }));
  expect(await page().findByRole("alert")).toHaveTextContent("连接失败：API Key 无效");
  expect(page().getByDisplayValue("https://relay.example/v1")).toBeInTheDocument();
});

test("a plugin that cannot be turned on is in nobody's way", async () => {
  const r = await start({ prepare: withModels });
  r.server.use(http.post("*/api/plugins/github_prs/connect", () => HttpResponse.json({ plugin: r.world.get("/api/plugins/github_prs"), ok: false, text: "登录已过期" } as never)));
  await page().findByRole("switch", { name: "启用 GitHub" });
  await click(page().getByRole("button", { name: "完成" }));
  expect(await page().findByText("登录已过期")).toBeInTheDocument();
  expect(page().getAllByRole("status").map((s) => s.textContent)).toEqual(["已启用", "已启用", "失败"]);
  await click(page().getByRole("button", { name: "继续" }));
  await waitFor(() => expect(window.location.hash).toBe("#/b/main"));
  expect(r.world.get<ModelsConfig>("/api/models").default_model).toBe("b-2");
});

test("whatever the address, the way in comes first; another service can be connected instead", async () => {
  await start({ prepare: withModels }, "#/plugins");
  await click(page().findByRole("button", { name: "上一步" }));
  expect(await page().findByRole("heading", { name: "连接模型服务" })).toBeInTheDocument();
});

test("it is opened again from the settings, and left without a change", async () => {
  const r = await start({ fresh: false }, "#/set/about");
  await click(page().findByRole("button", { name: "打开" }));
  expect(await page().findByRole("button", { name: /^模型 deepseek/ })).toBeInTheDocument();
  await click(page().getByRole("button", { name: "取消" }));
  expect(await page().findByRole("heading", { name: "更新与备份" })).toBeInTheDocument();
  expect(r.world.writes).toEqual([]);
  expect(within(screen.getByRole("main")).queryByText("完成设置")).not.toBeInTheDocument();
});

test("a service with a single model leads to the second step like any other", async () => {
  await start({ prepare: (world) => world.change<ModelsConfig>("/api/models", { models: [{ id: "a-1", title: "a-1", source: "demo", usual: false, context_window: null, context_window_from: null }], default_model: "a-1" }) });
  expect(await page().findByRole("heading", { name: "完成设置" })).toBeInTheDocument();
});

test("it cannot be finished while the accounts of this machine are still looked for", async () => {
  await start({
    prepare: (world) => {
      withModels(world);
      world.handlers.unshift(http.get("*/api/plugins/found", () => delay(300).then(() => undefined)));
    },
  });
  expect(await page().findByText("正在检测已登录的账号")).toBeInTheDocument();
  expect(page().getByRole("button", { name: "完成" })).toBeDisabled();
  await page().findByRole("switch", { name: "启用 GitHub" });
  expect(page().getByRole("button", { name: "完成" })).toBeEnabled();
});

test("once done it stays done: a service that is away is said where a model is picked", async () => {
  const away = (world: MockWorld) => world.change<ModelsConfig>("/api/models", { models: [], default_model: "" });
  await start({ fresh: false, prepare: away }, "#/new");
  expect(await left().findByRole("button", { name: /^今天/ })).toBeInTheDocument();
  await choose(page().findByRole("button", { name: /暂无模型/ }), "连接模型服务");
  expect(window.location.hash).toBe("#/set/model");
});
