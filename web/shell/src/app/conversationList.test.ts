import { describe, expect, test } from "vitest";
import type { Tree, TreeAgent, TreeAgentSession, TreeProject, TreeProjectBranch } from "../api/types";
import { conversationRows, groupByAssistant, groupByProject, groupByTime, withNews } from "./conversationList";

const session = (id: string, over: Partial<TreeAgentSession> = {}): TreeAgentSession =>
  ({ id, title: id, kind: "conversation", status: "idle", today: false, ...over }) as TreeAgentSession;
const branch = (name: string, sessions: TreeAgentSession[], over: Partial<TreeProjectBranch> = {}) =>
  ({ id: `app/${name}`, name, sessions, session: sessions[0] ?? null, ...over }) as TreeProjectBranch;
const tree = (agents: Partial<TreeAgent>[], branches: TreeProjectBranch[] = []): Tree =>
  ({
    agents: agents.map((a) => ({ agent: { id: "main", name: "我的助理" }, sessions: [], ...a })),
    projects: branches.length ? [{ project: { id: "app" }, branches } as unknown as TreeProject] : [],
  }) as unknown as Tree;

const shape = (groups: { label: string; rows: { title: string }[] }[]) =>
  Object.fromEntries(groups.map((g) => [g.label, g.rows.map((r) => r.title)]));

describe("conversationRows", () => {
  test("the assistant's own conversation carries its name and every chat is a row", () => {
    const rows = conversationRows(tree([{ dm: session("dm"), sessions: [session("群「值班」")], scheduled_sessions: [session("整理记忆")] }]));
    expect(rows.map((r) => [r.kind, r.title])).toEqual([
      ["main", "我的助理"],
      ["chat", "群「值班」"],
      ["scheduled", "整理记忆"],
    ]);
  });

  test("runs on one branch are one row, titled by the owner, else by the run", () => {
    const runs = [session("w2", { title: "再改改", status: "done" }), session("w1", { title: "修登录", status: "waiting", unread: true })];
    const [row] = conversationRows(tree([], [branch("login", runs)]));
    expect(row).toMatchObject({ kind: "task", title: "再改改", status: "waiting", unread: true, key: "w:app:login" });
    expect(conversationRows(tree([], [branch("login", runs, { title: "登录页" })]))[0]!.title).toBe("登录页");
  });

  test("runs in the owner's own checkout stay separate, and a branch without runs has no row", () => {
    const rows = conversationRows(
      tree([], [branch("main", [session("a"), session("b")], { main_checkout: true }), branch("empty", [])]),
    );
    expect(rows.map((r) => r.sessionId)).toEqual(["a", "b"]);
  });

  test("a conversation on screen is read as it changes", () => {
    const rows = conversationRows(tree([{ sessions: [session("a", { unread: true })] }]), (id) => id === "a");
    expect(rows[0]!.unread).toBe(false);
  });
});

describe("groupByTime", () => {
  const at = (day: string, hour = "10") => `2026-12-${day}T${hour}:00:00+08:00`;

  test("waiting and running come first, then by day; quiet scheduled runs fold away", () => {
    const rows = conversationRows(
      tree([
        {
          sessions: [
            session("早上", { updated_at: at("16", "09"), today: true }),
            session("刚才", { updated_at: at("16", "14"), today: true }),
            session("昨天的", { updated_at: at("15") }),
            session("上周的", { updated_at: at("09") }),
            session("等你", { updated_at: at("09"), status: "waiting" }),
            session("在做", { updated_at: at("15"), status: "running" }),
          ],
          scheduled_sessions: [
            session("定时的", { updated_at: at("16"), today: true }),
            session("定时没读", { updated_at: at("16", "08"), today: true, unread: true }),
          ],
        },
      ]),
    );
    const groups = groupByTime(rows, new Date(at("16", "15")));
    expect(shape(groups)).toEqual({
      需要你: ["等你"],
      进行中: ["在做"],
      今天: ["刚才", "早上", "定时没读"],
      昨天: ["昨天的"],
      更早: ["上周的"],
      定时运行: ["定时的"],
    });
    expect(groups.filter((g) => g.needsYou).map((g) => g.label)).toEqual(["需要你"]);
    expect(groups.find((g) => g.folded)?.label).toBe("定时运行");
  });

  test("running rows keep their order however often they change", () => {
    const list = (newest: "a" | "b") =>
      groupByTime(
        conversationRows(
          tree([
            {
              sessions: ["a", "b"].map((id) => session(id, { status: "running", updated_at: at("16", id === newest ? "14" : "13") })),
            },
          ]),
        ),
      )[0]!.rows.map((r) => r.id);
    expect(list("a")).toEqual(list("b"));
  });
});

describe("other groupings", () => {
  const t = tree(
    [{ dm: session("dm"), sessions: [session("老的"), session("在聊", { status: "running" })] }],
    [branch("done", [session("w1", { title: "做完的", worker: "cc" })]), branch("ask", [session("w2", { title: "等合并", status: "waiting", worker: "codex" })]), branch("empty", [])],
  );

  test("by project: its live work first, its empty branches apart, chats in their own group", () => {
    const groups = groupByProject(conversationRows(t), t);
    expect(shape(groups)).toEqual({ app: ["等合并", "做完的"], 聊天: ["在聊", "我的助理", "老的"] });
    expect(groups[0]!.emptyWorkspaces?.map((b) => b.name)).toEqual(["empty"]);
  });

  test("by assistant: its own conversation leads, coding agents follow", () => {
    expect(shape(groupByAssistant(conversationRows(t), t))).toEqual({
      我的助理: ["我的助理", "在聊", "老的"],
      cc: ["做完的"],
      codex: ["等合并"],
    });
  });

  test("只看有更新的 keeps unread, live and on-screen rows", () => {
    expect(withNews(conversationRows(t), (id) => id === "老的").map((r) => r.title).sort()).toEqual(["在聊", "等合并", "老的"].sort());
  });
});
