import type { ReactNode } from "react";
import type { Session } from "../api/types";
import type { TabInfo } from "../components/Tabs";
import { AddProjectView } from "../views/AddProjectView";
import { AgentDocView } from "../views/AgentDocView";
import { BranchWorkspaceView } from "../views/BranchWorkspaceView";
import { AssistantsView } from "../views/AssistantsView";
import { BotTaskView } from "../views/BotTaskView";
import { HomeView } from "../views/HomeView";
import { PluginsView } from "../views/PluginsView";
import { PaneBody, type PaneTarget } from "../views/RightPane";
import { SessionScreen } from "../views/SessionScreen";
import { SettingsView } from "../views/SettingsView";
import { SkillsPageView } from "../views/SkillsPageView";
import { UsageView } from "../views/UsageView";
import { LegacyDiffRedirect, LegacyFileRedirect } from "../views/smallViews";
import { WdDiffView, WfFileView } from "../views/WorkspaceViews";
import { TraceView } from "../views/TraceView";
import { workspaceRef, workspaceRefOf, workspaceTitle } from "./router";
import type { ViewKey } from "./router";

export interface TabContext {
  session: (id: string) => Session | undefined;
  /** Live worker session behind a `w:` branch key, for its tab state. */
  branchSession?: (projectId: string, branch: string) => Session | undefined;
  /** What a branch workspace is called, once the tree has it. */
  workspaceTitle?: (projectId: string, branch: string) => string | undefined;
  openAskCount: number;
}

export interface RenderContext {
  params: URLSearchParams;
}

/** View registry: each route owns a view-key prefix, its title and tab, and its view. */
export interface RouteDef {
  id: string;
  match: (key: ViewKey) => boolean;
  tab: (key: ViewKey, ctx: TabContext) => TabInfo;
  /** The view names itself on screen, so the frame adds no title bar. */
  header?: boolean;
  render: (key: ViewKey, ctx: RenderContext) => ReactNode;
}

const rest = (key: ViewKey) => key.slice(key.indexOf(":") + 1);
const prefix = (p: string) => (key: ViewKey) => key === p || key.startsWith(`${p}:`);

export const ROUTES: RouteDef[] = [
  {
    id: "home",
    match: (k) => k === "home",
    header: true,
    tab: (k, c) => ({ key: k, title: "新对话", icon: "edit", pinned: true, count: c.openAskCount || undefined }),
    // Another assistant or project in the link starts a fresh form.
    render: (_k, c) => <HomeView key={c.params.toString()} params={c.params} />,
  },
  {
    id: "new",
    match: (k) => k === "new",
    tab: (k) => ({ key: k, title: "添加项目", icon: "folder" }),
    render: () => <AddProjectView />,
  },
  {
    id: "bots",
    match: (k) => k === "bots",
    header: true,
    tab: (k) => ({ key: k, title: "助手", icon: "assistants" }),
    render: () => <AssistantsView />,
  },
  {
    id: "newbot",
    match: (k) => k === "newbot",
    tab: (k) => ({ key: k, title: "新建助手", icon: "plus" }),
    render: () => <BotTaskView task={{ kind: "newbot" }} />,
  },
  {
    id: "editbot",
    match: prefix("editbot"),
    tab: (k) => ({ key: k, title: "编辑助手", icon: "edit" }),
    render: (k) => <BotTaskView key={k} task={{ kind: "editbot", agentId: rest(k) }} />,
  },
  {
    id: "newsched",
    match: prefix("newsched"),
    tab: (k) => ({ key: k, title: "新建定时任务", icon: "clock" }),
    render: (k) => <BotTaskView key={k} task={{ kind: "newsched", agentId: rest(k) }} />,
  },
  {
    id: "editsched",
    match: prefix("editsched"),
    tab: (k) => ({ key: k, title: "编辑定时任务", icon: "clock" }),
    render: (k) => <BotTaskView key={k} task={{ kind: "editsched", scheduleId: rest(k) }} />,
  },
  {
    id: "session",
    header: true,
    match: prefix("s"),
    tab: (k, c) => {
      const s = c.session(rest(k));
      return {
        key: k,
        title: s?.title ?? rest(k),
        state: s?.status,
      } as TabInfo;
    },
    render: (k) => <SessionScreen key={k} sessionId={rest(k)} />,
  },
  {
    id: "workspace",
    header: true,
    match: prefix("w"),
    tab: (k, c) => {
      const ref = workspaceRef(k);
      const s = ref ? c.branchSession?.(ref.projectId, ref.branch) : undefined;
      const title = ref ? c.workspaceTitle?.(ref.projectId, ref.branch) : undefined;
      return {
        key: k,
        title: title ?? (ref ? workspaceTitle(ref.branch) : rest(k)),
        state: s?.status,
        mono: !title,
      } as TabInfo;
    },
    render: (k) => {
      const ref = workspaceRef(k);
      if (!ref) return null;
      return <BranchWorkspaceView key={k} projectId={ref.projectId} branch={ref.branch} />;
    },
  },
  {
    id: "trace",
    match: prefix("trace"),
    tab: (k, c) => ({ key: k, title: `${c.session(rest(k))?.title ?? rest(k)} 的过程`, icon: "trace" }),
    render: (k) => <TraceView key={k} sessionId={rest(k)} />,
  },
  {
    id: "diff",
    match: prefix("diff"),
    tab: (k, c) => {
      const [, sid, ...p] = k.split(":");
      const file = p.join(":");
      const title = file ? `${file.split("/").pop()} 的改动` : `${c.session(sid ?? "")?.title ?? ""} 的改动`;
      return { key: k, title, icon: "diff", mono: !!file };
    },
    render: (k) => {
      const [, sid, ...p] = k.split(":");
      return <LegacyDiffRedirect key={k} sessionId={sid ?? ""} path={p.join(":") || undefined} />;
    },
  },
  {
    id: "file",
    match: prefix("file"),
    tab: (k) => {
      // `file:<sid>:<path...>`: the path may itself contain ":".
      const body = k.slice("file:".length);
      const colon = body.indexOf(":");
      const filePath = colon < 0 ? body : body.slice(colon + 1);
      return { key: k, title: filePath.split("/").pop() ?? "file", icon: "doc", mono: true };
    },
    render: (k) => {
      const [, sid, ...p] = k.split(":");
      return <LegacyFileRedirect key={k} sessionId={sid ?? ""} path={p.join(":")} />;
    },
  },
  {
    id: "wdiff",
    match: prefix("wd"),
    tab: (k, c) => {
      const ref = workspaceRefOf(k);
      const work = ref ? (c.workspaceTitle?.(ref.projectId, ref.branch) ?? workspaceTitle(ref.branch)) : "";
      return {
        key: k,
        title: `${ref?.path?.split("/").pop() ?? work} 的改动`,
        icon: "diff",
        mono: !!ref?.path,
      };
    },
    render: (k) => {
      const ref = workspaceRefOf(k);
      if (!ref) return null;
      return <WdDiffView key={k} projectId={ref.projectId} branch={ref.branch} path={ref.path} />;
    },
  },
  {
    id: "wfile",
    match: prefix("wf"),
    tab: (k) => ({
      key: k,
      title: workspaceRefOf(k)?.path?.split("/").pop() ?? "file",
      icon: "doc",
      mono: true,
    }),
    render: (k) => {
      const ref = workspaceRefOf(k);
      if (!ref || !ref.path) return null;
      return <WfFileView key={k} projectId={ref.projectId} branch={ref.branch} path={ref.path} />;
    },
  },
  {
    id: "doc",
    match: prefix("doc"),
    tab: (k) => {
      const tail = rest(k);
      const file = tail.includes(":") ? tail.slice(tail.indexOf(":") + 1) : tail;
      const canonical: Record<string, string> = { agent: "SOUL.md", index: "MEMORY.md", owner: "USER.md" };
      const name = canonical[file] ?? file.split("/").pop()?.split(":").pop() ?? "doc";
      return { key: k, title: name, icon: "doc", mono: true };
    },
    render: (k) => {
      const [, agentId, ...p] = k.split(":");
      return <AgentDocView key={k} agentId={agentId ?? ""} fileId={p.join(":")} />;
    },
  },
  {
    id: "skill",
    match: prefix("skill"),
    tab: (k) => ({ key: k, title: k.split(":").pop()?.split("/").pop() ?? "技能", icon: "skill", mono: true }),
    // `skill:<skill id>[/<file>]`: skill ids hold a colon (`<agent>:<skill>`) but never a slash.
    render: (k) => {
      const tail = rest(k);
      const slash = tail.indexOf("/");
      const skillId = slash < 0 ? tail : tail.slice(0, slash);
      return <SkillsPageView key={k} initialSkill={skillId} initialPath={slash < 0 ? undefined : tail.slice(slash + 1)} />;
    },
  },
  {
    id: "pane",
    match: prefix("p"),
    tab: (k) => {
      const [, , id, tab] = k.split(":");
      const label =
        tab === "term"
          ? "终端"
          : tab === "browser"
            ? "预览"
            : tab === "afiles" || tab === "files"
              ? "文件"
              : tab === "changes"
                ? "改动"
                : tab === "trace"
                  ? "过程"
                  : tab === "pr"
                    ? "PR"
                    : (tab ?? "");
      return {
        key: k,
        title: `${label} · ${id}`,
        icon: tab === "term" ? "term" : tab === "browser" ? "web" : tab === "pr" ? "gh" : "panel",
      };
    },
    render: (k) => {
      const [, kind, id, tab] = k.split(":");
      const target: PaneTarget = kind === "agent" ? { kind: "agent", agentId: id! } : { kind: "wt", sessionId: id! };
      return (
        <div className="body" data-sk={k}>
          <div className="pane-centre">
            <PaneBody target={target} tab={tab ?? ""} />
          </div>
        </div>
      );
    },
  },
  {
    id: "plug",
    header: true,
    match: prefix("plug"),
    tab: () => ({ key: "plug", title: "插件", icon: "plug" }),
    render: (_k, c) => <PluginsView key="plug" params={c.params} />,
  },
  {
    id: "set",
    header: true,
    match: prefix("set"),
    tab: () => ({ key: "set", title: "设置", icon: "sliders" }),
    render: (k, c) => <SettingsView key="set" page={c.params.get("page") ?? rest(k) ?? "gen"} />,
  },
  {
    id: "usage",
    header: true,
    match: prefix("usage"),
    tab: () => ({ key: "usage", title: "用量", icon: "bars" }),
    render: () => <UsageView />,
  },
];

export function routeFor(key: ViewKey): RouteDef | undefined {
  return ROUTES.find((r) => r.match(key));
}
