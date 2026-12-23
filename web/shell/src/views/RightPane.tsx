import { lazy, Suspense, useState } from "react";
import {
  useAgentFiles,
  useBranchFile,
  useBranchFilesTree,
  useBranchStatus,
  useSession,
  useSessionEntries,
  useSessionPanel,
  useSessionPanels,
  useSessionPreview,
  useTree,
  useUpdateAgent,
} from "../api/queries";
import { AGENT_COLORS, plainSummary, type FileTreeResponse, type ShapeFileNode } from "../api/types";
import { agentRef, useAgentLookup } from "../app/lookups";
import { findWorkspaceRow, isGoneWorkspace, workspaceFileKey } from "../app/router";
import { useShell, type PaneTabId } from "../app/shellContext";
import type { TabDrag } from "../app/tabDrag";
import { AgentFileTree, type AgentFileNode } from "../components/AgentFiles";
import { PaneTabs, type PaneContext, type PaneTab } from "../components/AppFrame";
import { AssistantModel } from "../components/AssistantModel";
import { Aic, ColorDot } from "../components/Avatar";
import { ChangesPanel } from "../components/ChangesPanel";
import { Button, GhostButton, IconButton } from "../components/controls";
import { EditorBody, isMarkdownPath } from "../components/FileEditor";
import { hasChanges } from "../components/MergeNotice";
import { BrowserPanel, FileTree, ShapeView } from "../components/panes";
import { StateGlyph } from "../components/StateGlyph";
import type { TabInfo } from "../components/Tabs";
import { StepLine } from "../components/ToolStep";
import { stepsOf } from "../components/timelineModel";

// xterm is a large bundle only the terminal tab needs.
const BranchTerminal = lazy(() => import("../components/BranchTerminal").then((m) => ({ default: m.BranchTerminal })));

export type PaneTarget = PaneContext;

/** The tabs the shell draws itself; a plugin panel with one of these ids is not shown. */
const OWN_TABS: Record<string, string> = {
  changes: "改动",
  browser: "预览",
  files: "文件",
  afiles: "文件",
  term: "终端",
  trace: "过程",
};

const PARKED = "extra:";

/** The session, project and branch a target stands for. */
function useTarget(target: PaneTarget | null) {
  const agent = useAgentLookup()(target?.kind === "agent" ? target.agentId : null);
  const sessionId = target?.sessionId ?? null;
  const { data: session } = useSession(sessionId);
  const { data: tree } = useTree();
  // Panels are listed per session: an assistant's come with its main conversation.
  const panelSession = target?.kind === "agent" ? (agent?.dm_session_id ?? null) : sessionId;
  const { data: listed } = useSessionPanels(panelSession);
  // A deleted workspace's branch name now belongs to whatever reuses it, so it resolves to nothing.
  const gone = target?.kind === "ws" ? isGoneWorkspace(target.branch) : !!session?.workspace_gone;
  const projectId = (target?.kind === "ws" ? target.projectId : session?.place.project_id) ?? null;
  const branch = gone ? null : ((target?.kind === "ws" ? target.branch : session?.place.branch) ?? null);
  const row =
    projectId && branch
      ? findWorkspaceRow(tree?.projects.find((p) => p.project.id === projectId)?.branches ?? [], branch)
      : undefined;
  return {
    session,
    panelSession,
    /** Unknown until the panels are listed. */
    panels: listed?.items.filter((p) => !(p.id in OWN_TABS) && (p.id !== "pr" || !!session?.pr_id)),
    gone,
    projectId,
    branch,
    changes: row?.changes ?? session?.changes,
    known: !!tree && (!sessionId || !!session),
  };
}

/**
 * The tabs a target has something in, in the order they are shown; undefined
 * while that is not known yet. A tab asked for by name (`asked`) stays even
 * when it is empty.
 */
export function usePaneTabs(target: PaneTarget | null, pro: boolean, asked?: PaneTabId): PaneTab[] | undefined {
  const t = useTarget(target);
  const { data: preview } = useSessionPreview(target && target.kind !== "agent" ? target.sessionId : null);
  // Work done outside a conversation is not in the count yet.
  const { data: status } = useBranchStatus(t.branch ? t.projectId : null, t.branch);
  const changed = hasChanges(t.changes) || !!status?.dirty_count || !!status?.ahead;
  if (!target) return [];
  if (!t.known) return undefined;
  const has = (id: string, shown: boolean): PaneTab[] => (shown || asked === id ? [{ id, label: OWN_TABS[id]! }] : []);
  const plugin = (pr: boolean): PaneTab[] =>
    (t.panels ?? [])
      .filter((p) => (p.id === "pr") === pr && (!pr || pro || asked === "pr"))
      .map((p) => ({ id: p.id, label: p.title }));
  const trace = has("trace", pro && !!target.sessionId);
  if (target.kind === "agent") return [...has("afiles", pro), ...plugin(false), ...trace];
  // Without its directory only the record is left.
  if (!t.branch) return trace;
  return [
    ...has("changes", changed),
    ...has("browser", !!preview?.url),
    ...has("files", true),
    ...plugin(false),
    ...has("term", pro),
    ...plugin(true),
    ...trace,
  ];
}

/**
 * The side panel: the tabs of the conversation on screen, or of another one
 * opened from it (`other`), which then says whose they are.
 */
export function RightPane({
  target,
  tabs: own,
  tab,
  file,
  other = false,
  full,
  onFull,
  onTab,
  onClose,
  parked = [],
  onUnpark,
  renderParked,
  onTabDragStart,
  onTabDragEnd,
}: {
  target: PaneTarget;
  /** From `usePaneTabs`; undefined while they are not known. */
  tabs: PaneTab[] | undefined;
  tab: PaneTabId;
  file?: { path: string };
  other?: boolean;
  full?: boolean;
  onFull?: (full: boolean) => void;
  onTab: (t: PaneTabId) => void;
  onClose: () => void;
  /** Centre tabs dropped onto the pane, shown as tabs after its own. */
  parked?: Array<{ key: string; tabs: TabInfo }>;
  onUnpark?: (key: string) => void;
  renderParked?: (key: string) => React.ReactNode;
  onTabDragStart?: (payload: TabDrag) => void;
  onTabDragEnd?: () => void;
}) {
  const { panels } = useTarget(target);
  const tabs: PaneTab[] = [
    ...(own ?? []),
    ...parked.map(({ key, tabs: info }) => ({
      id: `${PARKED}${key}`,
      label: info.title,
      glyph: info.glyph ?? (info.state ? <StateGlyph state={info.state} /> : undefined),
    })),
  ];
  // The first tab that opens without starting anything: a terminal opens only when asked for.
  const fallback = (tabs.find((t) => t.id !== "term") ?? tabs[0])?.id;
  const known = tabs.some((t) => t.id === tab);
  // A plugin's tab may still be on its way; do not flash another one meanwhile.
  const settling = !known && (own === undefined || (!panels && !(tab in OWN_TABS)));
  const active = known || settling ? tab : fallback;
  const parkedKey = active?.startsWith(PARKED) ? active.slice(PARKED.length) : undefined;
  const drag =
    target.kind === "agent"
      ? { target: { kind: "agent" as const, agentId: target.agentId } }
      : target.kind === "wt"
        ? { target: { kind: "wt" as const, sessionId: target.sessionId } }
        : undefined;
  return (
    <>
      <PaneTabs
        tabs={tabs}
        active={active ?? ""}
        onSelect={onTab}
        onClose={onClose}
        full={full}
        onFull={onFull}
        draggable={!!drag}
        drag={drag}
        onTabDragStart={onTabDragStart}
        onTabDragEnd={onTabDragEnd}
        onCloseTab={(id) => {
          onUnpark?.(id.slice(PARKED.length));
          if (active === id && fallback) onTab(fallback);
        }}
      />
      {target.kind === "agent" ? <AgentBar agentId={target.agentId} /> : other ? <OtherBar target={target} /> : null}
      <div className="rbody">
        {settling || !active ? null : parkedKey ? renderParked?.(parkedKey) : <PaneBody target={target} tab={active} file={file} />}
      </div>
    </>
  );
}

/** One tab's content, in the panel or as a centre view (the `p:` route). */
export function PaneBody({ target, tab, file }: { target: PaneTarget; tab: PaneTabId; file?: { path: string } }) {
  const t = useTarget(target);
  if (t.panels?.some((p) => p.id === tab) && t.panelSession) {
    return <PluginPanel key={`${t.panelSession}:${tab}`} sessionId={t.panelSession} panelId={tab} />;
  }
  if (tab === "trace") return target.sessionId ? <ActivityPanel key={target.sessionId} sessionId={target.sessionId} /> : null;
  if (target.kind === "agent") return <AgentFilesBody agentId={target.agentId} />;
  if (tab === "browser") return target.sessionId ? <PreviewBody sessionId={target.sessionId} /> : <BrowserPanel preview={null} />;
  if (t.gone) return <div className="empty">工作目录已经删除，改动、文件和终端都看不到了</div>;
  if (!t.projectId || !t.branch) return null;
  if (tab === "changes") {
    return (
      <ChangesPanel
        key={`${t.projectId}/${t.branch}`}
        projectId={t.projectId}
        branch={t.branch}
        sessionId={target.sessionId}
        focus={file}
      />
    );
  }
  if (tab === "files") return <BranchFilesBody key={`${t.projectId}/${t.branch}`} projectId={t.projectId} branch={t.branch} />;
  if (tab === "term") {
    const terminalId = target.kind === "ws" ? `branch:${t.projectId}/${t.branch}` : target.sessionId;
    return (
      <Suspense fallback={null}>
        <BranchTerminal key={terminalId} terminalId={terminalId} />
      </Suspense>
    );
  }
  return null;
}

/** Whose tabs these are, when not those of the conversation on screen. */
function OtherBar({ target }: { target: PaneTarget }) {
  const shell = useShell();
  const { session, projectId, branch } = useTarget(target);
  if (!session) return null;
  return (
    <div className="rctx">
      <Aic actor={session.actor} size="sm" />
      <span className="el">{session.title}</span>
      {shell.pro && projectId && branch ? (
        <span className="mono dim el">
          {projectId} / {branch}
        </span>
      ) : null}
      <span className="sp" />
      <GhostButton onClick={() => shell.openSession(session.id)}>去这个对话</GhostButton>
    </div>
  );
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

/**
 * A branch's files. Pro mode opens one as a tab in the middle; simple mode has
 * no tabs, so the file shows in place of the tree with a way back.
 */
export function BranchFilesBody({ projectId, branch }: { projectId: string; branch: string }) {
  const shell = useShell();
  const { data } = useBranchFilesTree(projectId, branch);
  const [selected, setSelected] = useState<string | undefined>();
  const [reading, setReading] = useState(false);
  if (!data) return null;
  if (reading && selected && !shell.pro) {
    return <FileReader projectId={projectId} branch={branch} path={selected} onBack={() => setReading(false)} />;
  }
  return (
    <FileTree
      root={shell.pro ? (data.root ?? undefined) : undefined}
      nodes={toShapeNodes(data.tree)}
      selectedPath={selected}
      onOpenFile={(path) => {
        setSelected(path);
        if (shell.pro) shell.go(workspaceFileKey(projectId, branch, path), undefined, { preview: true });
        else setReading(true);
      }}
      onOpenFilePinned={(path) => {
        if (shell.pro) shell.go(workspaceFileKey(projectId, branch, path), undefined, { pin: true });
      }}
    />
  );
}

function FileReader({
  projectId,
  branch,
  path,
  onBack,
}: {
  projectId: string;
  branch: string;
  path: string;
  onBack: () => void;
}) {
  const shell = useShell();
  const { data, isError } = useBranchFile(projectId, branch, path);
  return (
    <div className="filereader">
      <div className="rctx">
        <IconButton icon="back" label="回到文件列表" onClick={onBack} />
        <span className="mono el" title={path}>
          {path}
        </span>
        <span className="sp" />
        <GhostButton icon="edit" onClick={() => shell.go(workspaceFileKey(projectId, branch, path))}>
          编辑
        </GhostButton>
      </div>
      {isError ? (
        <div className="empty">这个文件读不出来</div>
      ) : data ? (
        <EditorBody value={data.content ?? ""} path={path} language={data.language} readOnly preview={isMarkdownPath(path)} />
      ) : null}
    </div>
  );
}

/** Every command of a conversation under the remark it followed. */
function ActivityPanel({ sessionId }: { sessionId: string }) {
  const shell = useShell();
  const { data: entries } = useSessionEntries(sessionId);
  if (!entries) return null;
  const rows = entries.flatMap((e) => {
    if (e.kind === "message" && e.speaker.kind !== "person") {
      const text = plainSummary(e.text, 120);
      return text ? [<h3 key={e.id}>{e.speaker.kind === "owner" ? `你：${text}` : text}</h3>] : [];
    }
    return e.kind === "tool"
      ? stepsOf(e).map((s, i) => <StepLine key={`${e.id}:${i}`} step={s} source={{ sessionId, seq: e.seq, index: i }} />)
      : [];
  });
  return (
    <div className="activity">
      {rows.length ? rows : <div className="empty">还没有动作</div>}
      <GhostButton icon="trace" onClick={() => shell.go(`trace:${sessionId}`)}>
        查看完整过程
      </GhostButton>
    </div>
  );
}

function AgentBar({ agentId }: { agentId: string }) {
  const shell = useShell();
  const agent = useAgentLookup()(agentId);
  const updateAgent = useUpdateAgent();
  if (!agent) return null;
  return (
    <div className="rctx">
      <button
        type="button"
        className="avb"
        title="换颜色"
        onClick={(e) =>
          shell.menu(
            e.currentTarget,
            AGENT_COLORS.map(([key, label, hue]) => ({
              icon: <ColorDot hue={hue} />,
              label,
              checked: agent.color === key,
              onPick: () =>
                updateAgent.mutate(
                  { agentId, body: { color: key } },
                  { onError: () => shell.toast("保存失败，这个助手的设定文件可能写错了") },
                ),
            })),
          )
        }
      >
        <Aic actor={agentRef(agent)} size="sm" />
      </button>
      <span className="el">{agent.name}</span>
      <span className="sp" />
      <AssistantModel agent={agent} />
      <Button size="sm" onClick={() => shell.go(`editbot:${agentId}`)}>
        编辑
      </Button>
    </div>
  );
}

/** One plugin panel: diffs and files open in the middle, links where they point. */
function PluginPanel({ sessionId, panelId }: { sessionId: string; panelId: string }) {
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

function PreviewBody({ sessionId }: { sessionId: string }) {
  const { data, isFetched } = useSessionPreview(sessionId);
  return isFetched ? <BrowserPanel preview={data ?? null} /> : null;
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
