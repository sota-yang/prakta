import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { SessionCreate, Tree, TreeProjectBranch } from "../api/types";
import { renderApp } from "../test/renderApp";
import {
  findWorkspaceRow,
  hashFor,
  legacyBaseBranch,
  parseHash,
  workspaceKey,
  workspaceRouteBranch,
} from "../app/router";

let cleanup: (() => void) | undefined;
afterEach(() => {
  cleanup?.();
  vi.restoreAllMocks();
});

const side = () => screen.getByRole("complementary", { name: "侧栏" });
const mainPane = () => document.querySelector<HTMLElement>('[data-pane="main"]')!;
const pane = () => document.getElementById("rp")!;

describe("workspace route encoding", () => {
  test("a branch with a slash round-trips through the hash as one segment", () => {
    const key = workspaceKey("relaydesk", "feat/quota-hint");
    expect(key).toBe("w:relaydesk:feat/quota-hint");
    const hash = hashFor(key);
    expect(hash).toBe("#/w/relaydesk/feat%2Fquota-hint");
    const loc = parseHash(hash);
    expect(loc.key).toBe(key);
  });

  test("unencoded slashes in the path parse to the same branch", () => {
    expect(parseHash("#/w/relaydesk/feat/quota-hint").key).toBe("w:relaydesk:feat/quota-hint");
  });
});

/** Answers the tree with relaydesk's branches changed by `edit`. */
async function withTree(r: ReturnType<typeof renderApp>, edit: (branches: TreeProjectBranch[]) => TreeProjectBranch[] | void) {
  const base = r.world.db.tree as Tree;
  const projects = structuredClone(base.projects);
  const p = projects.find((x) => x.project.id === "relaydesk")!;
  p.branches = edit(p.branches) ?? p.branches;
  r.server.use(http.get("*/api/tree", () => HttpResponse.json({ ...base, projects })));
  await r.client.invalidateQueries({ queryKey: ["tree"] });
}

const checkout = (over: Partial<TreeProjectBranch> = {}): TreeProjectBranch =>
  ({
    id: "relaydesk/main",
    name: "main",
    listed_as: "idle",
    main_checkout: true,
    session: null,
    sessions: [],
    changes: null,
    open_asks: 0,
    ...over,
  }) as TreeProjectBranch;

describe("branch workspace: a conversation at work", () => {
  test("shows the conversation under one header and keeps the branch URL", async () => {
    const r = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = r.cleanup;
    expect(await screen.findByRole("region", { name: /合并 PR #41/ })).toBeInTheDocument();
    expect(within(mainPane()).getAllByRole("heading", { level: 1 }).map((h) => h.textContent)).toEqual(["修上游超时引起的 502"]);
    expect(window.location.hash).toBe("#/w/relaydesk/fix-502");
    fireEvent.click(within(mainPane()).getByRole("button", { name: /^改动/ }));
    expect(await within(pane()).findByText("relay/forward.py")).toBeInTheDocument();
  });
});

describe("branch workspace: no conversation yet", () => {
  test("shows the changes and leads to a new conversation on that branch", async () => {
    const r = renderApp("#/w/relaydesk/quota-reset-hint", { width: 1440 });
    cleanup = r.cleanup;
    const posted: SessionCreate[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && new URL(request.url).pathname === "/api/sessions") {
        void request.clone().json().then((b) => posted.push(b as SessionCreate));
      }
    });
    const start = await screen.findByRole("button", { name: "在这里开始对话" });
    expect(await within(mainPane()).findByText("relay/forward.py")).toBeInTheDocument();
    fireEvent.click(start);
    const box = await screen.findByRole("textbox", { name: "说说要做什么" });
    expect(await within(mainPane()).findByRole("button", { name: /接着做「quota-reset-hint」/ })).toBeInTheDocument();
    fireEvent.change(box, { target: { value: "把提示文案改短" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({
      kind: "worker",
      prompt: "把提示文案改短",
      project_id: "relaydesk",
      branch: { mode: "existing", name: "quota-reset-hint" },
    });
    await waitFor(() => expect(window.location.hash).toMatch(/^#\/w\/relaydesk\/quota-reset-hint\?session=/));
    await waitFor(() => expect(mainPane().querySelector(".me")).toHaveTextContent("把提示文案改短"));
  });
});

describe("branch workspace: base checkout", () => {
  test("asking about the local code is read-only and in place", async () => {
    const r = renderApp("#/w/relaydesk/@base", { width: 1440 });
    cleanup = r.cleanup;
    await withTree(r, (b) => [checkout({ id: "relaydesk/@base", name: "@base", live_branch: "main" }), ...b]);
    const posted: SessionCreate[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && new URL(request.url).pathname === "/api/sessions") {
        void request.clone().json().then((b) => posted.push(b as SessionCreate));
      }
    });
    const start = await screen.findByRole("button", { name: "只读，问问代码" });
    expect(within(mainPane()).getByText("本地代码，只读")).toBeInTheDocument();
    fireEvent.click(start);
    const box = await screen.findByRole("textbox", { name: "说说要做什么" });
    fireEvent.change(box, { target: { value: "转发层是怎么重试的？" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({
      kind: "worker",
      project_id: "relaydesk",
      read_only: true,
      in_place: true,
      branch: { mode: "existing", name: "@base" },
    });
  });
});

describe("branch workspace: many sessions on one worktree", () => {
  test("lists every session and switches via ?session= without leaving the branch URL", async () => {
    const r = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = r.cleanup;
    const base = r.world.db.tree as Tree;
    const projects = structuredClone(base.projects);
    const p = projects.find((x) => x.project.id === "relaydesk")!;
    const branch = p.branches.find((b) => b.name === "fix-502")!;
    const newest = branch.session!;
    branch.sessions = [
      { ...newest, id: "w-second", title: "第二个排查", status: "running" },
      { ...newest, id: "w-first", title: "第一个排查", status: "waiting" },
    ];
    branch.session = branch.sessions[0];
    r.server.use(http.get("*/api/tree", () => HttpResponse.json({ ...base, projects })));

    const chips = await screen.findByRole("tablist", { name: "这个分支上的对话" });
    await waitFor(() => expect(within(chips).getByText("第二个排查")).toBeInTheDocument());
    expect(within(chips).getByText("第一个排查")).toBeInTheDocument();

    fireEvent.click(within(chips).getByText("第一个排查"));
    await waitFor(() => expect(window.location.hash).toContain("session=w-first"));
    expect(window.location.hash.startsWith("#/w/relaydesk/fix-502?")).toBe(true);
    expect(within(chips).getByRole("tab", { name: /第一个排查/ })).toHaveAttribute("aria-selected", "true");
  });
});

describe("workspace identity: deleted incarnations", () => {
  /** relaydesk with a live `fix-502` (w502) and a deleted `fix-502` incarnation (w-gone). */
  function liveAndGone(r: ReturnType<typeof renderApp>) {
    const live = r.world.db.sessions.get("w502")!;
    r.world.db.sessions.set("w-gone", {
      ...live,
      id: "w-gone",
      title: "旧的 502 排查",
      status: "done",
      open_asks: [],
      workspace_gone: true,
      can_continue: false,
      can_merge: false,
    });
    r.world.db.entries.set("w-gone", []);
    const base = r.world.db.tree as Tree;
    const projects = structuredClone(base.projects);
    const p = projects.find((x) => x.project.id === "relaydesk")!;
    const liveRow = p.branches.find((b) => b.name === "fix-502")!;
    const old = { ...liveRow.session!, id: "w-gone", title: "旧的 502 排查", status: "done" as const, open_asks: 0 };
    // Listed before the live row, so a name-only lookup would pick it.
    p.branches.unshift({
      id: "relaydesk/@gone/fix-502",
      name: "fix-502",
      listed_as: "idle",
      workspace_gone: true,
      can_merge: false,
      base: null,
      session: old,
      sessions: [old],
      changes: null,
      open_asks: 0,
    });
    return { ...base, projects };
  }

  async function seed(hash: string) {
    const r = renderApp(hash, { width: 1440 });
    cleanup = r.cleanup;
    const tree = liveAndGone(r);
    r.server.use(http.get("*/api/tree", () => HttpResponse.json(tree)));
    await r.client.invalidateQueries({ queryKey: ["tree"] });
    return r;
  }

  test("the live name opens the live workspace, never the deleted one", async () => {
    await seed("#/w/relaydesk/fix-502");
    expect(await screen.findByRole("region", { name: /合并 PR #41/ })).toBeInTheDocument();
    expect(within(mainPane()).queryByText("旧的 502 排查")).toBeNull();
    expect(within(mainPane()).queryByText(/工作目录已经删除/)).toBeNull();
  });

  test("the deleted row routes by its own identity and renders read-only", async () => {
    await seed("#/");
    fireEvent.click(await within(await screen.findByRole("complementary", { name: "侧栏" })).findByText("旧的 502 排查"));
    await waitFor(() => expect(window.location.hash).toBe(hashFor(workspaceKey("relaydesk", "@gone/fix-502"))));
    expect(await within(mainPane()).findByText(/工作目录已经删除/)).toBeInTheDocument();
    expect(within(mainPane()).queryByRole("textbox")).toBeNull();
    expect(within(mainPane()).queryByRole("button", { name: /合并/ })).toBeNull();
    expect(within(mainPane()).queryByText("合并 PR #41 并部署？")).toBeNull();
    // Only the deleted one is active in the sidebar.
    const active = [...side().querySelectorAll('.convmain[aria-current="page"]')].map((b) => b.getAttribute("title"));
    expect(active).toEqual(["旧的 502 排查"]);
    // Nothing offers the live branch's files under the deleted name.
    expect(screen.queryByRole("button", { name: "右侧面板" })).toBeNull();
  });

  test("route helpers keep live and deleted rows apart", () => {
    const rows = [
      { name: "x", workspace_gone: true, session: { id: "old" } },
      { name: "x", session: null },
    ];
    expect(findWorkspaceRow(rows, "x")).toBe(rows[1]);
    expect(findWorkspaceRow(rows, "@gone/x")).toBe(rows[0]);
    expect(workspaceRouteBranch(rows[0]!)).toBe("@gone/x");
    expect(workspaceRouteBranch(rows[1]!)).toBe("x");
    expect(parseHash(hashFor(workspaceKey("p", "@gone/x"))).key).toBe("w:p:@gone/x");
  });
});

describe("workspace identity: new branch base", () => {
  test("branching from a branch workspace bases on that branch, not its merge target", async () => {
    const r = renderApp("#/w/relaydesk/fix-502?mode=pro", { width: 1440 });
    cleanup = r.cleanup;
    await withTree(r, (b) => {
      b.find((x) => x.name === "fix-502")!.base = "release";
    });
    const posted: SessionCreate[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && new URL(request.url).pathname === "/api/sessions") {
        void request.clone().json().then((b) => posted.push(b as SessionCreate));
      }
    });
    fireEvent.click(await screen.findByRole("button", { name: "再开一个对话" }));
    const item = await screen.findByRole("menuitem", { name: /开一个新分支/ });
    expect(item).toHaveTextContent("从 fix-502 分出去");
    fireEvent.click(item);
    const box = await screen.findByRole("textbox", { name: "说说要做什么" });
    fireEvent.change(box, { target: { value: "换一种重试" } });
    fireEvent.keyDown(box, { key: "Enter" });
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ base: "fix-502", branch: { mode: "new", name: null } });
  });
});

describe("workspace identity: pre-@base links", () => {
  test("an old default-branch link lands on @base", async () => {
    const r = renderApp("#/w/relaydesk/main", { width: 1440 });
    cleanup = r.cleanup;
    await withTree(r, (b) => [checkout({ id: "relaydesk/@base", name: "@base", live_branch: "feature-y", base: "feature-y" }), ...b]);
    await waitFor(() => expect(window.location.hash).toBe(hashFor(workspaceKey("relaydesk", "@base"))));
    expect(await screen.findByRole("button", { name: "只读，问问代码" })).toBeInTheDocument();
  });

  test("legacy names resolve only when no live branch owns them", () => {
    type Rows = Parameters<typeof legacyBaseBranch>[0]["branches"];
    const project = (branches: Rows) => ({ project: { default_branch: "main" }, branches });
    const baseRow = { name: "@base", main_checkout: true, live_branch: "feature-y" };
    expect(legacyBaseBranch(project([baseRow]), "main")).toBe("@base");
    expect(legacyBaseBranch(project([baseRow]), "feature-y")).toBe("@base");
    expect(legacyBaseBranch(project([baseRow]), "other")).toBeNull();
    expect(legacyBaseBranch(project([baseRow, { name: "main" }]), "main")).toBeNull();
    expect(legacyBaseBranch(project([baseRow, { name: "main", workspace_gone: true }]), "main")).toBe("@base");
    expect(legacyBaseBranch(project([{ name: "main" }]), "main")).toBeNull();
  });
});

describe("workspace header", () => {
  const bar = () => mainPane().querySelector<HTMLElement>(".workspacetop")!;

  /** fix-502 with its waiting run done, so the workspace is idle. */
  async function idleFix502(r: ReturnType<typeof renderApp>) {
    await screen.findByRole("region", { name: /合并 PR #41/ });
    r.world.db.updateSession("w502", { status: "done" });
    await withTree(r, (branches) => {
      const branch = branches.find((b) => b.name === "fix-502")!;
      branch.title = "修 502";
      branch.base = "main";
      for (const s of [branch.session!, ...(branch.sessions ?? [])]) s.status = "done";
    });
    await within(bar()).findByRole("heading", { name: "修 502" });
  }

  test("simple mode names it once, with no branch and one way to finish", async () => {
    const r = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = r.cleanup;
    await idleFix502(r);
    expect(within(bar()).queryByText(/fix-502/)).toBeNull();
    expect(within(bar()).getByRole("button", { name: "合并改动" })).toBeEnabled();
    expect(within(bar()).queryByRole("button", { name: /提交|创建 PR/ })).toBeNull();
    expect(screen.queryByRole("tablist", { name: "这个分支上的对话" })).toBeNull();
    expect(mainPane().querySelectorAll(".convtop")).toHaveLength(1);
  });

  test("pro mode adds where it is", async () => {
    const r = renderApp("#/w/relaydesk/fix-502?mode=pro", { width: 1440 });
    cleanup = r.cleanup;
    await idleFix502(r);
    expect(within(bar()).getByText("relaydesk / fix-502")).toHaveAttribute("title", "合并到 main");
    expect(await within(bar()).findByText("↑1 ↓0")).toBeInTheDocument();
  });

  test("renaming inline sends the title, not a branch change", async () => {
    const r = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = r.cleanup;
    await idleFix502(r);
    let sent: unknown;
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PATCH") void request.clone().json().then((b) => (sent = b));
    });
    fireEvent.click(within(bar()).getByRole("button", { name: "更多操作" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "重命名" }));
    const input = await within(bar()).findByRole("textbox", { name: "名字" });
    fireEvent.change(input, { target: { value: "502 重试退避" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(sent).toEqual({ title: "502 重试退避" }));
  });

  test("提交 commits with the given words; while a run is live it is held back", async () => {
    const idle = renderApp("#/w/relaydesk/quota-reset-hint?mode=pro", { width: 1440 });
    cleanup = idle.cleanup;
    // quota-reset-hint has 2 uncommitted files and no run.
    const commit = await screen.findByRole("button", { name: "提交 2" });
    expect(commit).toBeEnabled();
    let body: unknown;
    idle.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && request.url.endsWith("/commit")) void request.clone().json().then((b) => (body = b));
    });
    fireEvent.click(commit);
    fireEvent.change(within(mainPane()).getByRole("textbox", { name: "提交说明" }), { target: { value: "额度提示" } });
    fireEvent.click(within(mainPane()).getByRole("button", { name: "确认提交" }));
    await waitFor(() => expect(body).toEqual({ message: "额度提示" }));
    await waitFor(() => expect(within(mainPane()).queryByRole("button", { name: /^提交/ })).toBeNull());
    cleanup();

    const busy = renderApp("#/w/relaydesk/fix-502?mode=pro", { width: 1440 });
    cleanup = busy.cleanup;
    await screen.findByRole("region", { name: /合并 PR #41/ });
    expect(await within(bar()).findByRole("button", { name: "创建 PR" })).toBeDisabled();
  });

  test("创建 PR then 合并 merges that PR; a protected-branch refusal is shown and the workspace stays", async () => {
    const r = renderApp("#/w/relaydesk/fix-502?mode=pro", { width: 1440 });
    cleanup = r.cleanup;
    await idleFix502(r);
    fireEvent.click(await within(bar()).findByRole("button", { name: "创建 PR" }));
    const link = await within(bar()).findByRole("link", { name: /#7/ });
    expect(link.getAttribute("title")).toContain("检查中");

    r.server.use(
      http.post("*/api/projects/:projectId/branches/:branchName/merge", () =>
        HttpResponse.json(
          { error: { code: "merge_refused", message: "GitHub 拒绝合并：base branch policy prohibits the merge" } },
          { status: 409 },
        ),
      ),
    );
    vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.click(within(bar()).getByRole("button", { name: "合并 PR #7" }));
    const notice = await within(bar()).findByRole("status");
    expect(notice.textContent).toContain("GitHub 拒绝合并，这里的文件没有变");
    expect(notice.textContent).toContain("policy prohibits");
    expect(window.location.hash).toMatch(/^#\/w\/relaydesk\/fix-502/);
  });

  test("in simple mode merging commits what is left over first, and says so", async () => {
    const r = renderApp("#/w/relaydesk/quota-reset-hint", { width: 1440 });
    cleanup = r.cleanup;
    const calls: string[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST") calls.push(new URL(request.url).pathname.split("/").pop()!);
    });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    fireEvent.click(await screen.findByRole("button", { name: "合并改动" }));
    await waitFor(() => expect(calls).toEqual(["commit", "merge"]));
    expect(confirm.mock.calls[0]![0]).toContain("还有 2 个文件没提交，会先一起提交");
  });

  test("删除 from the ⋯ menu names what it drops and is refused while a run is live", async () => {
    const r = renderApp("#/w/relaydesk/quota-reset-hint", { width: 1440 });
    cleanup = r.cleanup;
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    await screen.findByRole("button", { name: "合并改动" });
    fireEvent.click(within(bar()).getByRole("button", { name: "更多操作" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "删除" }));
    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(1));
    expect(confirm.mock.calls[0]![0]).toContain("2 个没提交的文件会丢失");
    expect(confirm.mock.calls[0]![0]).toContain("还有 1 个没合并的提交也会丢失");
    expect(confirm.mock.calls[0]![0]).toContain("会删除这个分支和它的工作目录");
    expect(await screen.findByText(/^已删除「/)).toBeInTheDocument();
    cleanup();

    const busy = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = busy.cleanup;
    await screen.findByRole("region", { name: /合并 PR #41/ });
    fireEvent.click(within(bar()).getByRole("button", { name: "更多操作" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "删除" }));
    expect(await screen.findByText(/还在进行中，请先停止再删除/)).toBeInTheDocument();
    expect(confirm).toHaveBeenCalledTimes(1);
  });
});
