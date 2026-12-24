import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import type { AgentPlugin, Plugin, PluginDetail, PluginSettings, Shape } from "../api/types";
import type { MockWorld } from "../mock/world";
import { renderApp } from "../test/renderApp";
import { choose, click, dialog, left, page, retype, send, type, visit } from "../test/user";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const open = async (hash: string, prepare?: (world: MockWorld) => void) => {
  const r = await renderApp(hash, { prepare });
  cleanup = r.cleanup;
  return r;
};

const MANIFEST = {
  name: "weather",
  title: "天气",
  settings: [
    { key: "city", title: "城市", type: "string", required: true },
    { key: "unit", title: "单位", type: "choice", options: [{ value: "c", label: "摄氏" }, { value: "f", label: "华氏" }], advanced: true },
  ],
  secrets: [{ key: "api_key", title: "API key", required: true }],
  actions: [{ name: "warn", title: "发预警", ask: true }],
  events: [{ name: "storm", title: "要下暴雨" }],
  views: [{ name: "today", title: "今天天气", places: ["home", "page"] }],
  brings: { openers: [{ name: "map", title: "天气图", extensions: ["grib"] }] },
};

/** A plugin nothing in the shell has heard of. */
const withWeather = (over: Partial<Plugin> = {}) => (world: MockWorld) => {
  const list = world.get<{ items: Plugin[] }>("/api/plugins");
  const like = world.get<PluginDetail>("/api/plugins/github_prs");
  const plugin = { ...like, id: "weather", name: "天气", desc: "看天气", icon: "web", examples: [], bundled: true, manifest: MANIFEST, ...over } as unknown as PluginDetail;
  list.items.push(plugin);
  world.set("/api/plugins/weather", plugin);
  world.set("/api/plugins/weather/settings", { values: {}, secrets_configured: [], fields: MANIFEST.settings, secret_fields: MANIFEST.secrets } as unknown as PluginSettings);
  const view = { id: "weather.today", title: "今天天气", icon: "web", plugin_id: "weather", plugin_name: "天气", places: ["home", "page"], needs: null };
  world.get<{ items: unknown[] }>("/api/views").items.push(view);
  const shape: Shape = { type: "metrics", items: [{ label: "北京", value: "3°" }] } as never;
  world.set("/api/views/weather.today", { ...view, data: shape });
  world.get<{ items: unknown[] }>("/api/events").items.push({ id: "weather.storm", plugin_id: "weather", plugin_name: "天气", icon: "web", title: "要下暴雨", description: "", data: {} });
  for (const bot of ["main", "cs", "work", "review"]) {
    const plugins = world.get<{ items: AgentPlugin[] }>(`/api/agents/${bot}/plugins`);
    plugins.items.push({ plugin_id: "weather", name: "天气", icon: "web", desc: "看天气", on: true, engine: false, fields: [], values: {}, actions: [{ id: "weather.warn", title: "发预警", mode: "ask" }] });
  }
};

describe("a plugin's page is drawn from its manifest", () => {
  test("one the shell never heard of is connected, set up, granted, shown and given to a Bot", async () => {
    const r = await open("#/plugins/weather", withWeather({ enabled: false }));
    await click(page().findByRole("button", { name: "连接" }));
    const box = await dialog();
    type(box.getByLabelText(/^城市/), "北京");
    await click(box.getByRole("button", { name: "连接" }));
    // What is still missing is asked for before anything is saved.
    expect(await box.findByText("这一项要填")).toBeInTheDocument();
    type(box.getByLabelText(/^API key/), "k-1");
    await click(box.getByRole("button", { name: "连接" }));
    expect(await screen.findByText("已连接 天气")).toBeInTheDocument();
    expect(r.world.writes[0]).toMatchObject({ path: "/api/plugins/weather/settings", body: { city: "北京", api_key: "k-1" } });

    expect(await page().findByRole("heading", { name: "设置" })).toBeInTheDocument();
    retype(await page().findByRole("textbox", { name: /^城市/ }), "上海");
    await waitFor(() => expect(r.world.writes).toContainEqual({ method: "PUT", path: "/api/plugins/weather/settings", body: { city: "上海" } }));
    expect(page().queryByText("单位")).not.toBeInTheDocument();
    await click(page().getByRole("button", { name: "不常改的，还有 1 项" }));
    expect(page().getByText("单位")).toBeInTheDocument();

    expect(page().getByRole("switch", { name: "relaydesk 客服能用 天气" })).toBeInTheDocument();
    expect(page().getByText("能打开天气图")).toBeInTheDocument();
    expect(left().getByRole("button", { name: "今天天气" })).toBeInTheDocument();
    await click(page().getByRole("switch", { name: "今天天气显示在左边栏" }));
    await waitFor(() => expect(left().queryByRole("button", { name: "今天天气" })).not.toBeInTheDocument());

    let rule: unknown;
    r.server.use(
      http.post("*/api/schedules", async ({ request }) => {
        rule = await request.json();
        return HttpResponse.json(r.world.get<{ items: unknown[] }>("/api/schedules").items[0] as never, { status: 201 });
      }),
    );
    await click(page().getByRole("button", { name: "交给 Bot" }));
    const asked = await dialog();
    type(asked.getByLabelText(/^做什么/), "提醒我带伞");
    await click(asked.getByRole("button", { name: "保存" }));
    await waitFor(() => expect(rule).toEqual({ title: "提醒我带伞", message: "提醒我带伞", agent_id: "main", event: "weather.storm", enabled: true }));

    await visit("#/");
    expect(await page().findByRole("region", { name: "今天天气" })).toHaveTextContent("3°北京");
  });

  test("one that broke says so in the owner's language and is tried again", async () => {
    await open("#/plugins/weather", withWeather({ error: true, sub: "Traceback (most recent call last)" } as Partial<Plugin>));
    expect(await page().findByText("没能启动")).toBeInTheDocument();
    expect(page().queryByText(/Traceback/)).not.toBeInTheDocument();
    expect(page().getByRole("button", { name: "再试一次" })).toBeInTheDocument();
  });

  test("one that hands over nonsense breaks its own card and nothing else", async () => {
    await open("#/", (world) => {
      withWeather({ enabled: true })(world);
      world.set("/api/views/weather.today", { ...world.get<object>("/api/views/weather.today"), data: { type: "metrics", items: null } });
    });
    const card = await page().findByRole("region", { name: "今天天气" });
    expect(await within(card).findByText("它给的内容显示不了")).toBeInTheDocument();
    expect(left().getByRole("button", { name: "插件" })).toBeInTheDocument();
    expect(page().getByRole("region", { name: "值得你看" })).toBeInTheDocument();
  });

  test("a secret is never shown, only that there is one", async () => {
    const r = await open("#/plugins/weather", (world) => {
      withWeather()(world);
      world.change<PluginSettings>("/api/plugins/weather/settings", { values: { city: "北京" }, secrets_configured: ["api_key"] });
    });
    const key = await page().findByLabelText(/^API key/);
    expect(key).toHaveAttribute("type", "password");
    expect(key).toHaveValue("");
    expect(r.world.writes).toEqual([]);
  });

  test("one from the market is trusted first; saying no installs nothing", async () => {
    const r = await open("#/plugins/prakta-plugins%3Am-slack");
    await click(page().findByRole("button", { name: "连接" }));
    const box = await dialog();
    expect(box.getByText(/它的代码在 Prakta 里直接运行/)).toBeInTheDocument();
    await click(box.getByRole("button", { name: "取消" }));
    expect(r.world.writes).toEqual([]);
  });
});

describe("the workshop", () => {
  test("draws the page while the manifest is written, and hands it to the Bot once changed", async () => {
    const r = await open("#/plugins/new");
    const box = page().getByRole("textbox", { name: "插件清单" });
    type(box, JSON.stringify({ name: "stocks", title: "股价", settings: [{ key: "code", title: "代码", type: "string" }] }));
    expect(page().getByRole("heading", { name: "股价" })).toBeInTheDocument();
    type(box, '{ "name": "stocks", ');
    expect(page().getByRole("status")).toHaveTextContent("格式不对");
    // The last sound one stays drawn.
    expect(page().getByRole("heading", { name: "股价" })).toBeInTheDocument();
    // It is not left out unsaid.
    const say = page().getByRole("textbox", { name: "说说要接什么，Bot 替你写" });
    await send(say, "看股价");
    expect(await screen.findByText(/^清单还没写对/)).toBeInTheDocument();
    expect(say).toHaveValue("看股价");
    expect(r.world.writes).toEqual([]);
    type(box, '{ "name": "stocks" }');
    await send(page().getByRole("textbox", { name: "说说要接什么，Bot 替你写" }), "看股价");
    await waitFor(() => expect(r.world.writes[0]).toMatchObject({ path: "/api/tasks" }));
    expect((r.world.writes[0]!.body as { prompt: string }).prompt).toMatch(/^做一个插件：看股价\n\n照这份清单做：\n\n```json\n{ "name": "stocks" }\n```$/);
  });
});

test("a time with several Bots: a rule is made in words and can be turned off", async () => {
  const r = await open("#/b/cs/auto");
  let made: unknown;
  r.server.use(
    http.post("*/api/schedules", async ({ request }) => {
      made = await request.json();
      return HttpResponse.json(r.world.get<{ items: unknown[] }>("/api/schedules").items[0] as never, { status: 201 });
    }),
  );
  await click(page().findByRole("button", { name: "添加" }));
  await choose((await dialog()).getByRole("button", { name: "哪天" }), "工作日");
  type((await dialog()).getByLabelText("几点"), "09:15");
  type((await dialog()).getByLabelText(/^做什么/), "看看有没有人没回");
  await click((await dialog()).getByRole("button", { name: "保存" }));
  await waitFor(() => expect(made).toEqual({ title: "看看有没有人没回", message: "看看有没有人没回", agent_id: "cs", when: "工作日 09:15", enabled: true }));
  await click(page().getByRole("switch", { name: "relaydesk 日报" }));
  await waitFor(() => expect(r.world.writes.at(-1)).toMatchObject({ method: "PATCH", body: { enabled: false } }));
});

test("a slow action goes on when its box is closed, and cannot be started twice", async () => {
  const r = await open("#/today", (world) => {
    withWeather()(world);
    const input = [{ key: "to", title: "发给谁", type: "string", required: true }];
    const warn = { id: "weather.warn", plugin_id: "weather", title: "发预警", description: "", icon: "web", input, by: ["owner"], ask: false };
    world.get<{ items: unknown[] }>("/api/actions").items.push(warn);
    const today = world.get<object>("/api/views/weather.today");
    const data = { type: "markdown", text: "要下雨", actions: [{ action: "weather.warn", input: {}, label: "提醒大家" }] };
    world.set("/api/views/weather.today", { ...today, data });
  });
  let done = () => {};
  let runs = 0;
  r.server.use(
    http.post("*/api/actions/weather.warn/run", async () => {
      runs++;
      await new Promise<void>((resolve) => (done = resolve));
      return HttpResponse.json({ id: "a1", action_id: "weather.warn", title: "发预警", status: "done", text: "提醒过了", shape: null });
    }),
  );
  const start = await page().findByRole("button", { name: "提醒大家" });
  await click(start);
  const box = await dialog();
  type(box.getByRole("textbox", { name: "发给谁" }), "大家");
  await click(box.getByRole("button", { name: "发预警" }));
  await click(box.getByRole("button", { name: "先关上" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(start).toBeDisabled();
  await waitFor(() => expect(runs).toBe(1));
  await visit("#/skills");
  await visit("#/today");
  const again = await page().findByRole("button", { name: "提醒大家" });
  expect(again).toBeDisabled();
  done();
  expect(await screen.findByText("提醒过了")).toBeInTheDocument();
  await waitFor(() => expect(again).toBeEnabled());
});
