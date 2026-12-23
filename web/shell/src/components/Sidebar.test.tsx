import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import type { Tree, TreeAgent, TreeAgentSession, TreeProject } from "../api/types";
import { Sidebar, type SidebarProps } from "./Sidebar";

const run = (id: string, title: string, over: Partial<TreeAgentSession> = {}): TreeAgentSession =>
  ({ id, title, status: "idle", kind: "conversation", today: true, ...over }) as TreeAgentSession;

const agent = (over: Partial<TreeAgent> = {}): TreeAgent =>
  ({
    agent: { id: "cs", name: "客服", dm_session_id: "dm-cs" },
    dm: run("dm-cs", "客服"),
    sessions: [run("chat-new", "新消息", { unread: true, channel: "tg" }), run("chat-old", "老对话")],
    worker_sessions: [run("w-new", "号池问题", { kind: "worker", worker: "cc" })],
    open_asks: 0,
    ...over,
  }) as TreeAgent;

const project = (): TreeProject =>
  ({
    project: { id: "relaydesk", name: "relaydesk", path: "/x", tier: "active" },
    open_asks: 0,
    branches: [
      {
        id: "relaydesk/work-de86",
        name: "work-de86",
        title: "号池问题排查",
        listed_as: "live",
        sessions: [
          run("w-new", "号池问题", { status: "running", kind: "worker", worker: "cc" }),
          run("w-old", "整体架构", { kind: "worker", worker: "cc" }),
        ],
        changes: { added: "+12", removed: "−3" },
        open_asks: 0,
      },
      { id: "relaydesk/empty", name: "empty", listed_as: "idle", session: null, sessions: [], changes: null, open_asks: 0 },
      { id: "relaydesk/main", name: "main", listed_as: "idle", main_checkout: true, session: null, sessions: [], changes: null, open_asks: 0 },
    ],
  }) as unknown as TreeProject;

const world = (): Tree => ({ agents: [agent()], projects: [project()], plugin_error: false }) as unknown as Tree;

function renderSidebar(tree: Tree, over: Partial<SidebarProps> = {}) {
  const props: SidebarProps = {
    activeKey: "home",
    tree,
    mode: "simple",
    grouping: "time",
    dark: false,
    workerActor: (id) => (id ? { kind: "worker", id, name: "Claude Code", icon: "cc" } : undefined),
    onGo: vi.fn(),
    onOpen: vi.fn(),
    onNew: vi.fn(),
    onAddProject: vi.fn(),
    onPalette: vi.fn(),
    onMode: vi.fn(),
    onGrouping: vi.fn(),
    onToggleTheme: vi.fn(),
    ...over,
  };
  render(<Sidebar {...props} />);
  return props;
}

const group = (name: string) => screen.getByRole("region", { name });
const row = (name: RegExp) => screen.getByRole("button", { name: (n, el) => name.test(n) && el.classList.contains("convmain") });

describe("simple mode", () => {
  test("one list by time, with no branch names or technical detail", () => {
    renderSidebar(world());
    expect(within(group("进行中")).getByText("号池问题排查")).toBeInTheDocument();
    expect(within(group("今天")).getByText("新消息")).toBeInTheDocument();
    const side = document.getElementById("side")!;
    expect(side).not.toHaveTextContent("work-de86");
    expect(side).not.toHaveTextContent("+12");
    expect(screen.queryByRole("group", { name: "分组方式" })).toBeNull();
    // A coding task shows once, not again under the assistant that started it.
    expect(within(side).queryByText("号池问题")).toBeNull();
  });

  test("a row opens its conversation and the four places are one click away", () => {
    const props = renderSidebar(world());
    fireEvent.click(row(/号池问题排查/));
    expect(props.onOpen).toHaveBeenCalledWith(expect.objectContaining({ key: "w:relaydesk:work-de86" }));
    for (const [name, key] of [["新对话", "home"], ["助手", "bots"], ["插件", "plug"], ["设置", "set"]] as const) {
      fireEvent.click(screen.getByRole("button", { name }));
      expect(props.onGo).toHaveBeenLastCalledWith(key);
    }
    fireEvent.click(screen.getByRole("button", { name: "搜索" }));
    expect(props.onPalette).toHaveBeenCalled();
  });

  test("the switch at the bottom turns pro mode on", () => {
    const props = renderSidebar(world());
    fireEvent.click(within(screen.getByRole("group", { name: "界面模式" })).getByRole("button", { name: "专业" }));
    expect(props.onMode).toHaveBeenCalledWith("pro");
  });

  test("the conversation on screen is marked, whichever of a branch's runs it is", () => {
    renderSidebar(world(), { activeKey: "w:relaydesk:work-de86" });
    expect(row(/号池问题排查/)).toHaveAttribute("aria-current", "page");
    expect(row(/老对话/)).not.toHaveAttribute("aria-current");
  });

  test("a broken plugin shows on 插件", () => {
    renderSidebar({ ...world(), plugin_error: true });
    expect(screen.getByRole("img", { name: "有插件需要处理" })).toBeInTheDocument();
  });

  test("with nothing yet the list says what will appear", () => {
    renderSidebar({ agents: [], projects: [], plugin_error: false } as unknown as Tree);
    expect(screen.getByText(/还没有对话/)).toBeInTheDocument();
  });
});

describe("pro mode", () => {
  test("rows add where the work is and what changed; grouping is a choice", () => {
    const props = renderSidebar(world(), { mode: "pro" });
    expect(row(/号池问题排查/)).toHaveTextContent("relaydesk / work-de862 个对话+12−3");
    expect(row(/新消息/)).toHaveTextContent("客服 · Telegram");
    fireEvent.click(within(screen.getByRole("group", { name: "分组方式" })).getByRole("button", { name: "项目" }));
    expect(props.onGrouping).toHaveBeenCalledWith("project");
  });

  test("a project's group starts a conversation there and folds its empty branches", () => {
    const props = renderSidebar(world(), { mode: "pro", grouping: "project" });
    const g = group("relaydesk");
    expect(within(g).queryByText("empty")).toBeNull();
    fireEvent.click(within(g).getByRole("button", { name: "空分支 2 个" }));
    expect(within(g).getByText("本地")).toBeInTheDocument();
    fireEvent.click(within(g).getByText("empty"));
    expect(props.onGo).toHaveBeenCalledWith("w:relaydesk:empty");
    fireEvent.click(within(g).getByRole("button", { name: "在 relaydesk 新建对话" }));
    expect(props.onNew).toHaveBeenCalledWith("relaydesk");
    fireEvent.click(screen.getByRole("button", { name: "添加项目" }));
    expect(props.onAddProject).toHaveBeenCalled();
  });

  test("an assistant's group leads with its own conversation; coding agents group by name", () => {
    renderSidebar(world(), { mode: "pro", grouping: "assistant" });
    const titles = [...group("客服").querySelectorAll(".convtitle")].map((n) => n.textContent);
    expect(titles).toEqual(["主对话", "新消息", "老对话"]);
    expect(within(group("Claude Code")).getByText("号池问题排查")).toBeInTheDocument();
  });

  test("只看有更新的 hides what is quiet", () => {
    const onNewsOnly = vi.fn();
    renderSidebar(world(), { mode: "pro", newsOnly: true, onNewsOnly });
    expect(screen.queryByText("老对话")).toBeNull();
    expect(screen.getByText("新消息")).toBeInTheDocument();
    expect(screen.getByText("号池问题排查")).toBeInTheDocument();
    const toggle = screen.getByRole("button", { name: "只看有更新的" });
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(toggle);
    expect(onNewsOnly).toHaveBeenCalledWith(false);
  });
});

describe("rows", () => {
  test("an unread one is bold with a dot; on screen it shows read", () => {
    renderSidebar(world());
    expect(row(/新消息/).closest(".conv")).toHaveClass("unread");
    expect(row(/新消息/)).toHaveAccessibleDescription("未读");
    expect(row(/老对话/).closest(".conv")).not.toHaveClass("unread");
  });

  test("a conversation being read is not unread", () => {
    renderSidebar(world(), { onScreen: (id) => id === "chat-new" });
    expect(row(/新消息/).closest(".conv")).not.toHaveClass("unread");
  });

  test("right-click and ⋯ open the row's menu without opening it", () => {
    const onRowMenu = vi.fn();
    const props = renderSidebar(world(), { onRowMenu });
    const el = row(/号池问题排查/).closest<HTMLElement>(".conv")!;
    fireEvent.contextMenu(el);
    expect(onRowMenu).toHaveBeenCalledWith(el, expect.objectContaining({ title: "号池问题排查" }));
    fireEvent.click(screen.getByRole("button", { name: "号池问题排查 的更多操作" }));
    expect(onRowMenu).toHaveBeenCalledTimes(2);
    expect(props.onOpen).not.toHaveBeenCalled();
  });
});
