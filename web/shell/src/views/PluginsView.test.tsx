import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import { qk } from "../api/liveCache";
import { example } from "../mock/examples";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

const main = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;

async function boot(hash: string) {
  const r = renderApp(hash);
  cleanup = r.cleanup;
  await waitFor(() => expect(main()).not.toBeNull());
  return r;
}

type Booted = Awaited<ReturnType<typeof boot>>;

/** Requests that change something, as `[method, path, body]`. */
function recordChanges(r: Booted) {
  const seen: Array<[string, string, unknown]> = [];
  r.server.events.on("request:start", ({ request }) => {
    if (request.method === "GET") return;
    const at: [string, string, unknown] = [request.method, new URL(request.url).pathname, undefined];
    seen.push(at);
    void request
      .clone()
      .json()
      .then(
        (b) => (at[2] = b),
        () => undefined,
      );
  });
  return seen;
}

const paths = (seen: Array<[string, string, unknown]>) => seen.map(([, path]) => path);

const heading = (name: string | RegExp) => within(main()).findByRole("heading", { name });

/** The rows or tiles right after a section's heading. */
async function section(name: string | RegExp) {
  return (await heading(name)).closest(".sect")!.nextElementSibling as HTMLElement;
}

/** The names of the tiles in one grid. */
const names = (grid: HTMLElement) => [...grid.querySelectorAll(".opens")].map((b) => b.textContent);

async function openMenu(button: HTMLElement) {
  fireEvent.click(button);
  return waitFor(() => {
    const m = document.querySelector<HTMLElement>(".menu");
    if (!m) throw new Error("no menu");
    return m;
  });
}

describe("the grid", () => {
  test("one tile per service: the bot and the owner's own account of a chat app are one", async () => {
    await boot("#/plug");
    const grid = await section(/^已连接/);
    expect(names(grid).filter((n) => n === "Telegram")).toHaveLength(1);
    expect(names(grid).filter((n) => n === "飞书")).toHaveLength(1);
    expect(grid.textContent).toContain("机器人和本人号，4 个聊天");
    expect(within(await heading(/^已连接/)).getByText(String(names(grid).length))).toBeInTheDocument();
  });

  test("a broken one comes first, says why and can be reconnected on the spot", async () => {
    await boot("#/plug");
    const grid = await section(/^已连接/);
    expect(names(grid)[0]).toBe("飞书文档");
    expect(within(grid).getByText("登录过期了")).toBeInTheDocument();
    fireEvent.click(within(grid).getByRole("button", { name: "重新连接 飞书文档" }));
    expect(await screen.findByRole("dialog", { name: "重新连接 飞书文档" })).toBeInTheDocument();
  });

  test("an enabled plugin with empty required settings stands apart from the connected ones", async () => {
    const base = example<{ items: Array<Record<string, unknown>> }>("listPlugins")!;
    const r = await boot("#/plug");
    await section(/^已连接/);
    r.server.use(
      http.get("*/api/plugins", () =>
        HttpResponse.json({ items: base.items.map((p) => (p.id === "gh" ? { ...p, needs_configuration: true } : p)) }),
      ),
    );
    void r.client.invalidateQueries({ queryKey: ["plugins"] });
    const grid = await section("还差一步");
    expect(names(grid)).toEqual(["GitHub"]);
    expect(within(grid).getByRole("button", { name: "继续填写 GitHub" })).toBeInTheDocument();
    expect(names(await section(/^已连接/))).not.toContain("GitHub");
  });

  test("a category narrows what can be added, not what is connected", async () => {
    await boot("#/plug");
    const category = async (name: string) => fireEvent.click(await within(main()).findByRole("button", { name }));
    await within(main()).findByRole("button", { name: "连接 Slack" });
    await category("工作工具");
    await waitFor(() => expect(within(main()).queryByRole("button", { name: "连接 Slack" })).toBeNull());
    expect(within(main()).getByRole("button", { name: "连接 Linear" })).toBeInTheDocument();
    expect(names(await section(/^已连接/))).toContain("Telegram");
    await category("全部");
    expect(await within(main()).findByRole("button", { name: "连接 Slack" })).toBeInTheDocument();
  });

  test("?kind=card opens on the plugins that add a card to the home page", async () => {
    await boot("#/plug?view=market&kind=card");
    expect(await within(main()).findByRole("button", { name: "连接 relaydesk 看板" })).toBeInTheDocument();
    expect(within(main()).getByRole("button", { name: "自动化" })).toHaveAttribute("aria-pressed", "true");
    expect(within(main()).queryByRole("button", { name: "连接 Slack" })).toBeNull();
  });

  test("the search box looks through both, and a result opens its page", async () => {
    await boot("#/plug");
    fireEvent.change(await within(main()).findByRole("textbox", { name: "搜索插件" }), { target: { value: "slack" } });
    fireEvent.click(await within(main()).findByRole("button", { name: "Slack" }));
    await waitFor(() => expect(window.location.hash).toBe("#/plug?view=market&id=m-slack"));
    expect(await heading("Slack")).toBeInTheDocument();
    expect(main().textContent).toContain("连接时要填：Bot token");

    fireEvent.click(within(main()).getByRole("button", { name: "插件" }));
    fireEvent.change(await within(main()).findByRole("textbox", { name: "搜索插件" }), { target: { value: "github" } });
    await waitFor(() => expect(names(main())).toEqual(["GitHub"]));
    expect(main().textContent).toContain("没有找到");
  });

  test("market sources are for pro mode, and one can be added", async () => {
    await boot("#/plug");
    await section(/^已连接/);
    expect(within(main()).queryByRole("heading", { name: "市场来源" })).toBeNull();
    cleanup?.();

    const r = await boot("#/plug?mode=pro");
    const seen = recordChanges(r);
    await within(main()).findByText("https://github.com/prakta-plugins");
    fireEvent.click(within(main()).getByRole("button", { name: "添加来源" }));
    fireEvent.change(within(main()).getByLabelText("仓库地址"), { target: { value: "someone/plugins" } });
    fireEvent.click(within(main()).getByRole("button", { name: "添加" }));
    expect(await screen.findByText("已添加市场来源")).toBeInTheDocument();
    expect(paths(seen)).toEqual(["/api/market/sources"]);
  });
});

describe("connecting", () => {
  test("from the grid: what it does and what third-party code means, then its token, then what to say", async () => {
    const r = await boot("#/plug");
    const seen = recordChanges(r);
    fireEvent.click(await within(main()).findByRole("button", { name: "连接 Slack" }));
    const dialog = await screen.findByRole("dialog", { name: "连接 Slack" });
    expect(dialog.textContent).toContain("看不到你没选的频道和私信");
    for (const said of ["第三方插件", "prakta-plugins", "你的文件", "密钥", "网络", "没有隔离", "Bot token"]) {
      expect(dialog.textContent).toContain(said);
    }
    expect(seen).toEqual([]);

    fireEvent.click(within(dialog).getByRole("button", { name: "连接" }));
    const token = await within(dialog).findByLabelText("Bot token");
    expect(paths(seen)).toEqual(["/api/market/entries/m-slack/install"]);
    expect(within(dialog).getByRole("heading", { name: "还差一步，Slack 就能用了" })).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: "完成连接" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("这一项要填");
    expect(token).toHaveFocus();
    expect(seen).toHaveLength(1);

    fireEvent.change(token, { target: { value: "xoxb-1" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "完成连接" }));
    expect(await within(dialog).findByRole("heading", { name: "Slack 已连接" })).toBeInTheDocument();
    expect(seen[1]!.slice(0, 2)).toEqual(["PUT", "/api/plugins/slack/settings"]);

    const example = within(dialog).getAllByRole("button")[0]!;
    fireEvent.click(example);
    await waitFor(() => expect(window.location.hash).toBe("#/"));
    expect(await within(main()).findByRole("textbox")).toHaveValue(example.textContent);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  test("以后再填 leaves it connected but unfinished", async () => {
    await boot("#/plug");
    fireEvent.click(await within(main()).findByRole("button", { name: "连接 Slack" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "连接" }));
    fireEvent.click(await within(dialog).findByRole("button", { name: "以后再填" }));
    expect(names(await section("还差一步"))).toEqual(["Slack"]);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  test("a refusal stays in the dialog, and Escape closes it", async () => {
    const r = await boot("#/plug");
    r.server.use(
      http.post("*/api/market/entries/:entryId/install", () =>
        HttpResponse.json({ error: { code: "install_failed", message: "仓库里没有这个版本" } }, { status: 400 }),
      ),
    );
    fireEvent.click(await within(main()).findByRole("button", { name: "连接 Slack" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "连接" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("没能连接：仓库里没有这个版本");
    expect(within(dialog).getByRole("button", { name: "连接" })).toBeEnabled();
    fireEvent.keyDown(dialog, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  test("a broken plugin asks for its credential again and is well afterwards", async () => {
    const r = await boot("#/plug?id=fsdoc");
    const seen = recordChanges(r);
    expect(await within(main()).findByText("登录过期了，重新连接后就能继续用")).toBeInTheDocument();
    fireEvent.click(within(main()).getByRole("button", { name: "重新连接" }));
    const dialog = await screen.findByRole("dialog", { name: "重新连接 飞书文档" });
    fireEvent.change(await within(dialog).findByLabelText("登录凭证"), { target: { value: "u-1" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "重新连接" }));
    expect(await within(dialog).findByRole("heading", { name: "飞书文档 已连接" })).toBeInTheDocument();
    expect(seen.map((s) => s.slice(0, 2))).toEqual([["PUT", "/api/plugins/fsdoc/settings"]]);
    fireEvent.click(within(dialog).getByRole("button", { name: "完成" }));
    expect(await within(main()).findByRole("button", { name: "已连接" })).toBeInTheDocument();
  });

  test("turning on a disabled third-party plugin needs the same confirmation", async () => {
    const r = await boot("#/plug?id=acp");
    const seen = recordChanges(r);
    fireEvent.click(await within(main()).findByRole("button", { name: "连接" }));
    const dialog = await screen.findByRole("dialog", { name: "连接 ACP" });
    expect(dialog.textContent).toContain("第三方插件");
    expect(seen).toEqual([]);
    fireEvent.click(within(dialog).getByRole("button", { name: "连接" }));
    await waitFor(() => expect(paths(seen)).toEqual(["/api/plugins/acp/enable"]));
    expect(await within(dialog).findByRole("heading", { name: "ACP 已连接" })).toBeInTheDocument();
  });

  test("from a page, the plugin the server installed takes over, by its own id", async () => {
    const r = await boot("#/plug?view=market&id=m-slack");
    r.server.use(
      http.post("*/api/market/entries/:entryId/install", () =>
        HttpResponse.json(
          {
            plugin: { id: "tg", kind: "channel", name: "Telegram 机器人", enabled: true, service: "telegram" },
            needs_configuration: false,
            card_added: false,
            message: null,
          },
          { status: 201 },
        ),
      ),
    );
    fireEvent.click(await within(main()).findByRole("button", { name: "连接" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "连接" }));
    fireEvent.click(await within(dialog).findByRole("button", { name: "完成" }));
    await waitFor(() => expect(window.location.hash).toBe("#/plug?id=tg"));
  });

  test("an entry installed meanwhile no longer offers to connect", async () => {
    const r = await boot("#/plug?view=market&id=m-slack");
    await within(main()).findByRole("button", { name: "连接" });
    r.server.use(
      http.get("*/api/market/entries", () =>
        HttpResponse.json({
          items: example<{ items: Array<{ id: string }> }>("listMarketEntries")!.items.map((e) => ({ ...e, installed: e.id === "m-slack" })),
        }),
      ),
    );
    await r.client.invalidateQueries({ queryKey: qk.marketEntries });
    await waitFor(() => expect(within(main()).queryByRole("button", { name: "连接" })).toBeNull());
    expect(main().querySelector(".pluginhead")).toHaveTextContent("已连接");
  });
});

describe("one plugin's page", () => {
  test("a prompt to try lands in a new conversation", async () => {
    await boot("#/plug?id=gh");
    const examples = await section("可以这样说");
    const first = within(examples).getAllByRole("button")[0]!;
    const words = first.textContent;
    fireEvent.click(first);
    await waitFor(() => expect(window.location.hash).toBe("#/"));
    expect(await within(main()).findByRole("textbox")).toHaveValue(words);
  });

  test("two plugins of one service share a page with a switch", async () => {
    await boot("#/plug?id=fs");
    const which = await within(main()).findByRole("group", { name: "用哪一个" });
    expect(within(which).getByRole("button", { name: "机器人" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(within(which).getByRole("button", { name: "本人号" }));
    await waitFor(() => expect(window.location.hash).toBe("#/plug?id=fs-own"));
    expect(await heading("飞书")).toBeInTheDocument();
    expect(await within(main()).findByText("你写了 /ai 的")).toBeInTheDocument();
  });

  test("disconnecting keeps the plugin and offers to connect again", async () => {
    const r = await boot("#/plug?id=news");
    const seen = recordChanges(r);
    const menu = await openMenu(await within(main()).findByRole("button", { name: "已连接" }));
    fireEvent.click(within(menu).getByText("断开连接"));
    expect(await screen.findByText("已断开 资讯")).toBeInTheDocument();
    expect(paths(seen)).toEqual(["/api/plugins/news/disable"]);
    expect(await within(main()).findByRole("button", { name: "连接" })).toBeInTheDocument();
  });

  test("a coding agent's machines, with install and upgrade, are pro details", async () => {
    await boot("#/plug?id=codex");
    await heading("默认模型");
    expect(within(main()).queryByRole("heading", { name: "高级" })).toBeNull();
    expect(main().textContent).not.toContain("0.71.0");
    cleanup?.();

    const r = await boot("#/plug?id=codex&mode=pro");
    const seen = recordChanges(r);
    const rows = await section("高级");
    await waitFor(() => expect(rows.textContent).toContain("0.71.0"));
    expect(within(rows).getByText("可用")).toBeInTheDocument();
    expect(within(rows).getByText("没安装")).toBeInTheDocument();
    expect(within(rows).getByRole("button", { name: "升级" })).toBeInTheDocument();
    fireEvent.click(within(rows).getByRole("button", { name: "安装" }));
    await waitFor(() => expect(paths(seen)).toEqual(["/api/machines/mac/workers/codex/install"]));
    expect(await screen.findByText("装好了")).toBeInTheDocument();
    await waitFor(() => expect(within(rows).queryByText("没安装")).toBeNull());
  });

  test("a coding agent no machine can run yet shows its machines to everyone", async () => {
    const r = await boot("#/plug?id=codex");
    await heading("默认模型");
    r.server.use(
      http.get("*/api/plugins/codex", () => {
        const p = example<{ installs: object[] }>("getPlugin", "codex")!;
        return HttpResponse.json({ ...p, installs: p.installs.map((i) => ({ ...i, state: "missing", version: null })) });
      }),
    );
    await r.client.invalidateQueries({ queryKey: qk.plugin("codex") });
    const rows = await section("装在哪台机器");
    expect(within(rows).getAllByRole("button", { name: "安装" }).length).toBeGreaterThan(0);
  });

  test("a coding agent's default model and effort are saved to it", async () => {
    const r = await boot("#/plug?id=cc");
    const seen = recordChanges(r);
    const rows = await section("默认模型");
    fireEvent.click(await within(rows).findByRole("button", { name: /^模型：Opus 5\.5/ }));
    const picker = await screen.findByRole("dialog", { name: "选择模型" });
    fireEvent.click(within(picker).getByText("Sonnet 5.5"));
    await waitFor(() => expect(seen.length).toBeGreaterThan(0));
    expect(seen[0]!.slice(0, 2)).toEqual(["PATCH", "/api/workers/cc"]);
    await waitFor(() => expect(seen[0]![2]).toMatchObject({ default_model: "claude-sonnet-5-5", default_effort: expect.any(String) }));
    expect(await within(rows).findByRole("button", { name: /^模型：Sonnet 5\.5/ })).toBeInTheDocument();
  });

  test("a coding agent that reports no models names its model without a picker", async () => {
    const r = await boot("#/plug?id=cc");
    r.server.use(
      http.get("*/api/plugins/cc", () => {
        const p = example<{ worker: object }>("getPlugin", "cc")!;
        return HttpResponse.json({ ...p, worker: { ...p.worker, models: [] } });
      }),
    );
    await r.client.invalidateQueries({ queryKey: qk.plugin("cc") });
    const rows = await section("默认模型");
    await waitFor(() => expect(within(rows).queryByRole("button")).toBeNull());
    expect(rows.textContent).toContain("claude-opus-5-5");
  });

  test("a chat app's page says who replies where, by name", async () => {
    await boot("#/plug?id=fs");
    const rows = await section("谁来回复");
    await within(rows).findByText("群「技术支持值班」");
    const who = within(rows)
      .getAllByRole("button", { name: /由谁回复$/ })
      .map((b) => b.textContent);
    expect(who).toEqual(["我的助理", "工作", "工作"]);
    expect(rows.textContent).not.toMatch(/\b(main|work)\b/);
    expect(within(rows).getAllByText("@ 了才回").length).toBeGreaterThan(0);
    expect(within(rows).getByText("其他聊天")).toBeInTheDocument();
  });

  test("a chat nobody answers yet is given to an assistant", async () => {
    const r = await boot("#/plug?id=tg");
    const seen = recordChanges(r);
    const rows = await section("谁来回复");
    await within(rows).findByText(/还没选助手/);
    const menu = await openMenu(within(rows).getByRole("button", { name: "群「relaydesk 内测群」由谁回复" }));
    fireEvent.click(within(menu).getByText("relaydesk 客服"));
    expect(await screen.findByText("群「relaydesk 内测群」交给「relaydesk 客服」了")).toBeInTheDocument();
    expect(seen[0]!.slice(0, 2)).toEqual(["POST", "/api/bindings"]);
    expect(seen[0]![2]).toMatchObject({
      channel: "tg",
      chat_id: "-1009001",
      match: "群「relaydesk 内测群」",
      match_type: "group",
      agent_id: "cs",
      wake_mode: "mention",
    });
    await waitFor(() => expect(within(rows).queryByText(/还没选助手/)).toBeNull());
    expect(within(rows).getByRole("button", { name: "群「relaydesk 内测群」由谁回复" })).toHaveTextContent("relaydesk 客服");
  });

  test("不回复 turns a chat off without forgetting it", async () => {
    const r = await boot("#/plug?id=fs");
    const seen = recordChanges(r);
    const rows = await section("谁来回复");
    const who = await within(rows).findByRole("button", { name: "群「技术支持值班」由谁回复" });
    fireEvent.click(within(await openMenu(who)).getByText("不回复"));
    await waitFor(() => expect(seen[0]?.[2]).toEqual({ enabled: false }));
    await waitFor(() => expect(within(rows).getByRole("button", { name: "群「技术支持值班」由谁回复" })).toHaveTextContent("不回复"));
  });

  test("a coding agent has no replies to arrange", async () => {
    await boot("#/plug?id=codex");
    await heading("默认模型");
    expect(within(main()).queryByRole("heading", { name: "谁来回复" })).toBeNull();
  });

  test("settings stay folded until wanted; a secret is never echoed", async () => {
    await boot("#/plug?id=news");
    fireEvent.click(await within(main()).findByRole("button", { name: "设置" }));
    expect(await within(main()).findByRole("switch", { name: "早报" })).toHaveAttribute("aria-checked", "true");
    expect(within(main()).getByLabelText("资讯源 key")).toHaveValue("");
    expect(within(main()).getByLabelText("资讯源 key")).toHaveAttribute("type", "password");
  });

  test("settings show the manifest's help and can clear a stored secret", async () => {
    const r = await boot("#/plug?id=news&mode=pro");
    r.server.use(
      http.get("*/api/plugins/news/settings", () =>
        HttpResponse.json({
          values: { sources: "" },
          secrets_configured: ["NEWS_API_KEY"],
          fields: [{ key: "sources", title: "订阅源", description: "每行一个 RSS 或 Atom 地址。", type: "text", default: "" }],
          secret_fields: [{ key: "NEWS_API_KEY", title: "资讯源 key", description: "Used only by the feed reader.", required: false }],
        }),
      ),
    );
    await r.client.invalidateQueries();
    expect(await within(main()).findByText("每行一个 RSS 或 Atom 地址。")).toBeInTheDocument();
    expect(within(main()).getByText("Used only by the feed reader.")).toBeInTheDocument();
    expect(within(main()).getByText("已填")).toBeInTheDocument();
    const seen = recordChanges(r);
    fireEvent.click(within(main()).getByRole("button", { name: "清除" }));
    expect(within(main()).getByText("保存后清除")).toBeInTheDocument();
    fireEvent.click(within(main()).getByRole("button", { name: "保存设置" }));
    expect(await screen.findByText("设置已保存")).toBeInTheDocument();
    expect(seen[0]!.slice(0, 2)).toEqual(["PUT", "/api/plugins/news/settings"]);
    expect(seen[0]![2]).toMatchObject({ NEWS_API_KEY: "" });
  });

  test("pro mode lists what the plugin declares, and its settings appear once", async () => {
    const r = await boot("#/plug?id=news&mode=pro");
    r.server.use(
      http.get("*/api/plugins/news", () =>
        HttpResponse.json({
          ...example<Record<string, unknown>>("getPlugin", "news")!,
          sections: [
            { title: "清单声明", rows: [{ label: "首页卡片", value: "值得你看" }] },
            { title: "设置", rows: [{ label: "早报", value: "每天 09:00" }] },
          ],
        }),
      ),
    );
    await r.client.invalidateQueries({ queryKey: qk.plugin("news") });
    const rows = await section("高级");
    await waitFor(() => expect(rows.textContent).toContain("首页卡片"));
    expect(rows.textContent).toContain("值得你看");
    expect(rows.textContent).not.toContain("每天 09:00");
    expect(within(main()).getAllByRole("button", { name: "设置" })).toHaveLength(1);
  });
});

describe("updating and removing", () => {
  test("检查更新 asks the market and offers the update with what changed", async () => {
    const r = await boot("#/plug?id=search&mode=pro");
    fireEvent.click(await within(main()).findByRole("button", { name: "检查更新" }));
    expect(await within(main()).findByText("已经是最新的")).toBeInTheDocument();
    r.server.use(
      http.post("*/api/plugins/:pluginId/check-update", () =>
        HttpResponse.json({
          current_version: "0.1.0",
          update: { version: "0.2.0", note: "能按时间过滤了", gives: [{ what: "MCP", detail: "search-index" }] },
        }),
      ),
    );
    fireEvent.click(within(main()).getByRole("button", { name: "检查更新" }));
    const notice = (await within(main()).findByText("能按时间过滤了")).closest<HTMLElement>(".updatenotice")!;
    expect(notice.textContent).toContain("0.2.0");
    const seen = recordChanges(r);
    fireEvent.click(within(notice).getByRole("button", { name: "更新" }));
    const dialog = await screen.findByRole("dialog", { name: "更新 网页搜索" });
    for (const said of ["第三方插件", "你的文件", "密钥", "网络", "新版本的代码", "search-index"]) {
      expect(dialog.textContent).toContain(said);
    }
    expect(seen).toEqual([]);
    fireEvent.click(within(dialog).getByRole("button", { name: "更新" }));
    expect(await screen.findByText("已更新")).toBeInTheDocument();
    expect(paths(seen)).toEqual(["/api/plugins/search/update"]);
    await waitFor(() => expect(main().querySelector(".updatenotice")).toBeNull());
  });

  test("an update the market already offers lists the new version's declarations, not the installed ones", async () => {
    const news = example<Record<string, unknown>>("getPlugin", "news")!;
    const r = await boot("#/plug?id=news");
    r.server.use(
      http.get("*/api/plugins/news", () =>
        HttpResponse.json({
          ...news,
          sections: [{ title: "清单声明", rows: [{ label: "首页卡片", value: "值得你看" }] }],
          update: {
            version: "0.3.0",
            note: "加了新闻源",
            gives: [
              { what: "MCP", detail: "news-feed" },
              { what: "Secret", detail: "FEED_TOKEN" },
            ],
          },
        }),
      ),
    );
    await r.client.invalidateQueries({ queryKey: qk.plugin("news") });
    const notice = (await within(main()).findByText("加了新闻源")).closest<HTMLElement>(".updatenotice")!;
    const seen = recordChanges(r);
    fireEvent.click(within(notice).getByRole("button", { name: "更新" }));
    const dialog = await screen.findByRole("dialog", { name: "更新 资讯" });
    expect(dialog.textContent).toContain("news-feed");
    expect(dialog.textContent).toContain("FEED_TOKEN");
    expect(dialog.textContent).not.toContain("值得你看");
    expect(seen).toEqual([]);
  });

  test("an update without its declarations asks the market before it asks the owner", async () => {
    const r = await boot("#/plug?id=news");
    r.server.use(
      http.post("*/api/plugins/news/check-update", () =>
        HttpResponse.json({
          current_version: "0.2.1",
          update: { version: "0.2.2", note: "改了挑的标准", gives: [{ what: "MCP", detail: "news-feed" }] },
        }),
      ),
    );
    const seen = recordChanges(r);
    fireEvent.click(await within(main()).findByRole("button", { name: "更新" }));
    const dialog = await screen.findByRole("dialog", { name: "更新 资讯" });
    expect(paths(seen)).toEqual(["/api/plugins/news/check-update"]);
    expect(dialog.textContent).toContain("news-feed");
  });

  test("uninstalling takes a second, dangerous click and goes back to the grid", async () => {
    const r = await boot("#/plug?id=search&mode=pro");
    const seen = recordChanges(r);
    fireEvent.click(await within(main()).findByRole("button", { name: "卸载" }));
    const sure = await within(main()).findByRole("button", { name: "确定卸载" });
    expect(sure).toHaveClass("danger");
    expect(seen).toEqual([]);
    fireEvent.click(sure);
    expect(await screen.findByText("已卸载 网页搜索")).toBeInTheDocument();
    expect(seen.map((s) => s.slice(0, 2))).toEqual([["DELETE", "/api/plugins/search"]]);
    await waitFor(() => expect(window.location.hash).toBe("#/plug"));
    await waitFor(async () => expect(names(await section(/^已连接/))).not.toContain("网页搜索"));
  });

  test("what ships with Prakta cannot be uninstalled", async () => {
    await boot("#/plug?id=tg&mode=pro");
    await section("高级");
    expect(within(main()).queryByRole("button", { name: "卸载" })).toBeNull();
    expect(within(main()).getByText("Prakta 自带，随 Prakta 更新")).toBeInTheDocument();
  });
});
