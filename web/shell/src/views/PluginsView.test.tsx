import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import { qk } from "../api/liveCache";
import { example } from "../mock/examples";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

async function boot(hash: string) {
  const r = renderApp(hash);
  cleanup = r.cleanup;
  await waitFor(() => expect(document.querySelector('[data-pane="main"]')).not.toBeNull());
  return r;
}

describe("plugins page", () => {
  test("an enabled plugin with empty required settings is listed as 未配置", async () => {
    const base = example<{ items: Array<Record<string, unknown>> }>("listPlugins")!;
    const r = await boot("#/plug?view=mine&id=codex");
    r.server.use(
      http.get("*/api/plugins", () =>
        HttpResponse.json({ items: base.items.map((p) => (p.id === "fs" ? { ...p, needs_configuration: true } : p)) }),
      ),
    );
    void r.client.invalidateQueries({ queryKey: ["plugins"] });
    const nav = await waitFor(() => {
      const n = document.querySelector<HTMLElement>(".setv");
      if (!n) throw new Error("no plugin nav");
      return n;
    });
    const row = await within(nav).findByText((_, el) => el?.classList.contains("row") === true && /未配置/.test(el.textContent ?? ""));
    expect(row.textContent).toContain(base.items.find((p) => p.id === "fs")!.name as string);
  });

  test("a worker plugin lists each machine's version with install/upgrade actions", async () => {
    await boot("#/plug?view=mine&id=codex");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findByText("安装位置");
    expect(main.textContent).toContain("0.71.0");
    expect(main.textContent).toContain("可用");
    expect(main.textContent).toContain("未安装");
    // The missing machine offers install; the installed one offers upgrade.
    expect(within(main).getByRole("button", { name: /安装到此机器/ })).not.toBeNull();
    expect(within(main).getByRole("button", { name: /升级/ })).not.toBeNull();
  });

  test("clicking install calls the machine worker install endpoint", async () => {
    const r = await boot("#/plug?view=mine&id=codex");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findByText("安装位置");
    const calls: string[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && request.url.includes("/workers/")) calls.push(request.url);
    });
    fireEvent.click(within(main).getByRole("button", { name: /安装到此机器/ }));
    await waitFor(() => expect(calls.some((u) => u.includes("/install"))).toBe(true));
  });

  test("a worker's default model is saved to the worker", async () => {
    const r = await boot("#/plug?view=mine&id=cc");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    const patched: unknown[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PATCH") void request.clone().json().then((b) => patched.push([new URL(request.url).pathname, b]));
    });
    await within(main).findByText("默认");
    fireEvent.click(within(main).getByText("claude-opus-5-5"));
    const menu = await waitFor(() => {
      const m = document.querySelector<HTMLElement>(".menu");
      if (!m) throw new Error("no menu");
      return m;
    });
    fireEvent.click(within(menu).getByText("claude-sonnet-5-5"));
    expect(await screen.findByText("默认模型：claude-sonnet-5-5")).toBeInTheDocument();
    expect(patched[0]).toEqual(["/api/workers/cc", { default_model: "claude-sonnet-5-5" }]);
  });

  test("检查更新 asks the market and offers the update with what changed", async () => {
    const r = await boot("#/plug?view=mine&id=search");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    fireEvent.click(await within(main).findByRole("button", { name: "检查更新" }));
    expect(await within(main).findByText(/已经是最新的/)).toBeInTheDocument();
    r.server.use(
      http.post("*/api/plugins/:pluginId/check-update", () =>
        HttpResponse.json({
          current_version: "0.1.0",
          update: { version: "0.2.0", note: "能按时间过滤了", gives: [{ what: "MCP", detail: "search-index" }] },
        }),
      ),
    );
    let updated = false;
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && request.url.endsWith("/api/plugins/search/update")) updated = true;
    });
    fireEvent.click(within(main).getByRole("button", { name: "检查更新" }));
    const bar = await waitFor(() => {
      const b = main.querySelector<HTMLElement>(".updbar");
      if (!b) throw new Error("no update bar");
      return b;
    });
    expect(bar.textContent).toContain("0.2.0");
    expect(bar.textContent).toContain("能按时间过滤了");
    fireEvent.click(within(bar).getByRole("button", { name: "更新" }));
    const dialog = await screen.findByRole("dialog", { name: /信任并更新/ });
    expect(dialog.textContent).toContain("服务进程内运行");
    expect(dialog.textContent).toContain("owner 的文件");
    expect(dialog.textContent).toContain("secret");
    expect(dialog.textContent).toContain("网络");
    expect(dialog.textContent).toContain("search-index");
    expect(updated).toBe(false);
    fireEvent.click(within(dialog).getByRole("button", { name: "信任并更新" }));
    await waitFor(() => expect(updated).toBe(true));
    expect(await screen.findByText("已更新")).toBeInTheDocument();
    await waitFor(() => expect(main.querySelector(".updbar")).toBeNull());
  });

  test("an update the market already offers lists the new version's declarations, not the installed ones", async () => {
    const news = example<Record<string, unknown>>("getPlugin", "news")!;
    const r = await boot("#/plug?view=mine&id=news");
    r.server.use(
      http.get("*/api/plugins/news", () =>
        HttpResponse.json({
          ...news,
          sections: [{ title: "清单声明", rows: [{ label: "总览卡片", value: "值得你看" }] }],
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
    let checked = false;
    r.server.events.on("request:start", ({ request }) => {
      if (request.url.endsWith("/api/plugins/news/check-update")) checked = true;
    });
    void r.client.invalidateQueries({ queryKey: qk.plugin("news") });
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    const bar = await waitFor(() => {
      const b = main.querySelector<HTMLElement>(".updbar");
      if (!b?.textContent?.includes("0.3.0")) throw new Error("no 0.3.0 update bar");
      return b;
    });
    fireEvent.click(within(bar).getByRole("button", { name: "更新" }));
    const dialog = await screen.findByRole("dialog", { name: /信任并更新/ });
    expect(dialog.textContent).toContain("news-feed");
    expect(dialog.textContent).toContain("FEED_TOKEN");
    expect(dialog.textContent).not.toContain("值得你看");
    expect(checked).toBe(false);
  });

  test("an update without its declarations asks the market before the trust prompt", async () => {
    const r = await boot("#/plug?view=mine&id=news");
    r.server.use(
      http.post("*/api/plugins/news/check-update", () =>
        HttpResponse.json({
          current_version: "0.2.1",
          update: { version: "0.2.2", note: "改了挑的标准", gives: [{ what: "MCP", detail: "news-feed" }] },
        }),
      ),
    );
    let checked = false;
    r.server.events.on("request:start", ({ request }) => {
      if (request.url.endsWith("/api/plugins/news/check-update")) checked = true;
    });
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    const bar = await waitFor(() => {
      const b = main.querySelector<HTMLElement>(".updbar");
      if (!b) throw new Error("no update bar");
      return b;
    });
    fireEvent.click(within(bar).getByRole("button", { name: "更新" }));
    const dialog = await screen.findByRole("dialog", { name: /信任并更新/ });
    expect(checked).toBe(true);
    expect(dialog.textContent).toContain("news-feed");
  });

  test("channel plugin lists its bindings with agents by name", async () => {
    await boot("#/plug?view=mine&id=fs");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findByText("消息分配");
    await within(main).findByText("群「技术支持值班」");
    const agents = within(main).getAllByRole("button", { name: "选择 Bot" }).map((b) => b.textContent);
    expect(agents).toEqual(["我的助理", "工作", "工作"]);
    expect(main.textContent).not.toMatch(/\b(main|work)\b/);
    expect(within(main).getAllByRole("button", { name: "回复方式" })[0]).toHaveTextContent("仅 @ 时回复");
    expect(main.textContent).toContain("其他聊天");
  });

  test("an unbound chat is bound to an agent from the channel's page", async () => {
    const r = await boot("#/plug?view=mine&id=tg");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    const posted: unknown[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && new URL(request.url).pathname === "/api/bindings") {
        void request.clone().json().then((b) => posted.push(b));
      }
    });
    await within(main).findByText("未分配的聊天");
    expect(main.querySelectorAll(".btable .brow:not(.other):not(.unb)")).toHaveLength(2);
    fireEvent.click(within(main).getByRole("button", { name: "将群「relaydesk 内测群」分配给" }));
    const menu = await waitFor(() => {
      const m = document.querySelector<HTMLElement>(".menu");
      if (!m) throw new Error("no menu");
      return m;
    });
    fireEvent.click(within(menu).getByText("relaydesk 客服"));
    expect(await screen.findByText("已将群「relaydesk 内测群」分配给「relaydesk 客服」")).toBeInTheDocument();
    expect(posted[0]).toMatchObject({
      channel: "tg",
      chat_id: "-1009001",
      match: "群「relaydesk 内测群」",
      match_type: "group",
      agent_id: "cs",
      wake_mode: "mention",
    });
    await waitFor(() => expect(within(main).queryByText("未分配的聊天")).toBeNull());
    expect(main.querySelectorAll(".btable .brow:not(.other):not(.unb)")).toHaveLength(3);
  });

  test("a worker plugin has no routing heading", async () => {
    await boot("#/plug?view=mine&id=codex");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findAllByText("Codex");
    expect(within(main).queryByText("消息分配")).toBeNull();
  });

  test("settings form renders manifest fields; secrets never echo", async () => {
    await boot("#/plug?view=mine&id=news");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findByText("设置");
    expect(main.textContent).toContain("早报");
    // The canned settings value is boolean true; secret inputs are blank.
    await waitFor(() => expect(main.querySelectorAll('input[type="password"]').length).toBeGreaterThan(0));
    const secretInputs = main.querySelectorAll('input[type="password"]');
    expect(secretInputs.length).toBeGreaterThan(0);
    secretInputs.forEach((i) => expect((i as HTMLInputElement).value).toBe(""));
  });

  test("settings show manifest help and can explicitly clear a stored secret", async () => {
    const r = renderApp("#/plug?view=mine&id=news");
    cleanup = r.cleanup;
    r.server.use(
      http.get("*/api/plugins/news/settings", () =>
        HttpResponse.json({
          values: { sources: "" },
          secrets_configured: ["NEWS_API_KEY"],
          fields: [
            {
              key: "sources",
              title: "订阅源",
              description: "每行一个 RSS 或 Atom 地址。",
              type: "text",
              default: "",
            },
          ],
          secret_fields: [
            {
              key: "NEWS_API_KEY",
              title: "资讯源 key",
              description: "Used only by the feed reader.",
              required: false,
            },
          ],
        }),
      ),
    );
    await waitFor(() => expect(document.querySelector('[data-pane="main"]')).not.toBeNull());
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    expect(await within(main).findByText("每行一个 RSS 或 Atom 地址。")).toBeInTheDocument();
    expect(main.textContent).toContain("Used only by the feed reader.");
    const body: unknown[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PUT" && request.url.endsWith("/api/plugins/news/settings")) {
        void request.clone().json().then((b) => body.push(b));
      }
    });
    fireEvent.click(within(main).getByRole("button", { name: "清除" }));
    expect(within(main).getByText("保存后清除")).toBeInTheDocument();
    fireEvent.click(within(main).getByRole("button", { name: "保存设置" }));
    await waitFor(() => expect(body).toHaveLength(1));
    expect(body[0]).toMatchObject({ NEWS_API_KEY: "" });
  });

  test("enabling a disabled third-party plugin also requires trust confirmation", async () => {
    const r = await boot("#/plug?view=mine&id=acp");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    const toggle = await within(main).findByRole("switch", { name: "开关" });
    let enabled = false;
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && request.url.endsWith("/api/plugins/acp/enable")) enabled = true;
    });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    fireEvent.click(toggle);
    const dialog = await screen.findByRole("dialog", { name: /信任并开启/ });
    expect(enabled).toBe(false);
    expect(dialog.textContent).toContain("服务进程内运行");
    fireEvent.click(within(dialog).getByRole("button", { name: "信任并开启" }));
    await waitFor(() => expect(enabled).toBe(true));
  });

  test("the side card lists declared capabilities and the settings heading appears once", async () => {
    const r = await boot("#/plug?view=mine&id=news");
    r.server.use(
      http.get("*/api/plugins/news", () =>
        HttpResponse.json({
          ...example<Record<string, unknown>>("getPlugin", "news")!,
          sections: [
            { title: "清单声明", rows: [{ label: "总览卡片", value: "值得你看" }] },
            { title: "设置", rows: [{ label: "早报", value: "每天 09:00" }] },
            { title: "带来的", rows: [{ label: "总览", value: "「值得你看」" }] },
          ],
        }),
      ),
    );
    void r.client.invalidateQueries({ queryKey: qk.plugin("news") });
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    const side = await waitFor(() => {
      const el = main.querySelector<HTMLElement>(".pgside");
      if (!el) throw new Error("no side column");
      return el;
    });
    expect(side.textContent).toContain("总览卡片");
    expect(side.textContent).toContain("值得你看");
    await waitFor(() => expect(main.textContent).toContain("早报"));
    const heads = [...main.querySelectorAll(".grp > h4")].map((h) => (h.textContent ?? "").trim());
    expect(heads.filter((h) => h === "设置")).toHaveLength(1);
    expect(main.querySelector(".pgmain")!.textContent).toContain("早报");
  });

  test("the uninstall confirm button is marked dangerous", async () => {
    await boot("#/plug?view=mine&id=search");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    fireEvent.click(await within(main).findByRole("button", { name: "卸载" }));
    expect(await within(main).findByRole("button", { name: "确定卸载" })).toHaveClass("danger");
  });

  test("uninstall requires a second click (confirm)", async () => {
    await boot("#/plug?view=mine&id=search");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    const btn = await within(main).findByRole("button", { name: "卸载" });
    fireEvent.click(btn);
    expect(await within(main).findByRole("button", { name: "确定卸载" })).toBeInTheDocument();
  });
});

describe("market", () => {
  test("grid filters by kind and opens detail", async () => {
    await boot("#/plug?view=market");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findByText("Slack");
    fireEvent.click(within(main).getByRole("button", { name: "连接" }));
    await waitFor(() => expect(main.textContent).toContain("Linear"));
    expect(main.textContent).not.toContain("Slack");
    // Reset to all and open detail.
    fireEvent.click(within(main).getByRole("button", { name: "全部" }));
    fireEvent.click(await within(main).findByText("Slack"));
    await within(main).findByText("提供的能力");
    expect(main.textContent).toContain("Bot token");
  });

  test("install from detail posts and toasts config needed", async () => {
    const r = await boot("#/plug?view=market&id=m-slack");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    let installed: string | null = null;
    r.server.events.on("request:start", ({ request }) => {
      const m = /entries\/([^/]+)\/install/.exec(request.url);
      if (m) installed = m[1]!;
    });
    const installBtn = await within(main).findByRole("button", { name: "安装" });
    fireEvent.click(installBtn);
    const dialog = await screen.findByRole("dialog", { name: /信任并安装/ });
    expect(dialog.textContent).toContain("服务进程内运行");
    expect(dialog.textContent).toContain("owner 的文件");
    expect(dialog.textContent).toContain("网络");
    expect(dialog.textContent).toContain("Bot token");
    expect(installed).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: "信任并安装" }));
    await waitFor(() => expect(installed).toBe("m-slack"));
    expect(await screen.findByText("已安装，还有一项需要填写")).toBeInTheDocument();
  });

  test("加卡片 on the overview opens the market on cards", async () => {
    await boot("#/");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    fireEvent.click(await within(main).findByRole("button", { name: "添加卡片" }));
    await within(main).findByText("relaydesk 看板");
    expect(within(main).getByRole("button", { name: "总览卡片" })).toHaveClass("on");
    expect(main.textContent).not.toContain("Slack");
  });

  test("a 市场里的 search row opens that entry's market detail", async () => {
    await boot("#/plug?view=mine&id=tg");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    fireEvent.change(await within(main).findByPlaceholderText("搜索已安装和市场中的插件"), { target: { value: "slack" } });
    const row = await waitFor(() => {
      const r = main.querySelector<HTMLElement>(".setnav .row.mk");
      if (!r) throw new Error("no market row");
      return r;
    });
    expect(row.textContent).toContain("Slack");
    fireEvent.click(row);
    await waitFor(() => expect(window.location.hash).toBe("#/plug?view=market&id=m-slack"));
    expect(await within(main).findByRole("heading", { name: "Slack" })).toBeInTheDocument();
    expect(within(main).getByRole("button", { name: "安装" })).toBeInTheDocument();
    expect(main.textContent).toContain("Bot token");
  });

  test("an installed plugin's card in the market opens its plugin page", async () => {
    await boot("#/plug?view=market");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await waitFor(() => expect(main.querySelector(".mh")?.textContent).toMatch(/已安装 \d+ 个/));
    const card = [...main.querySelectorAll<HTMLElement>(".mitem")].find((c) => c.textContent?.includes("GitHub"))!;
    expect(card.textContent).toContain("已启用");
    fireEvent.click(card);
    await waitFor(() => expect(window.location.hash).toBe("#/plug?view=mine&id=gh"));
    expect(await within(main).findByRole("heading", { name: /GitHub/ })).toBeInTheDocument();
  });

  test("installing from the detail opens the plugin the server installed, by its own id", async () => {
    const r = await boot("#/plug?view=market&id=m-slack");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    r.server.use(
      http.post("*/api/market/entries/:entryId/install", () =>
        HttpResponse.json(
          { plugin: { id: "tg", kind: "channel", name: "Telegram 机器人", enabled: true }, needs_configuration: false, card_added: false, message: null },
          { status: 201 },
        ),
      ),
    );
    fireEvent.click(await within(main).findByRole("button", { name: "安装" }));
    const dialog = await screen.findByRole("dialog", { name: /信任并安装/ });
    fireEvent.click(within(dialog).getByRole("button", { name: "信任并安装" }));
    await waitFor(() => expect(window.location.hash).toBe("#/plug?view=mine&id=tg"));
    expect(await screen.findByText("已安装")).toBeInTheDocument();
  });

  test("an entry already installed shows 已装, not 装", async () => {
    const r = await boot("#/plug?view=market&id=m-slack");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findByRole("button", { name: "安装" });
    r.server.use(
      http.get("*/api/market/entries", () =>
        HttpResponse.json({
          items: example<{ items: Array<{ id: string }> }>("listMarketEntries")!.items.map((e) => ({ ...e, installed: e.id === "m-slack" })),
        }),
      ),
    );
    await r.client.invalidateQueries({ queryKey: qk.marketEntries });
    await waitFor(() => expect(within(main).queryByRole("button", { name: "安装" })).toBeNull());
    expect(within(main).getByRole("heading", { name: "Slack" }).closest(".pgh")).toHaveTextContent("已安装");
  });

  test("a worker that reports no models shows its model without a menu", async () => {
    const r = await boot("#/plug?view=mine&id=cc");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    const picker = (await within(main).findByText("claude-opus-5-5")).closest("button")!;
    expect(picker).toBeEnabled();
    r.server.use(
      http.get("*/api/plugins/cc", () => {
        const p = example<{ worker: object }>("getPlugin", "cc")!;
        return HttpResponse.json({ ...p, worker: { ...p.worker, model_choices: [] } });
      }),
    );
    await r.client.invalidateQueries({ queryKey: ["plugin", "cc"] });
    await waitFor(() => expect(within(main).getByText("claude-opus-5-5").closest("button")).toBeDisabled());
    expect(within(main).getByText("claude-opus-5-5").closest("button")).toHaveAttribute("title", "该 Agent 未提供其他模型");
  });

  test("sources list opens", async () => {
    await boot("#/plug?view=market");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    fireEvent.click(await within(main).findByRole("button", { name: "市场来源" }));
    await within(main).findByText("https://github.com/prakta-plugins");
  });
});
