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

const side = () => document.querySelector<HTMLElement>("#side")!;
const main = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;
const menuItems = () => screen.queryAllByRole("menuitem").map((el) => el.textContent?.trim());

async function boot(hash = "#/") {
  const r = renderApp(hash, { width: 1440 });
  cleanup = r.cleanup;
  // #side mounts again once signed in: look it up afresh each poll.
  await waitFor(() => expect(within(side()).getAllByText("relaydesk 客服").length).toBeGreaterThan(0), { timeout: 4000 });
  return r;
}

/** Right-click the sidebar row holding `text` (the first match). */
async function rightClick(text: string) {
  const el = (await within(side()).findAllByText(text))[0]!;
  fireEvent.contextMenu(el.closest(".row")!);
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

describe("新建对话 entries", () => {
  test("the sidebar button and Ctrl+Shift+O open 新建对话", async () => {
    await boot();
    fireEvent.click(side().querySelector<HTMLElement>(".newchat")!);
    await waitFor(() => expect(window.location.hash).toBe("#/new"));
    fireEvent.click(within(document.getElementById("tabs")!).getByText("总览"));
    await waitFor(() => expect(window.location.hash).toBe("#/"));
    fireEvent.keyDown(window, { key: "O", ctrlKey: true, shiftKey: true });
    await waitFor(() => expect(window.location.hash).toBe("#/new"));
  });

  test("a Bot row's + and a Bot conversation's header start one with that Bot", async () => {
    await boot();
    const row = within(side()).getAllByText("relaydesk 客服")[0]!.closest(".row") as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: "新建对话" }));
    await waitFor(() => expect(window.location.hash).toBe("#/new?who=cs"));
    window.location.hash = "#/s/dm-cs";
    fireEvent.click(await within(main()).findByRole("button", { name: "新建对话" }));
    await waitFor(() => expect(window.location.hash).toBe("#/new?who=cs"));
  });
});

describe("Bot row menu", () => {
  test("lists its actions; 编辑 and 新建定时任务 open the assistant views", async () => {
    await boot();
    await rightClick("relaydesk 客服");
    expect(menuItems()).toEqual(["新建对话", "编辑", "新建定时任务", "模型", "颜色"]);
    pick("编辑");
    await waitFor(() => expect(window.location.hash).toBe("#/editbot/cs"));
    await rightClick("relaydesk 客服");
    pick("新建定时任务");
    await waitFor(() => expect(window.location.hash).toBe("#/newsched/cs"));
    expect(await within(main()).findByRole("heading", { name: "新建定时任务 · relaydesk 客服" })).toBeInTheDocument();
  });

  test("the hover ⋯ opens the same menu", async () => {
    await boot();
    const row = (await within(side()).findAllByText("relaydesk 客服"))[0]!.closest(".row")! as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: "更多操作" }));
    await waitFor(() => expect(menuItems()).toEqual(["新建对话", "编辑", "新建定时任务", "模型", "颜色"]));
  });

  test("模型 and 颜色 write the Bot; a refusal says so", async () => {
    const r = await boot();
    const patched = record(r, "PATCH", /^\/api\/agents\/cs$/);
    await rightClick("relaydesk 客服");
    await pickSub("颜色", "粉");
    await waitFor(() => expect(patched.map((c) => c.body)).toEqual([{ color: "pink" }]));
    expect(await screen.findByText("已保存")).toBeInTheDocument();
    r.server.use(
      http.patch("*/api/agents/:agentId", () =>
        HttpResponse.json({ error: { code: "invalid", message: "SOUL.md 格式错误" } }, { status: 422 }),
      ),
    );
    await rightClick("relaydesk 客服");
    await pickSub("颜色", "青");
    expect(await screen.findByText("保存失败：SOUL.md 格式错误")).toBeInTheDocument();
  });
});

describe("conversation rows under a Bot", () => {
  test("a group chat can be reassigned and its trigger changed", async () => {
    const r = await boot();
    const patched = record(r, "PATCH", /^\/api\/bindings\//);
    await rightClick("群「relaydesk 用户群」");
    expect(menuItems()).toEqual([expect.stringMatching(/^标为[已未]读$/), "分配给", "触发方式", "渠道设置"]);
    await pickSub("分配给", "工作");
    await waitFor(() =>
      expect(patched).toEqual([{ path: "/api/bindings/bind-tg-relaydesk-group", body: { agent_id: "work" } }]),
    );
    await rightClick("群「relaydesk 用户群」");
    await pickSub("触发方式", "所有消息");
    await waitFor(() => expect(patched[1]?.body).toEqual({ wake_mode: "every_message" }));
  });

  test("a refused reassignment says why", async () => {
    const r = await boot();
    r.server.use(
      http.patch("*/api/bindings/:id", () =>
        HttpResponse.json({ error: { code: "invalid", message: "没有这个 Bot" } }, { status: 422 }),
      ),
    );
    await rightClick("群「relaydesk 用户群」");
    await pickSub("分配给", "工作");
    expect(await screen.findByText("修改失败：没有这个 Bot")).toBeInTheDocument();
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
  test("pause, delete after confirming; 编辑 opens the assistant view", async () => {
    const r = await boot();
    const patched = record(r, "PATCH", /^\/api\/schedules\//);
    const deleted = record(r, "DELETE", /^\/api\/schedules\//);
    fireEvent.click((await within(side()).findAllByText("评审"))[0]!.closest(".row")!);
    fireEvent.click(await within(side()).findByText("定时 1"));
    const run = (await within(side()).findAllByText(/周/)).find((el) => el.closest(".row.sched"))!;
    fireEvent.contextMenu(run.closest(".row")!);
    await waitFor(() => expect(menuItems()).toEqual(["暂停", "编辑", "删除"]));
    pick("暂停");
    await waitFor(() => expect(patched).toEqual([{ path: "/api/schedules/sch-weekly-review", body: { enabled: false } }]));
    fireEvent.contextMenu(run.closest(".row")!);
    await waitFor(() => expect(menuItems().length).toBeGreaterThan(0));
    pick("编辑");
    await waitFor(() => expect(window.location.hash).toBe("#/editsched/sch-weekly-review"));
    vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.contextMenu(run.closest(".row")!);
    await waitFor(() => expect(menuItems().length).toBeGreaterThan(0));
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
    const run = await openScheduledRun();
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
    const run = await openScheduledRun();
    await waitFor(async () => {
      fireEvent.contextMenu(run);
      await waitFor(() => expect(menuItems()).toEqual(["暂停", "编辑"]));
    });
    pick("编辑");
    await waitFor(() => expect(window.location.hash).toBe("#/plug?view=mine&id=review"));
  });
});

async function openScheduledRun(): Promise<HTMLElement> {
  fireEvent.click((await within(side()).findAllByText("评审"))[0]!.closest(".row")!.querySelector(".row-main")!);
  const toggle = await within(side()).findByText("定时 1");
  if (!side().querySelector(".row.sched")) fireEvent.click(toggle);
  return waitFor(() => {
    const el = side().querySelector<HTMLElement>(".row.sched");
    if (!el) throw new Error("no scheduled run row");
    return el;
  });
}

describe("workspace and project rows", () => {
  test("a workspace offers the run actions", async () => {
    await boot();
    await rightClick("fix-502");
    expect(menuItems()).toEqual(["新建对话", "提交", "创建 PR", "合并", "重命名", "分屏打开", "复制路径", "删除"]);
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
    fireEvent.click((await within(side()).findAllByText("空工作区 2 个"))[0]!);
    await rightClick("quota-reset-hint");
  }

  test("创建 PR runs in the workspace once, even with the workspace open twice", async () => {
    const r = await boot();
    const prs = record(r, "POST", /\/branches\/quota-reset-hint\/pr$/);
    r.server.use(
      http.post("*/api/projects/:p/branches/:b/pr", () =>
        HttpResponse.json({ number: 7, url: "https://github.com/x/pull/7", state: "open", checks: "pending" }),
      ),
    );
    await idleWorkspace(r);
    pick("创建 PR");
    await waitFor(() => expect(window.location.hash).toBe("#/w/relaydesk/quota-reset-hint"));
    await waitFor(() => expect(prs.length).toBe(1));
    expect(await screen.findByText(/PR #7/)).toBeInTheDocument();
    // Leaving and coming back (a re-mount) does not run it again.
    fireEvent.click(within(document.getElementById("tabs")!).getByText("总览"));
    window.location.hash = "#/w/relaydesk/quota-reset-hint";
    await waitFor(() => expect(document.querySelector(".ws-bar")).not.toBeNull());
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(prs.length).toBe(1);
  });

  test("an act whose workspace status can't be read is dropped with a toast", async () => {
    const r = await boot();
    const prs = record(r, "POST", /\/branches\/quota-reset-hint\/pr$/);
    fireEvent.click((await within(side()).findAllByText("空工作区 2 个"))[0]!);
    await rightClick("quota-reset-hint");
    r.server.use(http.get("*/api/projects/:p/branches/:b/status", () => HttpResponse.json({}, { status: 500 })));
    pick("创建 PR");
    expect(await screen.findByText("无法读取工作区状态，操作未执行", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(prs).toEqual([]);
  });

  test("合并 asks first; cancelling merges nothing", async () => {
    const r = await boot();
    const merges = record(r, "POST", /\/branches\/quota-reset-hint\/merge$/);
    await idleWorkspace(r);
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    pick("合并");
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
    expect(await screen.findByText("没有未提交的改动")).toBeInTheDocument();
    expect(document.querySelector(".ws-commit")).toBeNull();
  });

  test("复制路径 copies the workspace directory", async () => {
    await boot();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    await rightClick("fix-502");
    pick("复制路径");
    await waitFor(() => expect(writeText).toHaveBeenCalledWith("~/.prakta/worktrees/relaydesk/fix-502"));
    expect(await screen.findByText("已复制路径")).toBeInTheDocument();
  });

  test("a project offers 新建工作区, which creates the branch and opens it", async () => {
    const r = await boot();
    const posted = record(r, "POST", /^\/api\/projects\/relaydesk\/branches$/);
    r.server.use(
      http.post("*/api/projects/:projectId/branches", async ({ request }) => {
        const body = (await request.json()) as { name: string };
        return HttpResponse.json({ id: `relaydesk/${body.name}`, name: body.name }, { status: 201 });
      }),
    );
    await rightClick("relaydesk");
    expect(menuItems()).toEqual(["新建工作区", "新建对话"]);
    vi.spyOn(window, "prompt").mockReturnValue("spike");
    pick("新建工作区");
    await waitFor(() => expect(posted.map((c) => c.body)).toEqual([{ name: "spike", worktree: true }]));
    await waitFor(() => expect(window.location.hash).toBe("#/w/relaydesk/spike"));
  });

  test("新建工作区: a cancelled prompt creates nothing; a refusal says why", async () => {
    const r = await boot();
    const posted = record(r, "POST", /^\/api\/projects\/relaydesk\/branches$/);
    r.server.use(
      http.post("*/api/projects/:projectId/branches", () =>
        HttpResponse.json({ error: { code: "conflict", message: "分支已存在" } }, { status: 409 }),
      ),
    );
    const prompt = vi.spyOn(window, "prompt").mockReturnValue(null);
    await rightClick("relaydesk");
    pick("新建工作区");
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(posted).toEqual([]);
    prompt.mockReturnValue("fix-502");
    await rightClick("relaydesk");
    pick("新建工作区");
    expect(await screen.findByText("创建失败：分支已存在")).toBeInTheDocument();
  });

  test("复制路径 says so when the path can't be read", async () => {
    const r = await boot();
    r.server.use(http.get("*/api/projects/:p/branches/:b/status", () => HttpResponse.json({}, { status: 500 })));
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    await rightClick("fix-502");
    pick("复制路径");
    expect(await screen.findByText("复制失败")).toBeInTheDocument();
    expect(writeText).not.toHaveBeenCalled();
  });

  test("a project in 其余 has the same menu", async () => {
    await boot();
    fireEvent.click(await within(side()).findByText(/^其他 \d+ 个$/));
    await rightClick("dotfiles");
    expect(menuItems()).toEqual(["新建工作区", "新建对话"]);
  });
});
