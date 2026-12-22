import type { ReactNode } from "react";
import type { Session } from "../api/types";
import type { TabInfo } from "../components/Tabs";
import { AddProjectView } from "../views/AddProjectView";
import { AgentDocView } from "../views/AgentDocView";
import { BranchWorkspaceView } from "../views/BranchWorkspaceView";
import { BotTaskView } from "../views/BotTaskView";
import { NewSessionView } from "../views/NewSessionView";
import { OverviewView, type GoneAnswer } from "../views/OverviewView";
import { PluginsView } from "../views/PluginsView";
import { PaneContent, type PaneTarget } from "../views/RightPane";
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
  /** A branch workspace's display title, when it has one. */
  workspaceTitle?: (projectId: string, branch: string) => string | undefined;
  openAskCount: number;
}

export interface RenderContext {
  gone: GoneAnswer[];
  params: URLSearchParams;
}

/**
 * Centre-tab registry: each route owns a view-key prefix, its tab label and
 * its view. Routes still to be built (agent files, settings, skills, plugins,
 * market, usage) are registered with a placeholder so links already resolve;
 * replacing one is a change to its entry only.
 */
export interface RouteDef {
  id: string;
  match: (key: ViewKey) => boolean;
  tab: (key: ViewKey, ctx: TabContext) => TabInfo;
  render: (key: ViewKey, ctx: RenderContext) => ReactNode;
}

const rest = (key: ViewKey) => key.slice(key.indexOf(":") + 1);
const prefix = (p: string) => (key: ViewKey) => key === p || key.startsWith(`${p}:`);

export const ROUTES: RouteDef[] = [
  {
    id: "home",
    match: (k) => k === "home",
    tab: (k, c) => ({ key: k, title: "总览", icon: "inbox", pinned: true, count: c.openAskCount || undefined }),
    render: (_k, c) => <OverviewView gone={c.gone} />,
  },
  {
    id: "new",
    match: (k) => k === "new",
    tab: (k) => ({ key: k, title: "新建对话", icon: "edit" }),
    render: (_k, c) => (c.params.get("mode") === "project" ? <AddProjectView /> : <NewSessionView />),
  },
  {
    id: "newbot",
    match: (k) => k === "newbot",
    tab: (k) => ({ key: k, title: "新建 Bot", icon: "plus" }),
    render: () => <BotTaskView task={{ kind: "newbot" }} />,
  },
  {
    id: "editbot",
    match: prefix("editbot"),
    tab: (k) => ({ key: k, title: "编辑 Bot", icon: "edit" }),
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
    match: prefix("s"),
    tab: (k, c) => {
      const s = c.session(rest(k));
      const worker = !!s && (s.kind === "worker" || s.actor.kind === "worker");
      return {
        key: k,
        title: (worker ? s?.place.branch : undefined) ?? s?.title ?? rest(k),
        state: s?.status,
        mono: worker,
      } as TabInfo;
    },
    render: (k) => <SessionScreen key={k} sessionId={rest(k)} />,
  },
  {
    id: "workspace",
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
      const title = file ? `${file.split("/").pop()} 的改动` : `${c.session(sid ?? "")?.place.branch ?? ""} 的改动`;
      return { key: k, title, icon: "diff", mono: true };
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
    tab: (k) => {
      const ref = workspaceRefOf(k);
      return {
        key: k,
        title: ref?.path ? `${ref.path.split("/").pop()} 的改动` : `${ref?.branch ?? ""} 的改动`,
        icon: "diff",
        mono: true,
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
            ? "浏览器"
            : tab === "afiles" || tab === "files"
              ? "文件"
              : tab === "changes"
                ? "改动"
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
            <PaneContent target={target} tab={tab ?? ""} />
          </div>
        </div>
      );
    },
  },
  {
    id: "plug",
    match: prefix("plug"),
    tab: () => ({ key: "plug", title: "插件", icon: "plug" }),
    render: (_k, c) => <PluginsView key="plug" params={c.params} />,
  },
  {
    id: "set",
    match: prefix("set"),
    tab: () => ({ key: "set", title: "设置", icon: "sliders" }),
    render: (k, c) => <SettingsView key="set" page={c.params.get("page") ?? rest(k) ?? "gen"} />,
  },
  {
    id: "usage",
    match: prefix("usage"),
    tab: () => ({ key: "usage", title: "用量", icon: "bars" }),
    render: () => <UsageView />,
  },
];

export function routeFor(key: ViewKey): RouteDef | undefined {
  return ROUTES.find((r) => r.match(key));
}
