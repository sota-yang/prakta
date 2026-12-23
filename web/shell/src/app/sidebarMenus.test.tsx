import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";
import { renderApp } from "../test/renderApp";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  cleanup = undefined;
  vi.restoreAllMocks();
});

const side = () => screen.getByRole("complementary", { name: "侧栏" });
const main = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;
const menuItems = () => screen.queryAllByRole("menuitem").map((el) => el.textContent?.trim());

/** The sidebar's menus live on the group heads and rows of pro mode; `by` picks the grouping. */
async function boot(hash = "#/", by?: "项目" | "助手") {
  const r = renderApp(`${hash}?mode=pro`, { width: 1440 });
  cleanup = r.cleanup;
  await waitFor(() => expect(within(side()).getByText("我的助理")).toBeInTheDocument(), { timeout: 4000 });
  if (by) fireEvent.click(within(screen.getByRole("group", { name: "分组方式" })).getByRole("button", { name: by }));
  return r;
}

const group = (name: string) => within(side()).getByRole("region", { name });

/** Right-click the row titled `text`. */
async function rightClick(text: string) {
  const el = await within(side()).findByText(text, { selector: ".convtitle" });
  fireEvent.contextMenu(el.closest(".conv")!);
  await waitFor(() => expect(screen.queryAllByRole("menuitem").length).toBeGreaterThan(0));
}

/** Right-click the head of the group `name`. */
async function rightClickHead(name: string) {
  fireEvent.contextMenu(group(name).querySelector(".convhead")!);
  await waitFor(() => expect(screen.queryAllByRole("menuitem").length).toBeGreaterThan(0));
}

function pick(name: string) {
  fireEvent.click(screen.getByRole("menuitem", { name }));
}

/** Second-level lists open on the next frame. */
async function pickSub(parent: string, name: string) {
  pick(parent);
  fireEvent.click(await screen.findByRole("menuitem", { name }));
}

function record(r: ReturnType<typeof renderApp>, method: string, path: RegExp) {
  const calls: Array<{ path: string; body: unknown }> = [];
  r.server.events.on("request:start", ({ request }) => {
    const p = new URL(request.url).pathname;
    if (request.method !== method || !path.test(p)) return;
    if (method === "DELETE") calls.push({ path: p, body: null });
    else void request.clone().json().then((body) => calls.push({ path: p, body }));
  });
  return calls;
}

describe("新对话 entries", () => {
  test("the sidebar's first item and Ctrl+Shift+O open it", async () => {
    await boot("#/usage");
    fireEvent.click(within(side()).getByRole("button", { name: "新对话" }));
    expect(await screen.findByText("今天要做什么？")).toBeInTheDocument();
    fireEvent.click(within(side()).getByText("我的助理"));
    await waitFor(() => expect(window.location.hash).toBe("#/s/main"));
    fireEvent.keyDown(window, { key: "O", ctrlKey: true, shiftKey: true });
    expect(await screen.findByText("今天要做什么？")).toBeInTheDocument();
  });
});

describe("assistant menu", () => {
  test("lists its actions; 编辑 and 新建定时任务 open their views, 新建对话 picks the assistant", async () => {
    await boot("#/", "助手");
    await rightClickHead("relaydesk 客服");
    expect(menuItems()).toEqual(["新建对话", "编辑", "新建定时任务", "模型", "颜色"]);
    pick("编辑");
    await waitFor(() => expect(window.location.hash).toBe("#/editbot/cs"));
    await rightClickHead("relaydesk 客服");
    pick("新建定时任务");
    await waitFor(() => expect(window.location.hash).toBe("#/newsched/cs"));
    await rightClickHead("relaydesk 客服");
    pick("新建对话");
    expect(await within(main()).findByRole("button", { name: /relaydesk 客服/ })).toHaveAttribute("title", "交给谁");
  });

  test("the hover ⋯ opens the same menu", async () => {
    await boot("#/", "助手");
    fireEvent.click(within(group("relaydesk 客服")).getByRole("button", { name: "relaydesk 客服 的更多操作" }));
    await waitFor(() => expect(menuItems()).toEqual(["新建对话", "编辑", "新建定时任务", "模型", "颜色"]));
  });

  test("模型 and 颜色 write the assistant; a refusal says so", async () => {
    const r = await boot("#/", "助手");
    const patched = record(r, "PATCH", /^\/api\/agents\/cs$/);
    await rightClickHead("relaydesk 客服");
    await pickSub("颜色", "粉");
    await waitFor(() => expect(patched.map((c) => c.body)).toEqual([{ color: "pink" }]));
    expect(await screen.findByText("已保存")).toBeInTheDocument();
    r.server.use(
      http.patch("*/api/agents/:agentId", () =>
        HttpResponse.json({ error: { code: "invalid", message: "SOUL.md 格式错误" } }, { status: 422 }),
      ),
    );
    await rightClickHead("relaydesk 客服");
    await pickSub("颜色", "青");
    expect(await screen.findByText("保存失败：SOUL.md 格式错误")).toBeInTheDocument();
  });
});

describe("chat rows", () => {
  test("a group chat can be reassigned and its trigger changed", async () => {
    const r = await boot();
    const patched = record(r, "PATCH", /^\/api\/bindings\//);
    await rightClick("群「relaydesk 用户群」");
    expect(menuItems()).toEqual([expect.stringMatching(/^标为[已未]读$/), "换个助手回复", "什么时候回复", "渠道设置"]);
    await pickSub("换个助手回复", "工作");
    await waitFor(() =>
      expect(patched).toEqual([{ path: "/api/bindings/bind-tg-relaydesk-group", body: { agent_id: "work" } }]),
    );
    await rightClick("群「relaydesk 用户群」");
    await pickSub("什么时候回复", "每条消息");
    await waitFor(() => expect(patched[1]?.body).toEqual({ wake_mode: "every_message" }));
  });

  test("a refused reassignment says why", async () => {
    const r = await boot();
    r.server.use(
      http.patch("*/api/bindings/:id", () =>
        HttpResponse.json({ error: { code: "invalid", message: "没有这个助手" } }, { status: 422 }),
      ),
    );
    await rightClick("群「relaydesk 用户群」");
    await pickSub("换个助手回复", "工作");
    expect(await screen.findByText("修改失败：没有这个助手")).toBeInTheDocument();
  });

  test("a DM under a many-chat binding only offers its read state and the channel page", async () => {
    await boot();
    await rightClick("@user2");
    expect(menuItems()).toEqual([expect.stringMatching(/^标为[已未]读$/), "渠道设置"]);
    pick("渠道设置");
    await waitFor(() => expect(window.location.hash).toMatch(/^#\/plug\?view=mine&id=/));
  });
});

describe("scheduled run rows", () => {
  test("pause, delete after confirming; 编辑 opens its view", async () => {
    const r = await boot();
    const patched = record(r, "PATCH", /^\/api\/schedules\//);
    const deleted = record(r, "DELETE", /^\/api\/schedules\//);
    const open = async () => {
      fireEvent.contextMenu(await scheduledRun());
      await waitFor(() => expect(menuItems()).toEqual([expect.stringMatching(/暂停|恢复/), "编辑", "删除"]));
    };
    await open();
    pick("暂停");
    await waitFor(() => expect(patched).toEqual([{ path: "/api/schedules/sch-weekly-review", body: { enabled: false } }]));
    await open();
    pick("编辑");
    await waitFor(() => expect(window.location.hash).toBe("#/editsched/sch-weekly-review"));
    vi.spyOn(window, "confirm").mockReturnValue(true);
    await open();
    pick("删除");
    await waitFor(() => expect(deleted.map((c) => c.path)).toEqual(["/api/schedules/sch-weekly-review"]));
  });

  test("a cancelled delete and a refused pause change nothing visible but a toast", async () => {
    const r = await boot();
    const deleted = record(r, "DELETE", /^\/api\/schedules\//);
    r.server.use(
      http.patch("*/api/schedules/:id", () =>
        HttpResponse.json({ error: { code: "invalid", message: "时间写错了" } }, { status: 422 }),
      ),
    );
    const run = await scheduledRun();
    fireEvent.contextMenu(run);
    await waitFor(() => expect(menuItems().length).toBeGreaterThan(0));
    pick("暂停");
    expect(await screen.findByText("修改失败：时间写错了")).toBeInTheDocument();
    vi.spyOn(window, "confirm").mockReturnValue(false);
    fireEvent.contextMenu(run);
    await waitFor(() => expect(menuItems().length).toBeGreaterThan(0));
    pick("删除");
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(deleted).toEqual([]);
  });

  test("a plugin job's schedule edits on its plugin page and cannot be deleted here", async () => {
    const r = await boot();
    const { items } = (await (await fetch("/api/schedules")).json()) as { items: Array<Record<string, unknown>> };
    r.server.use(
      http.get("*/api/schedules", () =>
        HttpResponse.json({
          items: items.map((x) => (x.id === "sch-weekly-review" ? { ...x, kind: "job", plugin_id: "review" } : x)),
        }),
      ),
    );
    await r.client.invalidateQueries({ queryKey: ["schedules"] });
    const run = await scheduledRun();
    await waitFor(async () => {
      fireEvent.contextMenu(run);
      await waitFor(() => expect(menuItems()).toEqual(["暂停", "编辑"]));
    });
    pick("编辑");
    await waitFor(() => expect(window.location.hash).toBe("#/plug?view=mine&id=review"));
  });
});

/** Quiet scheduled runs fold under 定时运行. */
async function scheduledRun(): Promise<HTMLElement> {
  const head = await within(side()).findByRole("button", { name: /^定时运行/ });
  if (head.getAttribute("aria-expanded") === "false") fireEvent.click(head);
  return (await within(side()).findByText("每周看一遍对话")).closest<HTMLElement>(".conv")!;
}

describe("workspace and project rows", () => {
  test("a workspace offers the run actions", async () => {
    await boot();
    await rightClick("修上游超时引起的 502");
    expect(menuItems()).toEqual([
      expect.stringMatching(/^标为[已未]读$/),
      "在这里再开一个对话",
      "重命名",
      "提交",
      "创建 PR",
      "合并改动",
      "分屏打开",
      "复制路径",
      "删除",
    ]);
  });

  /** An idle workspace whose status says it is clean, ahead, on GitHub, with no PR. */
  async function idleWorkspace(r: ReturnType<typeof renderApp>, status: Record<string, unknown> = {}) {
    r.server.use(
      http.get("*/api/projects/:p/branches/:b/status", ({ params }) =>
        HttpResponse.json({
          id: `${String(params.p)}/${String(params.b)}`,
          name: String(params.b),
          title: null,
          main_checkout: false,
          path: `/w/${String(params.b)}`,
          base: "main",
          ahead: 2,
          behind: 0,
          dirty_count: 0,
          dirty_files: [],
          busy: false,
          busy_session_id: null,
          github: true,
          pr: null,
          ...status,
        }),
      ),
    );
    await openIdle();
  }

  /** A branch without a conversation has its menu in its own header. */
  async function openIdle() {
    window.location.hash = "#/w/relaydesk/quota-reset-hint";
    await within(main()).findByRole("button", { name: "在这里开始对话" });
    await openMenu();
  }

  async function openMenu() {
    fireEvent.click(within(main()).getByRole("button", { name: "更多操作" }));
    await waitFor(() => expect(menuItems().length).toBeGreaterThan(0));
  }

  test("创建 PR from the menu runs in the workspace once", async () => {
    const r = await boot();
    const prs = record(r, "POST", /\/branches\/quota-reset-hint\/pr$/);
    r.server.use(
      http.post("*/api/projects/:p/branches/:b/pr", () =>
        HttpResponse.json({ number: 7, url: "https://github.com/x/pull/7", state: "open", checks: "running" }),
      ),
    );
    await idleWorkspace(r);
    pick("创建 PR");
    await waitFor(() => expect(prs.length).toBe(1));
    expect(await screen.findByText(/PR #7/)).toBeInTheDocument();
    // Leaving and coming back (a re-mount) does not run it again.
    fireEvent.click(within(side()).getByRole("button", { name: "新对话" }));
    window.location.hash = "#/w/relaydesk/quota-reset-hint";
    await within(main()).findByRole("button", { name: "在这里开始对话" });
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(prs.length).toBe(1);
  });

  test("an act asked for in the list opens the workspace; when its status can't be read it is dropped with a toast", async () => {
    const r = await boot();
    const prs = record(r, "POST", /\/pr$/);
    r.server.use(http.get("*/api/projects/:p/branches/:b/status", () => HttpResponse.json({}, { status: 500 })));
    await rightClick("修上游超时引起的 502");
    pick("创建 PR");
    await waitFor(() => expect(window.location.hash).toBe("#/w/relaydesk/fix-502"));
    expect(await screen.findByText("读不到它现在的状态，没有执行", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(prs).toEqual([]);
  });

  test("合并 asks first; cancelling merges nothing", async () => {
    const r = await boot();
    const merges = record(r, "POST", /\/branches\/quota-reset-hint\/merge$/);
    await idleWorkspace(r);
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    pick("合并改动");
    await waitFor(() => expect(confirm).toHaveBeenCalled());
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(merges).toEqual([]);
  });

  test("提交 opens the commit form, or says why it can't", async () => {
    const r = await boot();
    await idleWorkspace(r, { dirty_count: 3 });
    pick("提交");
    await waitFor(() => expect(document.querySelector(".ws-commit")).not.toBeNull());
    cleanup?.();
    localStorage.removeItem("prakta-tabs");
    const r2 = await boot();
    await idleWorkspace(r2, { dirty_count: 0 });
    pick("提交");
    expect(await screen.findByText("没有要提交的改动")).toBeInTheDocument();
    expect(document.querySelector(".ws-commit")).toBeNull();
  });

  test("复制路径 copies the workspace directory", async () => {
    await boot();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    await rightClick("修上游超时引起的 502");
    pick("复制路径");
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("~/.prakta/worktrees/relaydesk/fix-502"));
    expect(await screen.findByText("已复制路径")).toBeInTheDocument();
  });

  test("a project offers 新建分支, which creates the branch and opens it", async () => {
    const r = await boot("#/", "项目");
    const posted = record(r, "POST", /^\/api\/projects\/relaydesk\/branches$/);
    r.server.use(
      http.post("*/api/projects/:projectId/branches", async ({ request }) => {
        const body = (await request.json()) as { name: string };
        return HttpResponse.json({ id: `relaydesk/${body.name}`, name: body.name }, { status: 201 });
      }),
    );
    await rightClickHead("relaydesk");
    expect(menuItems()).toEqual(["新建分支", "新建对话"]);
    vi.spyOn(window, "prompt").mockReturnValue("spike");
    pick("新建分支");
    await waitFor(() => expect(posted.map((c) => c.body)).toEqual([{ name: "spike", worktree: true }]));
    await waitFor(() => expect(window.location.hash).toBe("#/w/relaydesk/spike"));
  });

  test("新建分支: a cancelled prompt creates nothing; a refusal says why", async () => {
    const r = await boot("#/", "项目");
    const posted = record(r, "POST", /^\/api\/projects\/relaydesk\/branches$/);
    r.server.use(
      http.post("*/api/projects/:projectId/branches", () =>
        HttpResponse.json({ error: { code: "conflict", message: "分支已存在" } }, { status: 409 }),
      ),
    );
    const prompt = vi.spyOn(window, "prompt").mockReturnValue(null);
    await rightClickHead("relaydesk");
    pick("新建分支");
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(posted).toEqual([]);
    prompt.mockReturnValue("fix-502");
    await rightClickHead("relaydesk");
    pick("新建分支");
    expect(await screen.findByText("创建失败：分支已存在")).toBeInTheDocument();
  });

  test("复制路径 says so when the path can't be read", async () => {
    const r = await boot();
    r.server.use(http.get("*/api/projects/:p/branches/:b/status", () => HttpResponse.json({}, { status: 500 })));
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    await rightClick("修上游超时引起的 502");
    pick("复制路径");
    expect(await screen.findByText("复制失败")).toBeInTheDocument();
    expect(writeText).not.toHaveBeenCalled();
  });

  test("a project without recent work has the same menu", async () => {
    await boot("#/", "项目");
    fireEvent.click(await within(side()).findByRole("button", { name: /^其他项目 \d+ 个$/ }));
    await rightClick("dotfiles");
    expect(menuItems()).toEqual(["新建分支", "新建对话"]);
  });
});
