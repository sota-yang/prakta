import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, test } from "vitest";
import type { SessionCreate, Tree } from "../api/types";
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
afterEach(() => cleanup?.());

const side = () => document.getElementById("side")!;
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

describe("branch workspace: live worker", () => {
  test("a seeded live branch renders the worker timeline and the wt pane", async () => {
    const r = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = r.cleanup;
    await waitFor(() => expect(mainPane()).not.toBeNull());
    // The worker's ask card is on the timeline.
    expect(await within(mainPane()).findByText("合并 PR #41 并部署？")).toBeInTheDocument();
    // The branch-centric tab title and the terminal tab are available.
    await waitFor(() => expect(document.getElementById("tabs")?.textContent).toContain("fix-502"));
    await waitFor(() => expect(pane().querySelector(".rtabs")).not.toBeNull());
    expect(within(pane()).getByRole("button", { name: "终端" })).toBeInTheDocument();
    // The hash stays the branch URL, not the session URL.
    await waitFor(() => expect(window.location.hash).toBe("#/w/relaydesk/fix-502"));
  });

  test("the workspace right pane does not repeat the centre's identity bar", async () => {
    const r = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = r.cleanup;
    await waitFor(() => expect(pane().querySelector(".rtabs")).not.toBeNull());
    // The duplicate WorkspaceBar (.rctx with project/branch) is gone for ws targets.
    expect(pane().querySelector(".rctx")).toBeNull();
  });
});

describe("branch workspace: no worker yet", () => {
  test("shows the branch diff and starts a worker on the existing branch", async () => {
    const r = renderApp("#/w/relaydesk/quota-reset-hint", { width: 1440 });
    cleanup = r.cleanup;
    const posted: SessionCreate[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && new URL(request.url).pathname === "/api/sessions") {
        void request.clone().json().then((b) => posted.push(b as SessionCreate));
      }
    });

    const start = await screen.findByRole("button", { name: "在此分支启动 Agent" });
    expect(within(mainPane()).getByRole("button", { name: "quota-reset-hint" })).toHaveClass("ws-name");
    expect(await within(mainPane()).findByText("relay/forward.py")).toBeInTheDocument();
    expect(mainPane().querySelector(".ws-stat")?.textContent).toContain("+12");

    fireEvent.click(start);
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({
      kind: "worker",
      project_id: "relaydesk",
      branch: { mode: "existing", name: "quota-reset-hint" },
    });
    // The workspace swaps to the new worker's timeline and keeps the branch URL.
    await waitFor(() => expect(mainPane().textContent).toContain("在 quota-reset-hint 分支上继续推进当前改动。"));
    expect(window.location.hash).toBe("#/w/relaydesk/quota-reset-hint");
    // The wt right pane (terminal/diff/files tabs) follows the new session.
    await waitFor(() => expect(pane().querySelector(".rtabs")).not.toBeNull());
    expect(within(pane()).getByRole("button", { name: "终端" })).toBeInTheDocument();
  });
});

describe("branch workspace: base checkout", () => {
  test("offers a read-only in-place start and posts in_place", async () => {
    const r = renderApp("#/w/relaydesk/main", { width: 1440 });
    cleanup = r.cleanup;
    const base = r.world.db.tree as Tree;
    const projects = structuredClone(base.projects);
    const p = projects.find((x) => x.project.id === "relaydesk")!;
    p.branches = [
      {
        id: "relaydesk/main",
        name: "main",
        listed_as: "idle",
        main_checkout: true,
        session: null,
        sessions: [],
        changes: null,
        open_asks: 0,
      },
      ...p.branches,
    ];
    r.server.use(http.get("*/api/tree", () => HttpResponse.json({ ...base, projects })));
    await r.client.invalidateQueries({ queryKey: ["tree"] });

    const start = await screen.findByRole("button", { name: "在本地启动只读 Agent" });
    expect(within(mainPane()).getByText("本地")).toBeInTheDocument();
    const posted: SessionCreate[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && new URL(request.url).pathname === "/api/sessions") {
        void request.clone().json().then((b) => posted.push(b as SessionCreate));
      }
    });
    fireEvent.click(start);
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({
      kind: "worker",
      project_id: "relaydesk",
      read_only: true,
      in_place: true,
      branch: { mode: "existing", name: "main" },
    });
  });
});

describe("sidebar live branch row", () => {
  test("opens the branch workspace route", async () => {
    const r = renderApp("#/", { width: 1440 });
    cleanup = r.cleanup;
    await waitFor(() => expect(side().textContent).toContain("relaydesk"));
    const row = within(side())
      .getAllByText("fix-502")
      .map((e) => e.closest(".br"))
      .find((e): e is HTMLElement => !!e)!;
    fireEvent.click(row);
    await waitFor(() => expect(window.location.hash).toBe("#/w/relaydesk/fix-502"));
    expect(await within(mainPane()).findByText("合并 PR #41 并部署？")).toBeInTheDocument();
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

    const chips = await waitFor(() => {
      const el = document.querySelector<HTMLElement>(".ws-chips");
      expect(el).not.toBeNull();
      return el!;
    });
    await waitFor(() => expect(within(chips).getByText("第二个排查")).toBeInTheDocument());
    expect(within(chips).getByText("第一个排查")).toBeInTheDocument();

    fireEvent.click(within(chips).getByText("第一个排查"));
    await waitFor(() => expect(window.location.hash).toContain("session=w-first"));
    expect(window.location.hash.startsWith("#/w/relaydesk/fix-502?")).toBe(true);
    expect(within(chips).getByText("第一个排查").closest(".ws-chip")).toHaveClass("on");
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
    await waitFor(() => expect(mainPane()).not.toBeNull());
    expect(await within(mainPane()).findByText("合并 PR #41 并部署？")).toBeInTheDocument();
    const chips = document.querySelector<HTMLElement>(".ws-chips");
    if (chips) expect(within(chips).queryByText("旧的 502 排查")).toBeNull();
    expect(within(mainPane()).queryByText(/工作区已删除/)).toBeNull();
  });

  test("the deleted row routes by its own identity and renders read-only", async () => {
    await seed("#/");
    await waitFor(() => expect(within(side()).getAllByText("fix-502")).toHaveLength(2));
    const rows = within(side())
      .getAllByText("fix-502")
      .map((e) => e.closest<HTMLElement>(".row"))
      .filter((e): e is HTMLElement => !!e);
    // Live rows list first; the deleted incarnation sits with the idle ones.
    const goneRow = rows[1]!;
    fireEvent.click(goneRow);
    await waitFor(() => expect(window.location.hash).toBe(hashFor(workspaceKey("relaydesk", "@gone/fix-502"))));
    expect(await within(mainPane()).findByText(/工作区已删除/)).toBeInTheDocument();
    expect(within(mainPane()).queryByRole("button", { name: "启动 Agent" })).toBeNull();
    expect(within(mainPane()).queryByRole("button", { name: /合并/ })).toBeNull();
    expect(within(mainPane()).queryByText("合并 PR #41 并部署？")).toBeNull();
    // Only the deleted row is active in the sidebar.
    const active = rows.filter((row) => row.classList.contains("on"));
    expect(active).toEqual([goneRow]);
    // The pane does not show the live branch's files under the deleted name.
    await waitFor(() => expect(pane().querySelector(".rtabs")).not.toBeNull());
    expect(await within(pane()).findByText(/工作区已删除/)).toBeInTheDocument();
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
    const r = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = r.cleanup;
    const base = r.world.db.tree as Tree;
    const projects = structuredClone(base.projects);
    projects.find((x) => x.project.id === "relaydesk")!.branches.find((b) => b.name === "fix-502")!.base = "release";
    r.server.use(http.get("*/api/tree", () => HttpResponse.json({ ...base, projects })));
    await r.client.invalidateQueries({ queryKey: ["tree"] });
    const posted: SessionCreate[] = [];
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && new URL(request.url).pathname === "/api/sessions") {
        void request.clone().json().then((b) => posted.push(b as SessionCreate));
      }
    });

    await waitFor(() => expect(mainPane()).not.toBeNull());
    fireEvent.click(await within(mainPane()).findByRole("button", { name: "启动 Agent" }));
    const item = await screen.findByRole("menuitem", { name: /新建分支工作区/ });
    expect(item.textContent).toContain("基于 fix-502 新建");
    fireEvent.click(item);
    await waitFor(() => expect(posted).toHaveLength(1));
    expect(posted[0]).toMatchObject({ base: "fix-502", branch: { mode: "new", name: null } });
    expect(posted[0]!.prompt).toContain("从 fix-502 拉出");
  });
});

describe("workspace identity: pre-@base links", () => {
  test("an old default-branch link lands on @base", async () => {
    const r = renderApp("#/w/relaydesk/main", { width: 1440 });
    cleanup = r.cleanup;
    const base = r.world.db.tree as Tree;
    const projects = structuredClone(base.projects);
    const p = projects.find((x) => x.project.id === "relaydesk")!;
    p.branches = [
      {
        id: "relaydesk/@base",
        name: "@base",
        live_branch: "feature-y",
        base: "feature-y",
        listed_as: "idle",
        main_checkout: true,
        session: null,
        sessions: [],
        changes: null,
        open_asks: 0,
      },
      ...p.branches,
    ];
    r.server.use(http.get("*/api/tree", () => HttpResponse.json({ ...base, projects })));
    await r.client.invalidateQueries({ queryKey: ["tree"] });
    await waitFor(() => expect(window.location.hash).toBe(hashFor(workspaceKey("relaydesk", "@base"))));
    expect(await screen.findByRole("button", { name: "在本地启动只读 Agent" })).toBeInTheDocument();
    await waitFor(() => expect(document.getElementById("tabs")?.textContent).not.toContain("main"));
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
  const bar = () => mainPane().querySelector<HTMLElement>(".ws-bar")!;

  /** fix-502 with its waiting worker done, so the workspace is idle. */
  async function idleFix502(r: ReturnType<typeof renderApp>) {
    r.world.db.updateSession("w502", { status: "done" });
    const base = r.world.db.tree as Tree;
    const projects = structuredClone(base.projects);
    const branch = projects.find((x) => x.project.id === "relaydesk")!.branches.find((b) => b.name === "fix-502")!;
    branch.title = "修 502";
    branch.base = "main";
    for (const s of [branch.session!, ...(branch.sessions ?? [])]) s.status = "done";
    r.server.use(http.get("*/api/tree", () => HttpResponse.json({ ...base, projects })));
    await r.client.invalidateQueries({ queryKey: ["tree"] });
    await waitFor(() => expect(bar()).not.toBeNull());
    await waitFor(() => expect(within(bar()).getByRole("button", { name: "修 502" })).toBeInTheDocument());
  }

  test("one row: the title leads, the branch shows once, one run has no chip row", async () => {
    const r = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = r.cleanup;
    await idleFix502(r);
    expect(mainPane().querySelector(".ws-chips")).toBeNull();
    expect(within(bar()).getByText("fix-502")).toBeInTheDocument();
    expect(bar().textContent).toContain("← main");
    // The run's own header keeps the actor but drops project/branch and 合并.
    const chead = await waitFor(() => {
      const el = mainPane().querySelector<HTMLElement>(".chead");
      expect(el).not.toBeNull();
      return el!;
    });
    expect(chead.textContent).not.toContain("fix-502");
    expect(within(chead).queryByRole("button", { name: /合并/ })).toBeNull();
    const walker = document.createTreeWalker(mainPane(), NodeFilter.SHOW_TEXT);
    const mentions: string[] = [];
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      // Identity rows only: the timeline's own content may quote the branch.
      if (n.textContent?.includes("fix-502") && n.parentElement?.closest(".ws-bar, .ws-switch, .chead, .chat-comp")) {
        mentions.push(n.parentElement?.className ?? "");
      }
    }
    expect(mentions).toEqual(["ws-branch mono"]);
  });

  test("renaming inline sends the title, not a branch change", async () => {
    const r = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = r.cleanup;
    await idleFix502(r);
    let sent: unknown;
    r.server.events.on("request:start", ({ request }) => {
      if (request.method === "PATCH") void request.clone().json().then((b) => (sent = b));
    });
    fireEvent.click(within(bar()).getByRole("button", { name: "修 502" }));
    const input = within(bar()).getByRole("textbox", { name: "工作区名字" });
    fireEvent.change(input, { target: { value: "502 重试退避" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(sent).toEqual({ title: "502 重试退避" }));
  });

  test("提交 is disabled while a run is live and commits the prefilled title when idle", async () => {
    const live = renderApp("#/w/relaydesk/quota-reset-hint", { width: 1440 });
    cleanup = live.cleanup;
    await waitFor(() => expect(mainPane()).not.toBeNull());
    // quota-reset-hint has 2 uncommitted files and no run: 提交 2 is enabled.
    const commit = await within(mainPane()).findByRole("button", { name: "提交 2" });
    expect(commit).toBeEnabled();
    let body: unknown;
    live.server.events.on("request:start", ({ request }) => {
      if (request.method === "POST" && request.url.endsWith("/commit")) void request.clone().json().then((b) => (body = b));
    });
    fireEvent.click(commit);
    const message = within(mainPane()).getByRole("textbox", { name: "提交说明" });
    fireEvent.change(message, { target: { value: "额度提示" } });
    fireEvent.click(within(mainPane()).getByRole("button", { name: "确认提交" }));
    await waitFor(() => expect(body).toEqual({ message: "额度提示" }));
    await waitFor(() => expect(within(mainPane()).getByRole("button", { name: "提交" })).toBeDisabled());
    cleanup();

    // fix-502's worker still waits there: 提交 stays disabled.
    const busy = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = busy.cleanup;
    await waitFor(() => expect(bar()).not.toBeNull());
    expect(await within(bar()).findByRole("button", { name: /^提交/ })).toBeDisabled();
  });

  test("开 PR then 合并 merges that PR; a protected-branch refusal is shown and the workspace stays", async () => {
    const r = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
    cleanup = r.cleanup;
    await idleFix502(r);
    fireEvent.click(await within(bar()).findByRole("button", { name: "创建 PR" }));
    const chip = await waitFor(() => {
      const el = bar().querySelector<HTMLAnchorElement>(".ws-pr");
      expect(el).not.toBeNull();
      return el!;
    });
    expect(chip.textContent).toContain("#7");
    expect(chip.getAttribute("title")).toContain("检查中");

    r.server.use(
      http.post("*/api/projects/:projectId/branches/:branchName/merge", () =>
        HttpResponse.json(
          { error: { code: "merge_refused", message: "GitHub 拒绝合并：base branch policy prohibits the merge" } },
          { status: 409 },
        ),
      ),
    );
    fireEvent.click(within(bar()).getByRole("button", { name: "合并 PR #7" }));
    const notice = await within(bar()).findByRole("status");
    expect(notice.textContent).toContain("GitHub 拒绝合并，工作区保持不变");
    expect(notice.textContent).toContain("policy prohibits");
    expect(window.location.hash).toBe("#/w/relaydesk/fix-502");
  });

  test("删除工作区 from the ⋯ menu confirms with the files and commits it drops and is refused while a run is live", async () => {
    const r = renderApp("#/w/relaydesk/quota-reset-hint", { width: 1440 });
    cleanup = r.cleanup;
    const asked: string[] = [];
    const confirm = window.confirm;
    window.confirm = (q?: string) => {
      asked.push(q ?? "");
      return true;
    };
    try {
      await waitFor(() => expect(mainPane()).not.toBeNull());
      fireEvent.click(await within(mainPane()).findByRole("button", { name: "更多操作" }));
      fireEvent.click(await screen.findByRole("menuitem", { name: "删除" }));
      await waitFor(() => expect(asked).toHaveLength(1));
      expect(asked[0]).toContain("2 个未提交的文件将丢失");
      expect(asked[0]).toMatch(/另有 1 个未合并到 \S+ 的提交也会丢失/);
      await waitFor(() =>
        expect([...document.querySelectorAll("#side .br-txt")].map((e) => e.textContent)).not.toContain(
          "quota-reset-hint",
        ),
      );
      cleanup();

      const busy = renderApp("#/w/relaydesk/fix-502", { width: 1440 });
      cleanup = busy.cleanup;
      await waitFor(() => expect(mainPane()).not.toBeNull());
      fireEvent.click(await within(mainPane()).findByRole("button", { name: "更多操作" }));
      fireEvent.click(await screen.findByRole("menuitem", { name: "删除" }));
      await waitFor(() => expect(document.getElementById("toast")?.textContent).toContain("有 Agent 正在运行"));
      expect(asked).toHaveLength(1);
    } finally {
      window.confirm = confirm;
    }
  });
});
