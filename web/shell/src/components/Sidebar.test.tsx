import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import type { Tree, TreeAgent, TreeProject } from "../api/types";
import { Sidebar, type SidebarProps } from "./Sidebar";

const agent = (over: Partial<TreeAgent> = {}): TreeAgent => ({
  agent: { id: "main", name: "我的助理", dm_session_id: "main", is_owner_assistant: true } as TreeAgent["agent"],
  sessions: [{ id: "main", title: "我的助理", status: "idle", kind: "conversation" }],
  worker_sessions: [
    { id: "w1", title: "改首页", status: "running", kind: "worker", worker: "cc", branch: "home-page" },
  ],
  open_asks: 0,
  ...over,
});

const project = (over: Partial<TreeProject> = {}): TreeProject =>
  ({
    project: { id: "relaydesk", name: "relaydesk", path: "/x", tier: "active" },
    open_asks: 0,
    idle_count: 0,
    branches: [
      {
        id: "relaydesk/work-de86",
        name: "work-de86",
        listed_as: "live",
        session: { id: "w-new", title: "号池问题", status: "running", kind: "worker", worker: "cc" },
        sessions: [
          { id: "w-old", title: "整体架构", status: "running", kind: "worker", worker: "cc", time_label: "10:01" },
          { id: "w-new", title: "号池问题", status: "running", kind: "worker", worker: "cc", time_label: "10:05" },
        ],
        changes: null,
        open_asks: 0,
      },
    ],
    ...over,
  }) as TreeProject;

function renderSidebar(tree: Tree, over: Partial<SidebarProps> = {}) {
  const props: SidebarProps = {
    activeKey: "home",
    tree,
    workerActor: (id) => (id ? { kind: "worker", id, name: "Claude Code", icon: "cc" } : undefined),
    openAgents: { main: true },
    openProjects: { relaydesk: true },
    openIdle: {},
    quietOpen: false,
    dark: false,
    onGo: vi.fn(),
    onOpenSession: vi.fn(),
    onOpenWorkspaceSession: vi.fn(),
    onOpenAgent: vi.fn(),
    onToggleAgent: vi.fn(),
    onToggleProject: vi.fn(),
    onToggleIdle: vi.fn(),
    onToggleQuiet: vi.fn(),
    onNew: vi.fn(),
    onNewAgent: vi.fn(),
    onAddProject: vi.fn(),
    onPalette: vi.fn(),
    onOpenPlugins: vi.fn(),
    onOpenSettings: vi.fn(),
    onToggleTheme: vi.fn(),
    ...over,
  };
  render(<Sidebar {...props} />);
  return props;
}

describe("tree: agents list conversations only", () => {
  test("worker sessions are not double-listed under the agent", () => {
    const props = renderSidebar({ agents: [agent()], projects: [], plugin_error: false });
    const side = document.getElementById("side")!;
    // The agent's own DM row is present; its worker title is not under the agent.
    expect(within(side).getByText("我的助理")).toBeTruthy();
    expect(within(side).queryByText("改首页")).toBeNull();
    expect(props.onOpenSession).not.toHaveBeenCalledWith("w1");
  });

  test("folded away when the owner closes the agent", () => {
    renderSidebar({ agents: [agent()], projects: [], plugin_error: false }, { openAgents: { main: false } });
    expect(screen.queryByText("我的助理")).toBeTruthy();
    expect(screen.queryByText("主对话")).toBeNull();
  });

  test("主对话 is the first, pinned sub-row; scheduled runs fold into one 定时 row", () => {
    const props = renderSidebar(
      {
        agents: [
          agent({
            sessions: [
              { id: "main", title: "我的助理", status: "idle", kind: "conversation" },
              { id: "chat-2", title: "群「值班」", status: "idle", kind: "conversation" },
            ],
            scheduled_sessions: [
              { id: "job-1", title: "整理记忆", status: "idle", kind: "conversation" },
              { id: "job-2", title: "每周看一遍对话", status: "idle", kind: "conversation" },
            ],
          }),
        ],
        projects: [],
        plugin_error: false,
      },
      { activeKey: "s:main" },
    );
    const side = document.getElementById("side")!;
    const subs = [...side.querySelectorAll(".row.sub .nm")].map((n) => n.textContent);
    expect(subs).toEqual(["主对话", "群「值班」", "定时 2"]);
    expect(within(side).getByText("主对话").closest(".row")).toHaveClass("on");
    expect(within(side).queryByText("整理记忆")).toBeNull();

    fireEvent.click(within(side).getByText("定时 2"));
    fireEvent.click(within(side).getByText("整理记忆"));
    expect(props.onOpenSession).toHaveBeenCalledWith("job-1");
    fireEvent.click(within(side).getByText("主对话"));
    expect(props.onOpenSession).toHaveBeenCalledWith("main");
  });
});

describe("tree: a branch workspace hosts many sessions", () => {
  test("shows the branch row and expands both sessions by default", () => {
    const props = renderSidebar({ agents: [], projects: [project()], plugin_error: false });
    const side = document.getElementById("side")!;
    expect(within(side).getByText("work-de86")).toBeTruthy();
    expect(within(side).getByText("整体架构")).toBeTruthy();
    expect(within(side).getByText("号池问题")).toBeTruthy();
    // A session sub-row opens the workspace focused on that session.
    fireEvent.click(within(side).getByText("整体架构"));
    expect(props.onOpenWorkspaceSession).toHaveBeenCalledWith("relaydesk", "work-de86", "w-old");
  });

  test("clicking the branch row opens the workspace without a session param", () => {
    const props = renderSidebar({ agents: [], projects: [project()], plugin_error: false });
    const side = document.getElementById("side")!;
    fireEvent.click(within(side).getByText("work-de86"));
    expect(props.onGo).toHaveBeenCalledWith("w:relaydesk:work-de86");
  });

  test("an idle branch opens its workspace, not the new composer", () => {
    const idle = project({
      branches: [
        {
          id: "relaydesk/old",
          name: "old",
          listed_as: "idle",
          session: null,
          sessions: [],
          changes: null,
          open_asks: 0,
        },
      ],
    });
    const props = renderSidebar(
      { agents: [], projects: [idle], plugin_error: false },
      { openIdle: { relaydesk: true } },
    );
    const side = document.getElementById("side")!;
    fireEvent.click(within(side).getByText("old"));
    expect(props.onGo).toHaveBeenCalledWith("w:relaydesk:old");
  });

  test("run-bearing idle branches stay named without opening the bucket", () => {
    const p = project({
      branches: [
        {
          id: "relaydesk/work-de86",
          name: "work-de86",
          listed_as: "idle",
          session: { id: "w1", title: "架构问答", status: "done", kind: "worker", worker: "cc" },
          sessions: [
            { id: "w1", title: "架构问答", status: "done", kind: "worker", worker: "cc" },
          ],
          changes: null,
          open_asks: 0,
        },
        {
          id: "relaydesk/empty",
          name: "empty",
          listed_as: "idle",
          session: null,
          sessions: [],
          changes: null,
          open_asks: 0,
        },
      ],
    });
    renderSidebar({ agents: [], projects: [p], plugin_error: false });
    const side = document.getElementById("side")!;
    expect(within(side).getByText("work-de86")).toBeTruthy();
    expect(within(side).queryByText("empty")).toBeNull();
    expect(within(side).getByText("空工作区 1 个")).toBeTruthy();
  });

  test("the base checkout row stays visible and tagged with no sessions", () => {
    const p = project({
      branches: [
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
      ],
    });
    renderSidebar({ agents: [], projects: [p], plugin_error: false });
    const side = document.getElementById("side")!;
    expect(within(side).getByText("main")).toBeTruthy();
    expect(within(side).getByText("本地")).toBeTruthy();
    expect(within(side).queryByText(/空工作区/)).toBeNull();
  });

  test("project and agent rows expose expansion to the keyboard and plus button", () => {
    const props = renderSidebar(
      {
        agents: [
          agent({
            sessions: [
              ...agent().sessions,
              { id: "chat-2", title: "另一段", status: "idle", kind: "conversation" },
            ],
          }),
        ],
        projects: [project()],
        plugin_error: false,
      },
      { openAgents: { main: false }, openProjects: { relaydesk: false } },
    );
    const projectRow = screen.getByRole("button", { name: "relaydesk" });
    expect(projectRow).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(projectRow, { detail: 1 });
    expect(props.onToggleProject).not.toHaveBeenCalled();
    fireEvent.keyDown(projectRow, { key: "Enter" });
    fireEvent.keyDown(projectRow, { key: " " });
    expect(props.onToggleProject).toHaveBeenCalledTimes(2);

    const plus = within(projectRow.parentElement!).getByRole("button", { name: "在 relaydesk 启动 Agent" });
    fireEvent.click(plus);
    expect(props.onNew).toHaveBeenCalledWith("relaydesk");

    const agentRow = screen.getByRole("button", { name: "我的助理" });
    expect(agentRow).toHaveAttribute("aria-expanded", "false");
    fireEvent.keyDown(agentRow, { key: "Enter" });
    fireEvent.keyDown(agentRow, { key: " " });
    expect(props.onToggleAgent).toHaveBeenCalledTimes(2);
    expect(props.onOpenAgent).toHaveBeenCalledWith("main");
  });
});

describe("tree: workspace rows lead with the title", () => {
  const titled = () =>
    project({
      branches: [{ ...project().branches[0]!, title: "号池问题排查" }],
    });

  test("the title is primary, the branch name secondary, runs indented under it", () => {
    renderSidebar({ agents: [], projects: [titled()], plugin_error: false });
    const side = document.getElementById("side")!;
    const row = within(side).getByText("号池问题排查").closest(".row")!;
    expect(row.querySelector(".br-txt")?.textContent).toBe("号池问题排查");
    expect(row.querySelector(".br-name")?.textContent).toBe("work-de86");
    const sub = within(side).getByText("整体架构").closest(".row")!;
    expect(sub).toHaveClass("ws-run");
  });

  test("right-click and ⋯ open the workspace menu without opening the workspace", () => {
    const onWorkspaceMenu = vi.fn();
    const props = renderSidebar({ agents: [], projects: [titled()], plugin_error: false }, { onWorkspaceMenu });
    const side = document.getElementById("side")!;
    const row = within(side).getByText("号池问题排查").closest(".row")! as HTMLElement;
    fireEvent.contextMenu(row);
    expect(onWorkspaceMenu).toHaveBeenCalledWith(row, "relaydesk", expect.objectContaining({ name: "work-de86" }));
    fireEvent.click(row.querySelector(".ws-more")!);
    expect(onWorkspaceMenu).toHaveBeenCalledTimes(2);
    expect(props.onGo).not.toHaveBeenCalled();
  });
});

describe("tree: unread rows", () => {
  const chats = (): TreeAgent =>
    agent({
      agent: { id: "cs", name: "客服", dm_session_id: "dm-cs" } as TreeAgent["agent"],
      sessions: [
        { id: "chat-new", title: "新消息", status: "idle", kind: "conversation", unread: true },
        { id: "chat-old", title: "老对话", status: "idle", kind: "conversation" },
      ],
    });

  test("an unread conversation is bold with a dot, and so is its Bot", () => {
    renderSidebar({ agents: [chats()], projects: [], plugin_error: false }, { openAgents: { cs: true } });
    const unread = screen.getByRole("button", { name: /新消息/ });
    expect(unread.closest(".row")).toHaveClass("unread");
    expect(unread).toHaveAccessibleDescription("未读");
    expect(screen.getByRole("button", { name: /老对话/ }).closest(".row")).not.toHaveClass("unread");
    expect(screen.getByRole("button", { name: /客服/ }).closest(".row")).toHaveClass("unread");
  });

  test("a conversation on screen shows read while it is being read", () => {
    renderSidebar(
      { agents: [chats()], projects: [], plugin_error: false },
      { openAgents: { cs: true }, onScreen: (id) => id === "chat-new" },
    );
    expect(screen.getByRole("button", { name: /新消息/ }).closest(".row")).not.toHaveClass("unread");
    expect(screen.getByRole("button", { name: /客服/ })).not.toHaveClass("unread");
  });

  test("a Bot whose own DM is unread is bold", () => {
    const a = agent({ agent: { id: "cs", name: "客服", dm_session_id: "dm-cs" } as TreeAgent["agent"], sessions: [], dm_unread: true });
    renderSidebar({ agents: [a], projects: [], plugin_error: false });
    expect(screen.getByRole("button", { name: /客服/ }).closest(".row")).toHaveClass("unread");
  });

  test("a workspace is bold when one of its conversations is", () => {
    const p = project();
    p.branches[0]!.sessions![0] = { ...p.branches[0]!.sessions![0]!, unread: true };
    renderSidebar({ agents: [], projects: [p], plugin_error: false });
    expect(screen.getByRole("button", { name: /work-de86/ })).toHaveClass("unread");
    expect(screen.getByRole("button", { name: /整体架构/ }).closest(".row")).toHaveClass("unread");
    expect(screen.getByRole("button", { name: /号池问题/ }).closest(".row")).not.toHaveClass("unread");
  });

  test("right-click and ⋯ offer 标为已读 / 标为未读", () => {
    const onMenu = vi.fn();
    const onMarkRead = vi.fn();
    renderSidebar({ agents: [chats()], projects: [], plugin_error: false }, { openAgents: { cs: true }, onMenu, onMarkRead });
    fireEvent.contextMenu(screen.getByRole("button", { name: /新消息/ }));
    const [, items] = onMenu.mock.calls[0]!;
    expect(items.map((i: { label: string }) => i.label)).toEqual(["标为已读"]);
    items[0].onPick();
    expect(onMarkRead).toHaveBeenCalledWith("chat-new", true);

    const old = screen.getByRole("button", { name: /老对话/ }).closest(".row") as HTMLElement;
    fireEvent.click(within(old).getByRole("button", { name: "更多操作" }));
    const [, oldItems] = onMenu.mock.calls[1]!;
    expect(oldItems.map((i: { label: string }) => i.label)).toEqual(["标为未读"]);
    oldItems[0].onPick();
    expect(onMarkRead).toHaveBeenLastCalledWith("chat-old", false);
  });
});

describe("tree: 只看有动静的", () => {
  test("keeps unread, waiting and running rows; 总览 and section headers stay", () => {
    const quiet = agent({
      agent: { id: "quiet", name: "安静的", dm_session_id: "dm-quiet" } as TreeAgent["agent"],
      sessions: [{ id: "q1", title: "早就聊完了", status: "idle", kind: "conversation" }],
    });
    const cs = agent({
      agent: { id: "cs", name: "客服", dm_session_id: "dm-cs" } as TreeAgent["agent"],
      sessions: [
        { id: "c1", title: "新消息", status: "idle", kind: "conversation", unread: true },
        { id: "c2", title: "等你回", status: "waiting", kind: "conversation" },
        { id: "c3", title: "读过了", status: "done", kind: "conversation" },
      ],
    });
    const p = project();
    p.branches.push({
      id: "relaydesk/old",
      name: "old",
      listed_as: "idle",
      session: { id: "w-done", title: "做完的", status: "done", kind: "worker", worker: "cc" },
      sessions: [{ id: "w-done", title: "做完的", status: "done", kind: "worker", worker: "cc" }],
      changes: null,
      open_asks: 0,
    } as TreeProject["branches"][number]);
    const quietProject = project({ project: { id: "blog", tier: "active" } as TreeProject["project"] });
    quietProject.branches = [{ ...p.branches[1]!, id: "blog/old" }];
    const onToggleActiveOnly = vi.fn();
    renderSidebar(
      { agents: [quiet, cs], projects: [p, quietProject], plugin_error: false },
      { openAgents: { quiet: true, cs: true }, openProjects: { relaydesk: true, blog: true }, activeOnly: true, onToggleActiveOnly },
    );
    const side = document.getElementById("side")!;
    expect(within(side).getByText("总览")).toBeTruthy();
    expect(within(side).getByText("Bot")).toBeTruthy();
    expect(within(side).getByText("项目")).toBeTruthy();
    expect(within(side).queryByText("安静的")).toBeNull();
    expect(within(side).getByText("新消息")).toBeTruthy();
    expect(within(side).getByText("等你回")).toBeTruthy();
    expect(within(side).queryByText("读过了")).toBeNull();
    expect(within(side).getByText("work-de86")).toBeTruthy();
    expect(within(side).queryByText("old")).toBeNull();
    expect(within(side).queryByText("blog")).toBeNull();
    const toggle = within(side).getByRole("button", { name: "只看有更新的" });
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(toggle);
    expect(onToggleActiveOnly).toHaveBeenCalled();
  });
});
