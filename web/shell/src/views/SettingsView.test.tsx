import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";
import { renderApp } from "../test/renderApp";
import { buildTree } from "./SkillsPageView";
import type { Skill } from "../api/types";
import { example } from "../mock/examples";

let cleanup: (() => void) | undefined;
afterEach(() => cleanup?.());

async function boot(hash: string) {
  const r = renderApp(hash);
  cleanup = r.cleanup;
  await waitFor(() => expect(document.querySelector('[data-pane="main"]')).not.toBeNull());
  return r;
}

describe("settings pages", () => {
  test("general renders notify channel and backup dir; no timezone the server does not keep", async () => {
    await boot("#/set?page=gen");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findAllByText("通用");
    await waitFor(() => expect(main.textContent).toContain("Telegram 私聊"));
    expect(main.textContent).toContain("~/prakta-backup");
    expect(main.textContent).not.toContain("时区");
    expect(main.textContent).toContain("自动升级");
  });

  test("写代码默认用的 Agent lists workers and saves the pick", async () => {
    const r = await boot("#/set?page=gen");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    const saved: unknown[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PUT") void request.clone().json().then((b) => saved.push(b));
    });
    const row = (await within(main).findByText("默认编码 Agent")).closest(".srow") as HTMLElement;
    expect(row.textContent).toContain("Claude Code");
    fireEvent.click(within(row).getByRole("button"));
    const menu = await waitFor(() => {
      const m = document.querySelector<HTMLElement>(".menu");
      if (!m) throw new Error("no menu");
      return m;
    });
    expect([...menu.querySelectorAll(".mi")].map((b) => b.textContent)).toEqual(["Claude Code", "Codex", "noeta"]);
    fireEvent.click(within(menu).getByText("Codex"));
    await waitFor(() => expect(saved).toEqual([{ default_coder: "codex" }]));
  });

  test("等你的事通知到 says when the owner has not written to the bot on a channel yet", async () => {
    const r = await boot("#/set?page=gen");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    const saved: unknown[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PUT") void request.clone().json().then((b) => saved.push(b));
    });
    const row = (await within(main).findByText("待处理通知渠道")).closest(".srow") as HTMLElement;
    await waitFor(() => expect(row.textContent).toContain("Telegram 私聊"));
    // Telegram has the owner's DM: nothing to warn about.
    expect(row.textContent).not.toContain("给机器人发一句");
    fireEvent.click(within(row).getByRole("button"));
    const menu = await waitFor(() => {
      const m = document.querySelector<HTMLElement>(".menu");
      if (!m) throw new Error("no menu");
      return m;
    });
    const item = (label: string) => [...menu.querySelectorAll<HTMLElement>(".mi")].find((b) => b.textContent?.startsWith(label))!;
    expect(item("Telegram 私聊").textContent).not.toContain("尚未私聊");
    expect(item("飞书 私聊").textContent).toContain("尚未私聊");
    expect(item("网页").textContent).not.toContain("尚未私聊");
    fireEvent.click(item("飞书 私聊"));
    await waitFor(() => expect(saved).toEqual([{ notify_channel: "fs" }]));
    // Saved, but the toast and the row say no notification arrives yet.
    expect(await screen.findByText("已更换通知渠道；请先在飞书中向机器人发送一条消息后才能收到")).toBeInTheDocument();
    await waitFor(() => expect(row.textContent).toContain("飞书 私聊请先在飞书中向机器人发送一条消息，之后才能收到通知"));
  });

  test("自己升级 stays disabled with the reason until rollback is verified", async () => {
    const r = await boot("#/set?page=gen");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    const saved: unknown[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PUT") void request.clone().json().then((b) => saved.push(b));
    });
    const row = (await within(main).findByText("自动升级")).closest(".srow") as HTMLElement;
    const toggle = within(row).getByRole("switch");
    expect(toggle).toBeDisabled();
    expect(row.textContent).toContain("请先运行 prakta ops verify-rollback 验证回滚，之后才能开启");
    fireEvent.click(toggle);
    expect(saved).toEqual([]);

    r.server.use(
      http.get("*/api/settings/general", () =>
        HttpResponse.json({ ...example<object>("getGeneralSettings"), rollback_verified: true }),
      ),
    );
    await r.client.invalidateQueries({ queryKey: ["generalSettings"] });
    await waitFor(() => expect(within(row).getByRole("switch")).toBeEnabled());
    expect(row.textContent).not.toContain("verify-rollback");
    fireEvent.click(within(row).getByRole("switch"));
    await waitFor(() => expect(saved).toEqual([{ self_upgrade: true }]));
  });

  test("浏览器通知 asks the browser once when turned on and says when it is blocked", async () => {
    const requestPermission = vi.fn(async () => "granted" as NotificationPermission);
    const fake = { permission: "default" as NotificationPermission, requestPermission };
    Object.defineProperty(window, "Notification", { configurable: true, value: fake });
    try {
      localStorage.setItem("prakta-notify", "off");
      const first = await boot("#/set?page=gen");
      const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
      const row = (await within(main).findByText("浏览器通知")).closest(".srow") as HTMLElement;
      const toggle = within(row).getByRole("switch");
      expect(toggle).toHaveAttribute("aria-checked", "false");
      expect(row.textContent).toContain("开启时浏览器会请求通知权限");
      fireEvent.click(toggle);
      expect(requestPermission).toHaveBeenCalledTimes(1);
      await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "true"));
      expect(localStorage.getItem("prakta-notify")).toBe("on");
      first.cleanup();

      fake.permission = "denied";
      await boot("#/set?page=gen");
      const blocked = (await screen.findByText("浏览器通知")).closest(".srow") as HTMLElement;
      expect(within(blocked).getByRole("switch")).toBeDisabled();
      expect(blocked.textContent).toContain("浏览器已阻止通知");
    } finally {
      Reflect.deleteProperty(window, "Notification");
      localStorage.removeItem("prakta-notify");
    }
  });

  test("the backup folder is edited in place and saved", async () => {
    const r = await boot("#/set?page=gen");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    const saved: unknown[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PUT") void request.clone().json().then((b) => saved.push(b));
    });
    fireEvent.click(await within(main).findByRole("button", { name: "修改备份目录" }));
    fireEvent.change(within(main).getByLabelText("备份目录"), { target: { value: "/mnt/backup/prakta" } });
    fireEvent.click(within(main).getByRole("button", { name: "保存" }));
    expect(await screen.findByText("已更换备份目录")).toBeInTheDocument();
    expect(saved).toEqual([{ backup_dir: "/mnt/backup/prakta" }]);
    expect(main.textContent).toContain("/mnt/backup/prakta");
  });

  test("主机器 marks the main machine only, with each machine's name and folder", async () => {
    await boot("#/set?page=mach");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findByText("开发机");
    const rows = [...main.querySelectorAll<HTMLElement>(".machrow")];
    const byName = (n: string) => rows.find((r) => r.querySelector("b")?.textContent === n)!;
    expect(byName("开发机").textContent).toContain("主机器");
    expect(byName("Mac").textContent).not.toContain("主机器");
    expect(byName("开发机").textContent).toContain("新项目放 ~/prakta-projects");
    expect(byName("开发机").textContent).toContain("已连接");
  });

  test("machines lists rows and add shows a copyable join command", async () => {
    await boot("#/set?page=mach");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findByText("开发机");
    expect(main.textContent).toContain("9 个项目");
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });

    fireEvent.click(within(main).getByRole("button", { name: /添加机器/ }));
    const cmd = await within(main).findByText(/curl -fsSL/);
    expect(cmd.textContent).toContain("join");
    fireEvent.click(within(main).getByRole("button", { name: "复制" }));
    await waitFor(() => expect(writeText).toHaveBeenCalled());
    expect(writeText.mock.calls[0]![0]).toContain("k7f2-9qxd");
  });

  test("editing the server address rewrites the install command, and a bad address shows none", async () => {
    await boot("#/set?page=mach");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findByText("开发机");
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });

    fireEvent.click(within(main).getByRole("button", { name: /添加机器/ }));
    const address = await within(main).findByRole("textbox", { name: "服务器地址" });
    fireEvent.change(address, { target: { value: "https://prakta.example:7820" } });
    const install = "prakta-machine install --server https://prakta.example:7820 --token k7f2-9qxd";
    expect(await within(main).findByText(install)).toBeInTheDocument();
    fireEvent.click(within(main).getByRole("button", { name: "复制" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(install));

    fireEvent.change(address, { target: { value: "https://prakta.example:7820/app" } });
    expect(within(main).getByText("填 http(s)://主机:端口，不要带路径。")).toBeInTheDocument();
    expect(within(main).queryByText(/prakta-machine install/)).toBeNull();
  });

  test("加一个 adds a model provider through the API", async () => {
    const r = await boot("#/set?page=model");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    const posted: unknown[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && new URL(request.url).pathname === "/api/providers") {
        void request.clone().json().then((b) => posted.push(b));
      }
    });
    await within(main).findByText("relaydesk 中转站");
    fireEvent.click(within(main).getByRole("button", { name: "添加" }));
    fireEvent.change(within(main).getByLabelText("名字"), { target: { value: "OpenRouter" } });
    fireEvent.change(within(main).getByLabelText("地址"), { target: { value: "https://openrouter.ai/api/v1" } });
    fireEvent.change(within(main).getByLabelText("密钥"), { target: { value: "sk-test" } });
    fireEvent.change(within(main).getByLabelText("模型"), { target: { value: "a-model, b-model" } });
    fireEvent.click(within(main).getByRole("button", { name: "确认添加" }));
    expect(await screen.findByText("已添加「OpenRouter」")).toBeInTheDocument();
    expect(posted[0]).toEqual({
      name: "OpenRouter",
      kind: "openai_compat",
      endpoint: "https://openrouter.ai/api/v1",
      api_key: "sk-test",
      models: ["a-model", "b-model"],
    });
    await waitFor(() => expect(within(main).queryByLabelText("名字")).toBeNull());
  });

  test("models shows providers and default", async () => {
    await boot("#/set?page=model");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findByText("relaydesk 中转站");
    expect(main.textContent).toContain("deepseek-v4.1-flash");
    expect(main.textContent).toContain("sk-…41f");
  });

  test("with no model to pick, the default model and the coder are shown, not menus that open empty", async () => {
    const r = await boot("#/set?page=model");
    r.server.use(
      http.get("*/api/models", () => HttpResponse.json({ ...example<object>("getModels"), agent_model_choices: [] })),
      http.get("*/api/workers", () => HttpResponse.json({ items: [] })),
    );
    await r.client.invalidateQueries({ queryKey: ["models"] });
    await r.client.invalidateQueries({ queryKey: ["workers"] });
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await waitFor(() => expect(within(main).getByText("deepseek-v4.1-flash").closest("button")).toBeDisabled());
    const picker = within(main).getByText("deepseek-v4.1-flash").closest("button")!;
    expect(picker).toHaveAttribute("title", "请先添加模型服务");

    fireEvent.click(within(main).getByText("通用"));
    const row = (await within(main).findByText("默认编码 Agent")).closest(".srow") as HTMLElement;
    await waitFor(() => expect(within(row).getByRole("button")).toBeDisabled());
  });

  test("appearance changes persist and switch theme", async () => {
    await boot("#/set?page=look");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findAllByText("外观");
    fireEvent.click(within(main).getByRole("button", { name: "深色" }));
    await waitFor(() => expect(document.documentElement.dataset.theme).toBe("dark"));
  });

  test("跟系统 sticks: saved to the server and read back at startup", async () => {
    localStorage.setItem("prakta-theme", "dark");
    const r = await boot("#/set?page=look");
    let saved: unknown;
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PUT" && request.url.endsWith("/api/settings/appearance")) {
        void request.clone().json().then((b) => (saved = b));
      }
    });
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findAllByText("外观");
    // The server says auto (the example): it wins over what this browser saw last.
    await waitFor(() => expect(within(main).getByRole("button", { name: "跟随系统" })).toHaveAttribute("aria-pressed", "true"));
    expect(document.documentElement.dataset.theme).toBe("light");
    fireEvent.click(within(main).getByRole("button", { name: "深色" }));
    await waitFor(() => expect(saved).toEqual({ theme: "dark" }));
    fireEvent.click(within(main).getByRole("button", { name: "跟随系统" }));
    await waitFor(() => expect(saved).toEqual({ theme: "auto" }));
    expect(within(main).getByRole("button", { name: "跟随系统" })).toHaveAttribute("aria-pressed", "true");
    expect(localStorage.getItem("prakta-theme")).toBe("auto");
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  test("status words from the server show in Chinese", async () => {
    const r = await boot("#/set?page=about");
    r.server.use(
      http.get("*/api/settings/about", () =>
        HttpResponse.json({
          prakta: "2.0.0",
          noeta: "1.3.0",
          address: "http://127.0.0.1:7820",
          data_dir: "~/.prakta",
          database: "postgresql://127.0.0.1/prakta",
          database_status: "connected",
          autostart: "manual",
          autostart_status: "disabled",
        }),
      ),
    );
    await r.client.invalidateQueries();
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await waitFor(() => expect(main.textContent).toContain("postgresql://127.0.0.1/prakta"));
    expect(main.textContent).toContain("已连接");
    expect(main.textContent).toContain("手动");
    expect(main.textContent).toContain("未启用");
    expect(main.textContent).not.toMatch(/connected|disabled|manual/);
  });

  test("about renders version rows", async () => {
    await boot("#/set?page=about");
    const main = document.querySelector<HTMLElement>('[data-pane="main"]')!;
    await within(main).findByText("关于");
    expect(main.textContent).toContain("2.0.0-dev");
    expect(main.textContent).toContain("postgres://localhost/prakta");
  });
});

describe("skills tree builder", () => {
  test("groups by scope dir and keeps plugin skills flagged read-only by data", () => {
    const skills = [
      { id: "wd", name: "write-documents", dir: "skills/", scope_label: "所有 Bot 和 Agent", read_only: false, files: [{ path: "SKILL.md" }] },
      { id: "lark-im", name: "lark-im", dir: "plugins/feishu/skills/", scope_label: "飞书机器人带的", read_only: true, plugin_id: "feishu", files: [{ path: "SKILL.md" }] },
    ] as Skill[];
    const tree = buildTree(skills);
    expect(tree[0]).toMatchObject({ kind: "scope", name: "skills/" });
    expect(tree[1]).toMatchObject({ kind: "skill", skillId: "wd" });
    expect(tree.some((n) => n.name === "plugins/feishu/skills/")).toBe(true);
  });

  test("an agent's skills group under its skills folder when dir is each skill's own", () => {
    const skill = (name: string) =>
      ({ id: `cs:${name}`, name, dir: `agents/cs/skills/${name}`, scope: "agent", read_only: false, files: [] }) as Skill;
    expect(buildTree([skill("cso"), skill("refund")]).map((n) => [n.kind, n.name])).toEqual([
      ["scope", "agents/cs/skills/"],
      ["skill", "cso"],
      ["skill", "refund"],
    ]);
  });
});

describe("plain done summaries", () => {
  test("markdown marks are dropped and the first line wins", async () => {
    const { plainSummary } = await import("../api/types");
    expect(plainSummary("## 这是 `dot-agent` 项目\n\n一个**业务指标**平台")).toBe("这是 dot-agent 项目");
    expect(plainSummary("修好了，已经上线。")).toBe("修好了，已经上线。");
    expect(plainSummary("")).toBe("");
  });
});
