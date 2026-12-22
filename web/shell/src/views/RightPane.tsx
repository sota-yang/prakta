import { lazy, Suspense, useState } from "react";
import {
  useAgentFiles,
  useBranchDiff,
  useBranchFilesTree,
  useModels,
  useSession,
  useSessionPanel,
  useSessionPanels,
  useSessionPreview,
  useTree,
  useUpdateAgent,
} from "../api/queries";
import { AGENT_COLORS, type FileTreeResponse, type Session } from "../api/types";
import { AgentFileTree, type AgentFileNode } from "../components/AgentFiles";
import { PaneTabs } from "../components/AppFrame";
import type { TabInfo } from "../components/Tabs";
import type { TabDrag } from "../app/tabDrag";
import { Aic, ColorDot } from "../components/Avatar";
import { StateGlyph } from "../components/StateGlyph";
import { BrowserPanel, FileTree, ShapeView, WorkerContext } from "../components/panes";
import { Button, Picker } from "../components/controls";
import { agentRef, useAgentLookup, useMachinesInfo } from "../app/lookups";
import { useShell, type PaneTabId } from "../app/shellContext";
import { isGoneWorkspace, workspaceDiffKey, workspaceFileKey } from "../app/router";
import type { ShapeFileNode } from "../api/types";

// xterm is a large bundle only the terminal tab needs.
const BranchTerminal = lazy(() => import("../components/BranchTerminal").then((m) => ({ default: m.BranchTerminal })));

/** Tabs the shell draws itself; a plugin panel with one of these ids is not shown. */
const BUILT_IN_TABS = new Set(["term", "browser", "afiles"]);
/** Branch 文件/改动 are native workspace tabs now; the branch_panels plugin's duplicates are suppressed. */
const NATIVE_BRANCH_TABS = new Set(["changes", "files"]);

export type PaneTarget =
  | { kind: "wt"; sessionId: string }
  | { kind: "agent"; agentId: string }
  | { kind: "ws"; projectId: string; branch: string; sessionId?: string };

/** The right pane: a branch workspace (its files/diff/terminal/browser), an agent, or a worker session. */
export function RightPane({
  target,
  tab,
  onTab,
  onClose,
  parked = [],
  onUnpark,
  renderParked,
  onTabDragStart,
  onTabDragEnd,
}: {
  target: PaneTarget;
  tab: PaneTabId;
  onTab: (t: PaneTabId) => void;
  onClose: () => void;
  /** Centre tabs dropped onto the pane, shown as tabs after its own. */
  parked?: Array<{ key: string; tabs: TabInfo }>;
  onUnpark?: (key: string) => void;
  renderParked?: (key: string) => React.ReactNode;
  onTabDragStart?: (payload: TabDrag) => void;
  onTabDragEnd?: () => void;
}) {
  if (target.kind === "agent") {
    return (
      <AgentPane
        agentId={target.agentId}
        tab={tab}
        onTab={onTab}
        onClose={onClose}
        parked={parked}
        onUnpark={onUnpark}
        renderParked={renderParked}
        onTabDragStart={onTabDragStart}
        onTabDragEnd={onTabDragEnd}
      />
    );
  }
  const coords =
    target.kind === "wt"
      ? { sessionId: target.sessionId, projectId: undefined as string | undefined, branch: undefined as string | undefined }
      : { sessionId: target.sessionId, projectId: target.projectId, branch: target.branch };
  return (
    <BranchPane
      key={target.kind === "ws" ? `ws:${target.projectId}/${target.branch}` : `wt:${target.sessionId}`}
      targetKind={target.kind}
      sessionId={coords.sessionId}
      projectId={coords.projectId}
      branch={coords.branch}
      tab={tab}
      onTab={onTab}
      onClose={onClose}
      parked={parked}
      onUnpark={onUnpark}
      renderParked={renderParked}
      onTabDragStart={onTabDragStart}
      onTabDragEnd={onTabDragEnd}
    />
  );
}

function AgentPane({
  agentId,
  tab,
  onTab,
  onClose,
  parked = [],
  onUnpark,
  renderParked,
  onTabDragStart,
  onTabDragEnd,
}: RightPaneProps & { agentId: string }) {
  const agent = useAgentLookup()(agentId);
  const panelSession = agent?.dm_session_id;
  const { data: listed } = useSessionPanels(panelSession);
  // Panels are listed per session: an agent's come with its own conversation.
  const panels = (listed?.items ?? []).filter((p) => !BUILT_IN_TABS.has(p.id));
  const panelTabs = panels.map((p) => ({ id: p.id, label: p.title, icon: p.icon ?? "panel" }));
  const parkedTabs = parked.map(({ key, tabs: info }) => ({
    id: `extra:${key}`,
    label: info.title,
    icon: info.icon,
    glyph: info.glyph ?? (info.state ? <StateGlyph state={info.state} /> : undefined),
  }));
  const tabs: Array<{ id: string; label: string; icon?: string; glyph?: React.ReactNode }> = [
    { id: "afiles", label: "文件", icon: "doc" },
    ...panelTabs,
    ...parkedTabs,
  ];
  const parkedKey = tab.startsWith("extra:") ? tab.slice(6) : undefined;
  const settling = !listed && !!panelSession && !BUILT_IN_TABS.has(tab) && !parkedKey;
  const effective = tabs.some((t) => t.id === tab) ? tab : (tabs.find((t) => t.id !== "term") ?? tabs[0]!).id;
  const isPanel = panels.some((p) => p.id === effective);
  const parkedActive = effective.startsWith("extra:") ? effective.slice(6) : undefined;
  return (
    <>
      <PaneTabs
        tabs={tabs}
        active={settling ? tab : effective}
        onSelect={(id) => onTab(id)}
        onClose={onClose}
        draggable
        drag={{ target: { kind: "agent", agentId } }}
        onTabDragStart={onTabDragStart}
        onTabDragEnd={onTabDragEnd}
        onCloseTab={(id) => {
          if (id.startsWith("extra:")) {
            onUnpark?.(id.slice(6));
            if (effective === id) onTab((tabs.find((t) => t.id !== id && t.id !== "term") ?? tabs[0]!).id);
          }
        }}
      />
      <AgentBar agentId={agentId} />
      <div className="rbody">
        {settling ? null : parkedActive && renderParked ? (
          renderParked(parkedActive)
        ) : isPanel && panelSession ? (
          <PanelBody key={`${panelSession}:${effective}`} sessionId={panelSession} panelId={effective} />
        ) : (
          <AgentFilesBody agentId={agentId} />
        )}
      </div>
    </>
  );
}

interface RightPaneProps {
  tab: PaneTabId;
  onTab: (t: PaneTabId) => void;
  onClose: () => void;
  parked?: Array<{ key: string; tabs: TabInfo }>;
  onUnpark?: (key: string) => void;
  renderParked?: (key: string) => React.ReactNode;
  onTabDragStart?: (payload: TabDrag) => void;
  onTabDragEnd?: () => void;
}

function BranchPane({
  targetKind,
  sessionId,
  projectId: projectIdProp,
  branch: branchProp,
  tab,
  onTab,
  onClose,
  parked = [],
  onUnpark,
  renderParked,
  onTabDragStart,
  onTabDragEnd,
}: RightPaneProps & {
  targetKind: "wt" | "ws";
  sessionId?: string;
  projectId?: string;
  branch?: string;
}) {
  const { data: session } = useSession(sessionId ?? null);
  // A worker target names only its session; resolve the branch from the record.
  // A deleted incarnation's name now belongs to whatever reuses it, so it
  // resolves to nothing.
  const gone = branchProp ? isGoneWorkspace(branchProp) : !!session?.workspace_gone;
  const projectId = projectIdProp ?? session?.place.project_id ?? null;
  const branch = gone ? null : (branchProp ?? session?.place.branch ?? null);
  const panelSession = sessionId ?? null;
  const { data: listed } = useSessionPanels(panelSession);
  // `pr` stays with the panel list but is rendered after terminal/browser (last).
  const panels = (listed?.items ?? []).filter(
    (p) =>
      !BUILT_IN_TABS.has(p.id) &&
      !NATIVE_BRANCH_TABS.has(p.id) &&
      (p.id !== "pr" || !!session?.pr_id),
  );
  const panelTabs = panels
    .filter((p) => p.id !== "pr")
    .map((p) => ({ id: p.id, label: p.title, icon: p.icon ?? "panel" }));
  const prTabs = panels
    .filter((p) => p.id === "pr")
    .map((p) => ({ id: p.id, label: p.title, icon: p.icon ?? "gh" }));
  const parkedTabs = parked.map(({ key, tabs: info }) => ({
    id: `extra:${key}`,
    label: info.title,
    icon: info.icon,
    glyph: info.glyph ?? (info.state ? <StateGlyph state={info.state} /> : undefined),
  }));
  const tabs: Array<{ id: string; label: string; icon?: string; glyph?: React.ReactNode }> = [
    { id: "changes", label: "改动", icon: "diff" },
    { id: "files", label: "文件", icon: "doc" },
    ...panelTabs,
    { id: "term", label: "终端", icon: "term" },
    { id: "browser", label: "浏览器", icon: "web" },
    ...prTabs,
    ...parkedTabs,
  ];
  const parkedKey = tab.startsWith("extra:") ? tab.slice(6) : undefined;
  const settling = !listed && !!panelSession && !tabs.some((t) => t.id === tab) && !parkedKey;
  const effective = tabs.some((t) => t.id === tab) ? tab : (tabs.find((t) => t.id !== "term") ?? tabs[0]!).id;
  const isPanel = panels.some((p) => p.id === effective);
  const parkedActive = effective.startsWith("extra:") ? effective.slice(6) : undefined;
  const terminalId = gone
    ? undefined
    : targetKind === "ws" && projectId && branch
      ? `branch:${projectId}/${branch}`
      : sessionId;
  return (
    <>
      <PaneTabs
        tabs={tabs}
        active={settling ? tab : effective}
        onSelect={(id) => onTab(id)}
        onClose={onClose}
        draggable={targetKind === "wt"}
        drag={targetKind === "wt" && sessionId ? { target: { kind: "wt", sessionId } } : undefined}
        onTabDragStart={onTabDragStart}
        onTabDragEnd={onTabDragEnd}
        marker={
          targetKind === "ws" && projectId ? (
            <WorkspaceMarker projectId={projectId} />
          ) : undefined
        }
        onCloseTab={(id) => {
          if (id.startsWith("extra:")) {
            onUnpark?.(id.slice(6));
            if (effective === id) onTab((tabs.find((t) => t.id !== id && t.id !== "term") ?? tabs[0]!).id);
          }
        }}
      />
      {targetKind === "wt" && session ? <WorkerBar session={session} /> : null}
      <div className="rbody">
        {settling ? null : parkedActive && renderParked ? (
          renderParked(parkedActive)
        ) : isPanel && panelSession ? (
          <PanelBody key={`${panelSession}:${effective}`} sessionId={panelSession} panelId={effective} />
        ) : gone && (effective === "changes" || effective === "files" || effective === "term") ? (
          <div className="empty">工作区已删除，改动、文件和终端不再可用</div>
        ) : effective === "changes" && projectId && branch ? (
          <BranchChangesBody projectId={projectId} branch={branch} />
        ) : effective === "files" && projectId && branch ? (
          <BranchFilesBody projectId={projectId} branch={branch} />
        ) : effective === "term" && terminalId ? (
          <Suspense fallback={null}>
            <BranchTerminal key={terminalId} terminalId={terminalId} />
          </Suspense>
        ) : effective === "browser" ? (
          session ? (
            <BrowserBody session={session} />
          ) : (
            <BrowserPanel preview={null} />
          )
        ) : null}
      </div>
    </>
  );
}

function WorkerBar({ session: s }: { session: Session }) {
  const machines = useMachinesInfo();
  return (
    <WorkerContext
      project={s.place.project_id ?? ""}
      branch={s.place.branch ?? ""}
      machine={machines.name(s.machine_id) ?? ""}
      add={s.changes?.added ?? undefined}
      del={s.changes?.removed ?? undefined}
      state={s.status}
      stateText={s.state_text ?? undefined}
    />
  );
}

/** Compact machine marker in the pane tab row; the identity itself lives in
 * the centre workspace header so it is never rendered twice. */
function WorkspaceMarker({ projectId }: { projectId: string }) {
  const machines = useMachinesInfo();
  const { data: tree } = useTree();
  const project = tree?.projects.find((p) => p.project.id === projectId)?.project;
  const name = machines.name(project?.machine_id ?? "");
  if (!name) return null;
  return <span className="pane-machine" title="工作区所在机器">{name}</span>;
}

/** Convert the branch `/files` TreeNode tree to the FileTree shape the pane renders. */
function toShapeNodes(nodes: FileTreeResponse["tree"]): ShapeFileNode[] {
  return nodes.map((n) => ({
    name: n.name,
    path: n.path ?? n.name,
    is_dir: n.type === "dir",
    mark: n.status === "added" ? "new" : n.status === "deleted" ? "deleted" : n.status ? "modified" : "",
    children: n.children ? toShapeNodes(n.children) : undefined,
  }));
}

/** Native branch file tree (workspace-scoped, works with no worker session). */
export function BranchFilesBody({ projectId, branch }: { projectId: string; branch: string }) {
  const shell = useShell();
  const { data } = useBranchFilesTree(projectId, branch);
  const [selected, setSelected] = useState<string | undefined>();
  if (!data) return null;
  return (
    <FileTree
      root={data.root ?? undefined}
      nodes={toShapeNodes(data.tree)}
      selectedPath={selected}
      onOpenFile={(path) => {
        setSelected(path);
        shell.go(workspaceFileKey(projectId, branch, path), undefined, { preview: true });
      }}
      onOpenFilePinned={(path) => {
        setSelected(path);
        shell.go(workspaceFileKey(projectId, branch, path), undefined, { pin: true });
      }}
    />
  );
}

/** Native branch changes (diff against the branch base, untracked included). */
export function BranchChangesBody({ projectId, branch }: { projectId: string; branch: string }) {
  const shell = useShell();
  const { data } = useBranchDiff(projectId, branch);
  if (!data) return null;
  return (
    <div className="pad">
      <div className="plist">
        {(data.files ?? []).map((f) => (
          <div
            key={f.path}
            className="n"
            role="button"
            tabIndex={0}
            onClick={() => shell.go(workspaceDiffKey(projectId, branch, f.path))}
            onKeyDown={(e) => e.key === "Enter" && shell.go(workspaceDiffKey(projectId, branch, f.path))}
          >
            <StateGlyph state="idle" />
            <span className="fn mono">{f.path}</span>
            <span className="add">+{f.added ?? 0}</span>
            {f.removed ? <span className="del">−{f.removed}</span> : null}
          </div>
        ))}
        {!data.files?.length ? <div className="empty">相对 {data.base ?? "base"} 暂无改动</div> : null}
        <button type="button" className="btn ghost" onClick={() => shell.go(workspaceDiffKey(projectId, branch))}>
          在中间查看全部改动
        </button>
      </div>
    </div>
  );
}

function AgentBar({ agentId }: { agentId: string }) {
  const shell = useShell();
  const agent = useAgentLookup()(agentId);
  const models = useModels();
  const updateAgent = useUpdateAgent();
  if (!agent) return null;
  const pickColor = (key: string) =>
    updateAgent.mutate(
      { agentId, body: { color: key } },
      {
        onSuccess: () => shell.toast("已保存"),
        onError: () => shell.toast("保存失败：SOUL.md 格式错误"),
      },
    );
  const pickModel = (model: string) =>
    updateAgent.mutate(
      { agentId, body: { model } },
      { onSuccess: () => shell.toast("已保存"), onError: () => shell.toast("保存失败") },
    );
  return (
    <div className="rctx">
      <button
        type="button"
        className="avb"
        title="更换颜色"
        onClick={(e) =>
          shell.menu(
            e.currentTarget,
            AGENT_COLORS.map(([key, label, hue]) => ({
              icon: <ColorDot hue={hue} />,
              label,
              right: key,
              checked: agent.color === key,
              onPick: () => pickColor(key),
            })),
          )
        }
      >
        <Aic actor={agentRef(agent)} size="sm" />
      </button>
      <span>{agent.name}</span>
      <span className="sp" />
      <Button size="sm" onClick={() => shell.go(`editbot:${agentId}`)}>
        编辑
      </Button>
      <Picker
        selected
        disabled={!models.data?.agent_model_choices?.length}
        title={models.data?.agent_model_choices?.length ? undefined : "没有其他可选模型，请先在 设置 → 模型 中添加"}
        onClick={(e) =>
          shell.menu(
            e.currentTarget,
            (models.data?.agent_model_choices ?? []).map((m) => ({
              label: m,
              mono: true,
              checked: m === agent.model,
              onPick: () => pickModel(m),
            })),
          )
        }
      >
        <span className="mono">{agent.model}</span>
      </Picker>
    </div>
  );
}

/** One right-pane tab's content for a target, for the centre `p:` route and the parked `extra:` tabs. */
export function PaneContent({
  target,
  tab,
}: {
  target: PaneTarget;
  tab: PaneTabId;
}) {
  const { data: session } = useSession(target.kind === "wt" ? target.sessionId : null);
  const agent = useAgentLookup()(target.kind === "agent" ? target.agentId : null);
  const panelSession = target.kind === "wt" ? target.sessionId : target.kind === "agent" ? agent?.dm_session_id : target.sessionId;
  const { data: listed } = useSessionPanels(panelSession);
  const panels = (listed?.items ?? []).filter(
    (p) => !BUILT_IN_TABS.has(p.id) && !NATIVE_BRANCH_TABS.has(p.id) && (p.id !== "pr" || !!session?.pr_id),
  );
  if (panels.some((p) => p.id === tab) && panelSession) {
    return <PanelBody key={`${panelSession}:${tab}`} sessionId={panelSession} panelId={tab} />;
  }
  if (target.kind === "agent") return <AgentFilesBody agentId={target.agentId} />;
  if (target.kind === "ws") {
    if (tab === "files") return <BranchFilesBody projectId={target.projectId} branch={target.branch} />;
    if (tab === "changes") return <BranchChangesBody projectId={target.projectId} branch={target.branch} />;
    if (tab === "term")
      return (
        <Suspense fallback={null}>
          <BranchTerminal terminalId={`branch:${target.projectId}/${target.branch}`} />
        </Suspense>
      );
    if (tab === "browser") return target.sessionId ? <BrowserBodyById sessionId={target.sessionId} /> : <BrowserPanel preview={null} />;
    return null;
  }
  // wt
  const projectId = session?.place.project_id;
  const branch = session?.place.branch;
  if (tab === "files" && projectId && branch) return <BranchFilesBody projectId={projectId} branch={branch} />;
  if (tab === "changes" && projectId && branch) return <BranchChangesBody projectId={projectId} branch={branch} />;
  if (tab === "term")
    return (
      <Suspense fallback={null}>
        <BranchTerminal key={target.sessionId} sessionId={target.sessionId} />
      </Suspense>
    );
  return session ? <BrowserBody session={session} /> : null;
}

/** One plugin panel: diffs and files open in the middle, links where they point. */
function PanelBody({ sessionId, panelId }: { sessionId: string; panelId: string }) {
  const shell = useShell();
  const { data, isError } = useSessionPanel(sessionId, panelId);
  const [selected, setSelected] = useState<string | undefined>();
  if (isError) return <div className="empty">面板数据加载失败</div>;
  if (!data) return null;
  const onHref = (href: string) => {
    const [kind, id, tab] = href.split(":");
    if (/^https?:\/\//.test(href)) window.open(href, "_blank", "noopener,noreferrer");
    else if (kind === "session" && id) shell.openSession(id);
    else if (kind === "pane" && id) shell.openWorkerPane(id, tab);
  };
  return (
    <ShapeView
      shape={data.data}
      selectedPath={selected}
      onOpenDiff={(path) => shell.go(path ? `diff:${sessionId}:${path}` : `diff:${sessionId}`)}
      onOpenFile={(path) => {
        setSelected(path);
        shell.go(`file:${sessionId}:${path}`);
      }}
      onHref={onHref}
    />
  );
}

function BrowserBody({ session }: { session: Session }) {
  const { data, isFetched } = useSessionPreview(session.id);
  if (!isFetched) return null;
  return <BrowserPanel preview={data ?? null} />;
}

/** Browser body from a session id (PaneContent centre route). */
function BrowserBodyById({ sessionId }: { sessionId: string }) {
  const { data: session } = useSession(sessionId);
  return session ? <BrowserBody session={session} /> : null;
}

function AgentFilesBody({ agentId }: { agentId: string }) {
  const shell = useShell();
  const { data } = useAgentFiles(agentId);
  if (!data) return null;
  const nodes: AgentFileNode[] = [];
  const walk = (list: FileTreeResponse["tree"], depth: number) => {
    for (const n of list) {
      const isDir = n.type === "dir";
      const note = n.note ?? undefined;
      const path = n.path ?? n.name;
      nodes.push({
        id: path,
        path,
        note,
        depth,
        kind: isDir ? "dir" : "file",
        onClick: isDir ? undefined : () => openAgentFile(shell.go, agentId, path, n.name),
      });
      if (isDir && n.children) walk(n.children, depth + 1);
    }
  };
  walk(data.tree, 0);
  return <AgentFileTree nodes={nodes} />;
}

/**
 * Map a tree path to the centre tab the prototype opens: canonical file ids
 * for SOUL/MEMORY/USER/memory entries, skill files on the skill route
 * (`skill:<skill id>/<file>`), and other agent-dir files as doc paths.
 */
export function openAgentFile(go: (k: string) => void, agentId: string, path: string, name: string) {
  if (path === "USER.md") return go(`doc:${agentId}:owner`);
  if (path === `agents/${agentId}/SOUL.md` || name === "SOUL.md") return go(`doc:${agentId}:agent`);
  const memIdx = /agents\/[^/]+\/memory\/([^/]+\.md)$/.exec(path);
  if (path.endsWith("/memory/MEMORY.md")) return go(`doc:${agentId}:index`);
  if (memIdx) return go(`doc:${agentId}:${path}`);
  // The server names an agent's skill `<agent>:<skill>`; the file is relative to the skill's folder.
  const skill = /^agents\/([^/]+)\/skills\/([^/]+)\/(.+)$/.exec(path);
  if (skill) return go(`skill:${skill[1]}:${skill[2]}/${skill[3]}`);
  return go(`doc:${agentId}:${path}`);
}
