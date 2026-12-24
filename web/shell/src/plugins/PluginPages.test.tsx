import { act, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import type { AgentPlugin, Plugin, PluginDetail, PluginSettings, Shape } from "../api/types";
import type { MockWorld } from "../mock/world";
import { renderApp } from "../test/renderApp";
import { beside, choose, click, dialog, left, page, send, type, visit } from "../test/user";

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
  secrets: [{ key: "api_key", title: "API Key", required: true }],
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

/** The bot, then the owner's account. */
const withoutLogin = (world: MockWorld) => {
  world.change<Plugin>("/api/plugins/feishu", { enabled: false });
  Object.assign(world.accountsOf("feishu")[1]!, { ok: false, account: null });
};

describe("a plugin's page is drawn from its manifest", () => {
  test("one the shell never heard of is connected, set up, granted, shown and given to a Bot", async () => {
    const r = await open("#/plugins/weather", withWeather({ enabled: false }));
    // It cannot work yet: the main Bot takes over and asks for what is missing.
    await click(page().findByRole("button", { name: "启用" }));
    expect(await beside().findByText("配置「天气」")).toBeInTheDocument();
    const asked = within(await beside().findByRole("article", { name: "待确认：填写「天气」的设置" }));
    type(await asked.findByRole("textbox", { name: "城市" }), "北京");
    await click(asked.getByRole("button", { name: "保存" }));
    expect(await asked.findByText("必填")).toBeInTheDocument();
    type(asked.getByLabelText("API Key"), "k-1");
    await click(asked.getByRole("button", { name: "保存" }));
    await waitFor(() => expect(r.world.writes).toHaveLength(4));
    // The values go to the plugin and nowhere else.
    expect(r.world.writes).toEqual([
      { method: "POST", path: "/api/plugins/weather/connect", body: {} },
      { method: "POST", path: "/api/setup/plugin/weather/messages", body: {} },
      { method: "PUT", path: "/api/plugins/weather/settings", body: { city: "北京", api_key: "k-1" } },
      { method: "POST", path: expect.stringMatching(/^\/api\/asks\/.+\/answer$/), body: { text: "已填写" } },
    ]);
    expect(await beside().findByText("已启用")).toBeInTheDocument();
    expect(screen.queryByText(/k-1/)).not.toBeInTheDocument();

    expect(await page().findByRole("textbox", { name: "城市" })).toHaveValue("北京");
    expect(page().queryByText("单位")).not.toBeInTheDocument();
    await click(page().getByRole("button", { name: "高级设置" }));
    expect(page().getByText("单位")).toBeInTheDocument();

    expect(await page().findByRole("switch", { name: "允许 relaydesk 客服使用天气" })).toBeInTheDocument();
    expect(page().getByText("天气图")).toBeInTheDocument();
    expect(left().getByRole("button", { name: "今天天气" })).toBeInTheDocument();
    await click(page().getByRole("switch", { name: "今天天气显示在左侧栏" }));
    await waitFor(() => expect(left().queryByRole("button", { name: "今天天气" })).not.toBeInTheDocument());

    let rule: unknown;
    r.server.use(
      http.post("*/api/schedules", async ({ request }) => {
        rule = await request.json();
        return HttpResponse.json(r.world.get<{ items: unknown[] }>("/api/schedules").items[0] as never, { status: 201 });
      }),
    );
    await click(page().getByRole("button", { name: "添加自动化" }));
    const box = await dialog();
    type(box.getByLabelText(/^执行内容/), "提醒我带伞");
    await click(box.getByRole("button", { name: "保存" }));
    await waitFor(() => expect(rule).toEqual({ title: "提醒我带伞", message: "提醒我带伞", agent_id: "main", event: "weather.storm", enabled: true }));

    await visit("#/");
    expect(await page().findByRole("region", { name: "今天天气" })).toHaveTextContent("3°北京");
  });

  test("one that broke says so in the owner's language and is tried again", async () => {
    await open("#/plugins/weather", withWeather({ error: true, sub: "Traceback (most recent call last)" } as Partial<Plugin>));
    expect(await page().findByText("启动失败")).toBeInTheDocument();
    expect(page().queryByText(/Traceback/)).not.toBeInTheDocument();
    expect(page().getByRole("button", { name: "重试" })).toBeInTheDocument();
  });

  test("one that hands over nonsense breaks its own card and nothing else", async () => {
    await open("#/", (world) => {
      withWeather({ enabled: true })(world);
      world.set("/api/views/weather.today", { ...world.get<object>("/api/views/weather.today"), data: { type: "metrics", items: null } });
    });
    const card = await page().findByRole("region", { name: "今天天气" });
    expect(await within(card).findByText("内容无法显示")).toBeInTheDocument();
    expect(left().getByRole("button", { name: "插件" })).toBeInTheDocument();
    expect(page().getByRole("region", { name: "资讯" })).toBeInTheDocument();
  });

  test("a secret is never shown, only that there is one", async () => {
    const r = await open("#/plugins/weather", (world) => {
      withWeather()(world);
      world.change<PluginSettings>("/api/plugins/weather/settings", { values: { city: "北京" }, secrets_configured: ["api_key"] });
    });
    const key = await page().findByLabelText(/^API Key/);
    expect(key).toHaveAttribute("type", "password");
    expect(key).toHaveValue("");
    expect(r.world.writes).toEqual([]);
  });

  /** Questions of the main Bot for both settings of 天气, which are now both optional. */
  const asksFor = (world: MockWorld, ...ids: string[]) => {
    const path = "/api/plugins/weather/settings";
    const now = world.get<PluginSettings>(path);
    const optional = (rows: unknown[] | undefined) => rows?.map((f) => ({ ...(f as object), required: false }));
    world.set(path, { ...now, fields: optional(now.fields), secret_fields: optional(now.secret_fields) } as unknown as PluginSettings);
    const ask = (id: string) => ({
      id,
      source: "conversation",
      session_id: "dm-main",
      thing_id: null,
      question: `填写天气的设置 ${id}`,
      options: [],
      allow_text: true,
      fields: { plugin_id: "weather", keys: ["city", "api_key"] },
      state: "open",
      created_at: new Date().toISOString(),
    });
    world.set("/api/asks", { items: ids.map(ask) });
  };
  const asked = async (id: string) => within(await page().findByRole("article", { name: `待确认：填写天气的设置 ${id}` }));

  test("a question for settings takes no empty answer, says what was left out, and can be passed over", async () => {
    const r = await open("#/", (world) => {
      withWeather({ enabled: false })(world);
      asksFor(world, "one", "two");
    });
    const answers = () => r.world.writes.filter((w) => w.path.endsWith("/answer")).map((w) => (w.body as { text: string }).text);
    const one = await asked("one");
    await click(one.findByRole("button", { name: "保存" }));
    expect(await one.findByRole("alert")).toHaveTextContent("请至少填写一项");
    type(one.getByRole("textbox", { name: "城市" }), "北京");
    await click(one.getByRole("button", { name: "保存" }));
    await waitFor(() => expect(answers()).toEqual(["已填写，留空：API Key"]));
    // What was saved meanwhile stands in the next one, and is not written over by it.
    const two = await asked("two");
    await waitFor(() => expect(two.getByRole("textbox", { name: "城市" })).toHaveValue("北京"));
    await click(two.getByRole("button", { name: "暂不填写" }));
    await waitFor(() => expect(answers()).toHaveLength(2));
    expect(answers()[1]).toBe("暂不填写");
  });

  test("a key that is there already is said to be as it was", async () => {
    const r = await open("#/", (world) => {
      withWeather({ enabled: false })(world);
      asksFor(world, "one");
      world.change<PluginSettings>("/api/plugins/weather/settings", { secrets_configured: ["api_key"] });
    });
    const one = await asked("one");
    await click(one.findByRole("button", { name: "保存" }));
    expect(await one.findByRole("alert")).toHaveTextContent("请至少填写一项");
    type(one.getByRole("textbox", { name: "城市" }), "北京");
    await click(one.getByRole("button", { name: "保存" }));
    await waitFor(() => expect(r.world.writes.at(-1)?.body).toEqual({ text: "已填写，未修改：API Key" }));
  });

  test("a field of several lines beside keeps the cursor", async () => {
    await open("#/plugins/weather", (world) => {
      withWeather({ enabled: false })(world);
      const settings = world.get<PluginSettings>("/api/plugins/weather/settings");
      const fields = settings.fields?.map((f) => (f.key === "city" ? { ...f, type: "text" } : f));
      world.change<PluginSettings>("/api/plugins/weather/settings", { fields } as Partial<PluginSettings>);
    });
    await click(page().findByRole("button", { name: "启用" }));
    const city = await beside().findByRole("textbox", { name: "城市" });
    act(() => city.focus());
    type(city, "北京\n上海");
    expect(city).toHaveFocus();
    expect(city).toHaveValue("北京\n上海");
  });

  test("settings a question could not read can be read again", async () => {
    const r = await open("#/new", (world) => {
      withWeather({ enabled: false })(world);
      asksFor(world, "one");
    });
    r.server.use(http.get("*/api/plugins/weather/settings", () => HttpResponse.json({ error: { code: "x", message: "x" } }, { status: 500 })));
    await visit("#/");
    const one = await asked("one");
    await one.findByRole("alert");
    r.server.resetHandlers();
    await click(one.getByRole("button", { name: "重试" }));
    expect(await one.findByRole("textbox", { name: "城市" })).toBeInTheDocument();
  });

  test("one that works is turned on without a word to anyone", async () => {
    const r = await open("#/plugins/news", (world) => world.change<Plugin>("/api/plugins/news", { enabled: false }));
    await click(page().findByRole("button", { name: "启用" }));
    expect(await screen.findByText("已启用 资讯")).toBeInTheDocument();
    expect(r.world.writes).toEqual([{ method: "POST", path: "/api/plugins/news/connect", body: {} }]);
  });

  test("an account is signed in to on a page of the service, which turns the plugin on", async () => {
    const off = (world: MockWorld) => void world.change<Plugin>("/api/plugins/feishu", { enabled: false });
    const r = await open("#/plugins/feishu", off);
    // The machine's own login is good for one of the two.
    expect(await page().findByText("演示账号")).toBeInTheDocument();
    expect(page().getByRole("button", { name: "启用" })).toBeInTheDocument();
    await click(page().getByRole("button", { name: "创建机器人" }));
    expect(await page().findByRole("link", { name: "前往确认" })).toHaveAttribute("href", "https://example.com/confirm");
    expect(page().getByRole("img", { name: "登录二维码" })).toBeInTheDocument();
    expect(await screen.findByText("已连接机器人")).toBeInTheDocument();
    expect(page().getByText("Prakta")).toBeInTheDocument();
    expect(page().queryByRole("link", { name: "前往确认" })).not.toBeInTheDocument();
    await waitFor(() => expect(page().queryByRole("button", { name: "启用" })).not.toBeInTheDocument());
    expect(r.world.writes).toEqual([{ method: "POST", path: "/api/plugins/feishu/accounts/bot/sign-in", body: {} }]);
  });

  test("without any account there is nothing to turn on, and what went wrong is said", async () => {
    await open("#/plugins/feishu", (world) => {
      withoutLogin(world);
      world.accountsOf("feishu")[0]!.sign_in = { state: "failed", url: null, text: "已在飞书中取消", expires_at: null };
    });
    expect(await page().findByText("已在飞书中取消")).toBeInTheDocument();
    expect(page().getByRole("button", { name: "创建机器人" })).toBeEnabled();
    expect(page().queryByRole("button", { name: "启用" })).not.toBeInTheDocument();
  });

  test("a service that did not answer is asked again without signing in", async () => {
    const r = await open("#/plugins/feishu", (world) => {
      withoutLogin(world);
      world.accountsOf("feishu")[1]!.text = "飞书没有响应，请检查网络";
    });
    expect(await page().findByRole("button", { name: "重新登录" })).toBeInTheDocument();
    Object.assign(r.world.accountsOf("feishu")[1]!, { ok: true, text: "", account: "演示账号" });
    await click(page().getByRole("button", { name: "重新检查" }));
    expect(await page().findByText("演示账号")).toBeInTheDocument();
    expect(r.world.writes).toEqual([]);
  });

  test("what an account lacks is named, and added by confirming once more", async () => {
    const r = await open("#/plugins/feishu", (world) => {
      Object.assign(world.accountsOf("feishu")[0]!, { ok: true, account: "Prakta", incomplete: true, text: "缺少权限：接收群里的所有消息" });
    });
    expect(await page().findByText("缺少权限：接收群里的所有消息")).toBeInTheDocument();
    await click(page().getByRole("button", { name: "补充授权" }));
    expect(await page().findByRole("link", { name: "前往确认" })).toHaveFocus();
    await click(page().getByRole("button", { name: "取消" }));
    expect(await page().findByRole("button", { name: "补充授权" })).toBeInTheDocument();
    expect(r.world.writes.map((w) => w.method)).toEqual(["POST", "DELETE"]);
  });

  test("a sign-in begun elsewhere shows here, and its second step after the first", async () => {
    const r = await open("#/plugins/feishu", withoutLogin);
    await page().findByRole("button", { name: "登录" });
    act(() => void r.world.signIn("feishu", "me"));
    const link = await page().findByRole("link", { name: "前往确认" });
    expect(link).not.toHaveFocus();
    r.world.accountsOf("feishu")[1]!.sign_in = { state: "waiting", url: "https://example.com/second", text: "第 2 步，共 2 步", expires_at: null };
    r.server.use(http.get("*/api/plugins/feishu/accounts/me", () => HttpResponse.json(r.world.accountsOf("feishu")[1] as never)));
    expect(await page().findByText("第 2 步，共 2 步")).toBeInTheDocument();
    expect(link).toHaveAttribute("href", "https://example.com/second");
  });

  test("one that gets no address can be given up", async () => {
    const r = await open("#/plugins/feishu", (world) => {
      withoutLogin(world);
      world.accountsOf("feishu")[1]!.sign_in = { state: "starting", url: null, text: "", expires_at: null };
    });
    expect(await page().findByText("正在获取链接")).toBeInTheDocument();
    await click(page().getByRole("button", { name: "取消" }));
    expect(await page().findByRole("button", { name: "登录" })).toBeEnabled();
    expect(r.world.writes.map((w) => w.method)).toEqual(["DELETE"]);
  });

  test("without a clipboard the address is there to copy by hand", async () => {
    await open("#/plugins/feishu", withoutLogin);
    await click(page().findByRole("button", { name: "创建机器人" }));
    await click(page().findByRole("button", { name: "复制链接" }));
    expect(await page().findByRole("textbox", { name: "链接，请手动复制" })).toHaveValue("https://example.com/confirm");
  });

  test("accounts that cannot be read say so, and can be asked for again", async () => {
    const r = await open("#/new");
    r.server.use(http.get("*/api/plugins/feishu/accounts", () => HttpResponse.json({ error: { code: "x", message: "x" } }, { status: 500 })));
    await visit("#/plugins/feishu");
    expect(await page().findAllByText("检查失败")).toHaveLength(2);
    r.server.resetHandlers();
    await click(page().getAllByRole("button", { name: "重新检查" })[0]!);
    expect(await page().findByRole("button", { name: "创建机器人" })).toBeInTheDocument();
  });

  test("nobody signs in with code of others before trusting it", async () => {
    const r = await open("#/plugins/feishu", (world) => {
      withoutLogin(world);
      world.change<Plugin>("/api/plugins/feishu", { bundled: false });
    });
    await click(page().findByRole("button", { name: "创建机器人" }));
    const box = await dialog();
    expect(box.getByText(/直接在 Prakta 中运行/)).toBeInTheDocument();
    await click(box.getByRole("button", { name: "取消" }));
    expect(r.world.writes).toEqual([]);
  });

  test("one from a source is trusted first; saying no installs nothing", async () => {
    const r = await open("#/plugins/prakta-plugins%3Am-slack");
    await click(page().findByRole("button", { name: "安装" }));
    const box = await dialog();
    expect(box.getByText(/直接在 Prakta 中运行/)).toBeInTheDocument();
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
    expect(page().getByRole("status")).toHaveTextContent("格式错误");
    // The last sound one stays drawn.
    expect(page().getByRole("heading", { name: "股价" })).toBeInTheDocument();
    // It is not left out unsaid.
    const say = page().getByRole("textbox", { name: "描述要接入的服务或功能" });
    await send(say, "看股价");
    expect(await screen.findByText(/^插件清单有误/)).toBeInTheDocument();
    expect(say).toHaveValue("看股价");
    expect(r.world.writes).toEqual([]);
    type(box, '{ "name": "stocks" }');
    await send(page().getByRole("textbox", { name: "描述要接入的服务或功能" }), "看股价");
    await waitFor(() => expect(r.world.writes[0]).toMatchObject({ path: "/api/tasks" }));
    expect((r.world.writes[0]!.body as { prompt: string }).prompt).toMatch(/^创建插件：看股价\n\n按以下插件清单实现：\n\n```json\n{ "name": "stocks" }\n```$/);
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
  await choose((await dialog()).getByRole("button", { name: "日期" }), "工作日");
  type((await dialog()).getByLabelText("时间"), "09:15");
  type((await dialog()).getByLabelText(/^执行内容/), "看看有没有人没回");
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
  await click(box.getByRole("button", { name: "关闭" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(start).toBeDisabled();
  await waitFor(() => expect(runs).toBe(1));
  await visit("#/plugins");
  await visit("#/today");
  const again = await page().findByRole("button", { name: "提醒大家" });
  expect(again).toBeDisabled();
  done();
  expect(await screen.findByText("提醒过了")).toBeInTheDocument();
  await waitFor(() => expect(again).toBeEnabled());
});
