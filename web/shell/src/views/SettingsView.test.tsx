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

const main = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;

/** Bodies of the requests that save something to `path`. */
function recordSaves(r: ReturnType<typeof renderApp>, method: string, path: string) {
  const saved: unknown[] = [];
  r.server.events.on("request:start", ({ request }) => {
    if (request.method === method && new URL(request.url).pathname === path) {
      void request.clone().json().then((b) => saved.push(b));
    }
  });
  return saved;
}

/** The rows right after a section's heading. */
const section = async (title: string) =>
  (await within(main()).findByRole("heading", { name: title })).closest(".sect")!.nextElementSibling as HTMLElement;

const rowOf = async (label: string) => (await within(main()).findByText(label)).closest<HTMLElement>(".rowline")!;

async function openMenu(button: HTMLElement) {
  fireEvent.click(button);
  return waitFor(() => {
    const m = document.querySelector<HTMLElement>(".menu");
    if (!m) throw new Error("no menu");
    return m;
  });
}

describe("settings page", () => {
  test("one page holds everything; what only an expert needs is folded away", async () => {
    await boot("#/set");
    for (const title of ["快捷档位", "模型来源", "默认助手", "通知", "其他"]) {
      expect(await within(main()).findByRole("heading", { name: title })).toBeInTheDocument();
    }
    expect((await rowOf("有事找你时发到")).textContent).toContain("Telegram 私聊");
    expect((await rowOf("每天备份到")).textContent).toContain("~/prakta-backup");
    expect(within(main()).queryByRole("heading", { name: "机器" })).toBeNull();
    fireEvent.click(within(main()).getByRole("button", { name: /^更多设置/ }));
    expect(await within(main()).findByRole("heading", { name: "机器" })).toBeInTheDocument();
    expect(within(main()).getByText("自动升级")).toBeInTheDocument();
    // The server keeps no timezone, so none is offered.
    expect(main().textContent).not.toContain("时区");
  });

  test("pro mode has no fold, and a link to a folded part opens it", async () => {
    await boot("#/set?mode=pro");
    expect(await within(main()).findByRole("heading", { name: "机器" })).toBeInTheDocument();
    expect(within(main()).queryByRole("button", { name: /^更多设置/ })).toBeNull();
    cleanup?.();
    await boot("#/set?page=about");
    expect(await within(main()).findByRole("heading", { name: "关于" })).toBeInTheDocument();
  });

  test("the mode is switched here, takes effect at once and is saved", async () => {
    const r = await boot("#/set");
    const saved = recordSaves(r, "PUT", "/api/settings/appearance");
    const row = await rowOf("界面模式");
    expect(within(row).getByRole("button", { name: "普通" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(within(row).getByRole("button", { name: "专业" }));
    await waitFor(() => expect(saved).toEqual([{ mode: "pro" }]));
    expect(await within(main()).findByRole("heading", { name: "机器" })).toBeInTheDocument();
  });

  test("a quick tier takes any model and effort, and goes back to its default", async () => {
    const r = await boot("#/set");
    const saved = recordSaves(r, "PUT", "/api/settings/general");
    const row = await rowOf("快速");
    expect(within(row).queryByRole("button", { name: "快速恢复默认" })).toBeNull();
    const before = within(row).getByRole("button", { name: /^模型：/ }).textContent;
    fireEvent.click(within(row).getByRole("button", { name: /^模型：/ }));
    const picker = await screen.findByRole("dialog", { name: "选择模型" });
    fireEvent.click(within(picker).getByText("GPT-5.6-Luna"));
    await waitFor(() => expect(saved.length).toBeGreaterThan(0));
    expect(saved[0]).toMatchObject({ quick_tiers: { fast: { worker: "codex", model: expect.stringMatching(/luna/i) } } });
    fireEvent.click(await within(row).findByRole("button", { name: "快速恢复默认" }));
    await waitFor(() => expect(saved.at(-1)).toEqual({ quick_tiers: { fast: null } }));
    await waitFor(() => expect(within(row).getByRole("button", { name: /^模型：/ })).toHaveTextContent(before!));
    expect(within(row).queryByRole("button", { name: "快速恢复默认" })).toBeNull();
  });

  test("写代码时 lists the coding assistants and saves the pick", async () => {
    const r = await boot("#/set");
    const saved = recordSaves(r, "PUT", "/api/settings/general");
    const row = await rowOf("写代码时");
    expect(row.textContent).toContain("Claude Code");
    const menu = await openMenu(within(row).getByRole("button"));
    expect([...menu.querySelectorAll(".mi")].map((b) => b.textContent)).toEqual(["Claude Code", "Codex", "noeta"]);
    fireEvent.click(within(menu).getByText("Codex"));
    await waitFor(() => expect(saved).toEqual([{ default_coder: "codex" }]));
    await waitFor(() => expect(row.textContent).toContain("Codex"));
  });

  test("有事找你时发到 says when the owner has not written to the bot there yet", async () => {
    const r = await boot("#/set");
    const saved = recordSaves(r, "PUT", "/api/settings/general");
    const row = await rowOf("有事找你时发到");
    // Telegram has the owner's DM: nothing to warn about.
    await waitFor(() => expect(row.textContent).toContain("Telegram 私聊"));
    expect(row.textContent).not.toContain("机器人");
    const menu = await openMenu(within(row).getByRole("button"));
    const item = (label: string) => [...menu.querySelectorAll<HTMLElement>(".mi")].find((b) => b.textContent?.startsWith(label))!;
    expect(item("Telegram 私聊").textContent).not.toContain("还没跟机器人说过话");
    expect(item("飞书 私聊").textContent).toContain("还没跟机器人说过话");
    expect(item("网页").textContent).not.toContain("还没跟机器人说过话");
    fireEvent.click(item("飞书 私聊"));
    await waitFor(() => expect(saved).toEqual([{ notify_channel: "fs" }]));
    // Saved, but the row keeps saying that nothing arrives yet.
    await waitFor(() => expect(row.textContent).toMatch(/飞书.*机器人.*飞书 私聊/));
  });

  test("自动升级 stays off, with the reason, until rollback is verified", async () => {
    const r = await boot("#/set?mode=pro");
    const saved = recordSaves(r, "PUT", "/api/settings/general");
    const row = await rowOf("自动升级");
    const toggle = within(row).getByRole("switch");
    expect(toggle).toBeDisabled();
    expect(row.textContent).toContain("先运行 prakta ops verify-rollback 验证能退回旧版本，才能打开");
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
      const first = await boot("#/set");
      const row = await rowOf("浏览器通知");
      const toggle = within(row).getByRole("switch");
      expect(toggle).toHaveAttribute("aria-checked", "false");
      expect(row.textContent).toContain("打开时浏览器会问你是否允许");
      fireEvent.click(toggle);
      expect(requestPermission).toHaveBeenCalledTimes(1);
      await waitFor(() => expect(toggle).toHaveAttribute("aria-checked", "true"));
      expect(localStorage.getItem("prakta-notify")).toBe("on");
      first.cleanup();

      fake.permission = "denied";
      await boot("#/set");
      const blocked = await rowOf("浏览器通知");
      expect(within(blocked).getByRole("switch")).toBeDisabled();
      expect(blocked.textContent).toContain("浏览器拦住了");
    } finally {
      Reflect.deleteProperty(window, "Notification");
      localStorage.removeItem("prakta-notify");
    }
  });

  test("the backup folder is edited in place and saved", async () => {
    const r = await boot("#/set");
    const saved = recordSaves(r, "PUT", "/api/settings/general");
    fireEvent.click(await within(main()).findByRole("button", { name: "修改备份目录" }));
    fireEvent.change(within(main()).getByLabelText("备份目录"), { target: { value: "/mnt/backup/prakta" } });
    fireEvent.click(within(main()).getByRole("button", { name: "保存" }));
    expect(await screen.findByText("已换备份目录")).toBeInTheDocument();
    expect(saved).toEqual([{ backup_dir: "/mnt/backup/prakta" }]);
    await waitFor(() => expect(main().textContent).toContain("/mnt/backup/prakta"));
  });

  test("usage is one click away", async () => {
    await boot("#/set");
    fireEvent.click(await within(main()).findByRole("button", { name: /^用量/ }));
    await waitFor(() => expect(window.location.hash).toBe("#/usage"));
    expect(await within(main()).findByRole("heading", { name: "今天，按助手" })).toBeInTheDocument();
  });

  test("a machine says whether Prakta runs on it and where its new projects go", async () => {
    const r = await boot("#/set?page=mach");
    const saved = recordSaves(r, "PATCH", "/api/machines/mac");
    const dev = await rowOf("开发机");
    expect(dev.textContent).toContain("9 个项目，Prakta 运行在这里");
    expect(dev.textContent).toContain("~/prakta-projects");
    expect(dev.textContent).toContain("在线");
    const mac = await rowOf("Mac");
    expect(mac.textContent).not.toContain("Prakta 运行在这里");
    fireEvent.click(within(mac).getByRole("button", { name: "修改Mac上新项目放的目录" }));
    fireEvent.change(within(mac).getByRole("textbox"), { target: { value: "~/work" } });
    fireEvent.click(within(mac).getByRole("button", { name: "保存" }));
    await waitFor(() => expect(saved).toEqual([{ projects_root: "~/work" }]));
    await waitFor(() => expect(mac.textContent).toContain("~/work"));
  });

  test("添加机器 shows a command to copy", async () => {
    await boot("#/set?page=mach");
    await rowOf("开发机");
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });

    fireEvent.click(within(main()).getByRole("button", { name: "添加机器" }));
    const cmd = await within(main()).findByText(/curl -fsSL/);
    expect(cmd.textContent).toContain("join");
    fireEvent.click(within(main()).getByRole("button", { name: "复制" }));
    await waitFor(() => expect(writeText).toHaveBeenCalled());
    expect(writeText.mock.calls[0]![0]).toContain("k7f2-9qxd");

    fireEvent.click(await within(main()).findByRole("button", { name: "让助手通过 SSH 去装" }));
    await waitFor(() => expect(window.location.hash).toMatch(/^#\/s\//));
    expect(((await within(main()).findByRole("textbox")) as HTMLTextAreaElement).value).toContain("k7f2-9qxd");
  });

  test("editing the server address rewrites the install command, and a bad address shows none", async () => {
    await boot("#/set?page=mach");
    await rowOf("开发机");
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });

    fireEvent.click(within(main()).getByRole("button", { name: "添加机器" }));
    const address = await within(main()).findByRole("textbox", { name: "服务器地址" });
    fireEvent.change(address, { target: { value: "https://prakta.example:7820" } });
    const install = "prakta-machine install --server https://prakta.example:7820 --token k7f2-9qxd";
    expect(await within(main()).findByText(install)).toBeInTheDocument();
    fireEvent.click(within(main()).getByRole("button", { name: "复制" }));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(install));

    fireEvent.change(address, { target: { value: "https://prakta.example:7820/app" } });
    expect(within(main()).getByText("填 http(s)://主机:端口，不要带路径。")).toBeInTheDocument();
    expect(within(main()).queryByText(/prakta-machine install/)).toBeNull();
  });

  test("添加来源 adds a model provider", async () => {
    const r = await boot("#/set?page=model");
    const posted = recordSaves(r, "POST", "/api/providers");
    await within(main()).findByText("relaydesk 中转站");
    fireEvent.click(within(main()).getByRole("button", { name: "添加来源" }));
    fireEvent.change(within(main()).getByLabelText("名字"), { target: { value: "OpenRouter" } });
    fireEvent.change(within(main()).getByLabelText("地址"), { target: { value: "https://openrouter.ai/api/v1" } });
    fireEvent.change(within(main()).getByLabelText("密钥"), { target: { value: "sk-test" } });
    fireEvent.change(within(main()).getByLabelText("模型"), { target: { value: "a-model, b-model" } });
    fireEvent.click(within(main()).getByRole("button", { name: "添加" }));
    expect(await screen.findByText("已添加「OpenRouter」")).toBeInTheDocument();
    expect(posted[0]).toEqual({
      name: "OpenRouter",
      kind: "openai_compat",
      endpoint: "https://openrouter.ai/api/v1",
      api_key: "sk-test",
      models: ["a-model", "b-model"],
    });
    await waitFor(() => expect(within(main()).queryByLabelText("名字")).toBeNull());
    expect((await rowOf("OpenRouter")).textContent).toContain("2 个模型");
  });

  test("the sources are the coding assistants and the providers; a key shows masked, in pro mode only", async () => {
    await boot("#/set");
    expect((await rowOf("DeepSeek")).textContent).not.toContain("sk-");
    cleanup?.();
    await boot("#/set?mode=pro");
    expect((await rowOf("DeepSeek")).textContent).toContain("sk-…41f");
    const sources = await section("模型来源");
    await waitFor(() => expect(sources.textContent).toContain("Claude Code"));
    fireEvent.click(within(sources).getByRole("button", { name: /^Claude Code/ }));
    await waitFor(() => expect(window.location.hash).toBe("#/plug?id=cc"));
  });

  test("the model of assistants without one of their own is picked here", async () => {
    const r = await boot("#/set");
    const saved = recordSaves(r, "PUT", "/api/models/default");
    const row = await rowOf("助手默认用的模型");
    fireEvent.click(within(row).getByRole("button", { name: /deepseek-v4\.1-flash/ }));
    const picker = await screen.findByRole("dialog", { name: "选择模型" });
    const other = [...picker.querySelectorAll<HTMLElement>(".mi")].find((o) => o.getAttribute("aria-pressed") === "false")!;
    fireEvent.click(other);
    await waitFor(() => expect(saved).toHaveLength(1));
    await waitFor(() => expect(within(row).getByRole("button")).toHaveTextContent(other.textContent!));
  });

  test("with no model to pick, the default model is named, not a picker that opens empty", async () => {
    const r = await boot("#/set");
    await rowOf("助手默认用的模型");
    r.server.use(
      http.get("*/api/models", () => HttpResponse.json({ ...example<object>("getModels"), agent_model_choices: [] })),
      http.get("*/api/workers", () => HttpResponse.json({ items: [] })),
    );
    await r.client.invalidateQueries({ queryKey: ["models"] });
    await r.client.invalidateQueries({ queryKey: ["workers"] });
    const row = await rowOf("助手默认用的模型");
    await waitFor(() => expect(within(row).queryByRole("button")).toBeNull());
    expect(row.textContent).toContain("deepseek-v4.1-flash");
    await waitFor(() => expect(within(main()).queryByRole("heading", { name: "快捷档位" })).toBeNull());
    expect(within(await rowOf("写代码时")).getByRole("button")).toBeDisabled();
  });

  test("跟随系统 sticks: saved to the server and read back at startup", async () => {
    localStorage.setItem("prakta-theme", "dark");
    const r = await boot("#/set?page=look");
    const saved = recordSaves(r, "PUT", "/api/settings/appearance");
    const row = await rowOf("外观");
    const choice = (name: string) => within(row).getByRole("button", { name });
    // The server says auto (the example): it wins over what this browser saw last.
    await waitFor(() => expect(choice("跟随系统")).toHaveAttribute("aria-pressed", "true"));
    expect(document.documentElement.dataset.theme).toBe("light");
    fireEvent.click(choice("深色"));
    await waitFor(() => expect(saved.at(-1)).toEqual({ theme: "dark" }));
    expect(document.documentElement.dataset.theme).toBe("dark");
    fireEvent.click(choice("跟随系统"));
    await waitFor(() => expect(saved.at(-1)).toEqual({ theme: "auto" }));
    expect(choice("跟随系统")).toHaveAttribute("aria-pressed", "true");
    expect(localStorage.getItem("prakta-theme")).toBe("auto");
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  test("status words from the server show in Chinese, and what it does not know is left out", async () => {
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
    const row = await rowOf("数据库");
    await waitFor(() => expect(row.textContent).toContain("postgresql://127.0.0.1/prakta"));
    expect(row.textContent).toContain("已连接");
    expect((await rowOf("开机自启")).textContent).toMatch(/手动.*未启用/);
    expect(main().textContent).not.toMatch(/connected|disabled|manual/);
    expect(within(main()).queryByText("后台程序协议")).toBeNull();
  });

  test("the versions are at the end of the page", async () => {
    await boot("#/set");
    fireEvent.click(await within(main()).findByRole("button", { name: /^关于/ }));
    await waitFor(() => expect(window.location.hash).toBe("#/set?page=about"));
    const rows = await section("关于");
    expect(rows.textContent).toContain("2.0.0-dev");
    expect(rows.textContent).toContain("postgres://localhost/prakta");
  });
});

describe("skills tree builder", () => {
  test("groups by scope dir and keeps plugin skills flagged read-only by data", () => {
    const skills = [
      { id: "wd", name: "write-documents", dir: "skills/", scope_label: "所有助手", read_only: false, files: [{ path: "SKILL.md" }] },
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
