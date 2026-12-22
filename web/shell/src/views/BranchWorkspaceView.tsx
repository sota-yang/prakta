import { useEffect, useState } from "react";
import {
  useBranchDiff,
  useCreateSession,
  useGeneralSettings,
  useTree,
  useWorkers,
  listWorkspaceSessions,
} from "../api/queries";
import type { ChangeStat, TreeAgentSession, TreeProjectBranch } from "../api/types";
import { DiffView } from "../components/panes";
import { DiffStat } from "../components/tree";
import { Button } from "../components/controls";
import { Icon } from "../icons";
import { StateGlyph } from "../components/StateGlyph";
import { WorkspaceHeader } from "../components/WorkspaceHeader";
import { useShell } from "../app/shellContext";
import {
  findWorkspaceRow,
  isGoneWorkspace,
  legacyBaseBranch,
  workspaceKey,
} from "../app/router";
import { SessionScreen } from "./SessionScreen";

/**
 * Branch-centric workspace (`#/w/<project>/<branch>`): the container for every
 * session running in its worktree. One header row names it and carries its
 * commit/PR/merge actions; with more than one run a chip row switches between
 * them above the selected run's timeline; without a run it shows the branch
 * diff and a start control.
 */
export function BranchWorkspaceView({ projectId, branch }: { projectId: string; branch: string }) {
  const shell = useShell();
  const { data: tree } = useTree();
  const project = tree?.projects.find((p) => p.project.id === projectId);
  const branchRow = project ? findWorkspaceRow(project.branches, branch) : undefined;
  const gone = isGoneWorkspace(branch);
  const sessions: TreeAgentSession[] = branchRow?.sessions?.length
    ? branchRow.sessions
    : branchRow?.session
      ? [branchRow.session]
      : [];
  const branchLabel = branchRow?.live_branch || branchRow?.name || branch;
  // A new branch forks from what this workspace shows: the checkout's live
  // branch for @base, the branch itself otherwise (not its merge target).
  const branchBase = branchLabel;
  const legacyBase = project ? legacyBaseBranch(project, branch) : null;
  useEffect(() => {
    if (!legacyBase) return;
    shell.go(workspaceKey(projectId, legacyBase), shell.params, { history: "replace" });
    shell.closeTab(workspaceKey(projectId, branch));
  }, [legacyBase, shell, projectId, branch]);

  if (!tree || legacyBase) return <div className="body" />;
  if (!project) {
    return (
      <div className="body">
        <div className="empty">
          找不到项目 <span className="mono">{projectId}</span>。
        </div>
      </div>
    );
  }
  if (gone && !sessions.length) {
    return (
      <div className="body" data-sk={workspaceKey(projectId, branch)}>
        <div className="empty">工作区已删除，无对话记录</div>
      </div>
    );
  }

  const paramSid = shell.params.get("session");
  const initialId =
    (paramSid && sessions.some((s) => s.id === paramSid) ? paramSid : undefined) ??
    sessions.find((s) => s.status === "running" || s.status === "waiting")?.id ??
    sessions[0]?.id;

  if (initialId) {
    return (
      <WorkspaceRun
        projectId={projectId}
        branch={branch}
        sessions={sessions}
        initialId={initialId}
        paramSid={paramSid}
        mainCheckout={!!branchRow?.main_checkout}
        gone={gone}
        branchLabel={branchLabel}
        base={branchBase}
        row={branchRow}
        olderCount={branchRow?.older_sessions_count ?? 0}
        olderCursor={branchRow?.sessions_next_cursor ?? null}
      />
    );
  }
  return (
    <BranchWorkspaceEmpty
      projectId={projectId}
      branch={branch}
      row={branchRow}
      mainCheckout={!!branchRow?.main_checkout}
      branchLabel={branchLabel}
      base={branchBase}
      branchChanges={branchRow?.changes ?? null}
      machineId={project.project.machine_id ?? null}
    />
  );
}

function WorkspaceRun({
  projectId,
  branch,
  sessions,
  initialId,
  paramSid,
  mainCheckout,
  gone,
  branchLabel,
  base,
  row,
  olderCount,
  olderCursor,
}: {
  projectId: string;
  branch: string;
  sessions: TreeAgentSession[];
  initialId: string;
  paramSid: string | null;
  mainCheckout: boolean;
  gone: boolean;
  branchLabel: string;
  base: string;
  row?: TreeProjectBranch;
  olderCount?: number;
  olderCursor?: string | null;
}) {
  const [selectedId, setSelectedId] = useState(initialId);
  const startMenu = useStartMenu(projectId, branch, sessions, mainCheckout, base, branchLabel);
  const paramValid = !!paramSid && sessions.some((s) => s.id === paramSid);
  if (paramValid && paramSid && paramSid !== selectedId) setSelectedId(paramSid);
  const currentId = paramValid ? paramSid! : sessions.some((s) => s.id === selectedId) ? selectedId : initialId;
  const runs = Math.max(row?.session_count ?? 0, sessions.length + (olderCount ?? 0));
  return (
    <div className="body ws-live" data-sk={workspaceKey(projectId, branch)}>
      <WorkspaceHeader
        projectId={projectId}
        branch={branch}
        row={row}
        sessions={sessions}
        selectedId={currentId}
        onStart={gone ? undefined : startMenu}
      />
      {runs > 1 ? (
        <WorkspaceSwitcher
          projectId={projectId}
          branch={branch}
          sessions={sessions}
          selectedId={currentId}
          olderCount={olderCount}
          olderCursor={olderCursor}
        />
      ) : null}
      <SessionScreen key={currentId} sessionId={currentId} inWorkspace />
    </div>
  );
}

function WorkspaceSwitcher({
  projectId,
  branch,
  sessions,
  selectedId,
  olderCount,
  olderCursor,
}: {
  projectId: string;
  branch: string;
  sessions: TreeAgentSession[];
  selectedId: string;
  olderCount?: number;
  olderCursor?: string | null;
}) {
  const shell = useShell();
  const showOlder = async (anchor: HTMLElement, cursor: string | null | undefined = olderCursor) => {
    try {
      const page = await listWorkspaceSessions(projectId, branch, cursor);
      shell.menu(anchor, [
        ...page.items.map((s) => ({
          label: s.title,
          onPick: () => shell.openSession(s.id),
        })),
        ...(page.next_cursor
          ? [{ label: "还有更早的对话", onPick: () => void showOlder(anchor, page.next_cursor) }]
          : []),
      ]);
    } catch {
      shell.toast("加载更早的对话失败");
    }
  };
  return (
    <div className="ws-switch">
      <div className="ws-chips" role="tablist" aria-label="这个工作区的对话">
        {sessions.map((s) => (
          <button
            key={s.id}
            type="button"
            role="tab"
            aria-selected={s.id === selectedId}
            className={`ws-chip${s.id === selectedId ? " on" : ""}`}
            title={s.title}
            onClick={() => shell.go(workspaceKey(projectId, branch), new URLSearchParams({ session: s.id }))}
          >
            <StateGlyph state={s.status} />
            <span className="ws-chip-t">{s.title}</span>
            <span className="ws-chip-time">{s.time_label ?? ""}</span>
          </button>
        ))}
      </div>
      {olderCount ? (
        <Button variant="quiet" className="ws-add" onClick={(e) => void showOlder(e.currentTarget)}>
          更早 {olderCount}
        </Button>
      ) : null}
    </div>
  );
}

/** Build the start-worker mutation and its two choices. */
function useStartMenu(
  projectId: string,
  branch: string,
  liveSessions: TreeAgentSession[],
  mainCheckout: boolean,
  base: string,
  branchLabel: string,
) {
  const shell = useShell();
  const create = useCreateSession();
  const workers = useWorkers();
  const general = useGeneralSettings();

  const start = async (mode: "new" | "existing") => {
    const worker = workers.data?.items.find((w) => w.id === general.data?.default_coder) ?? workers.data?.items[0];
    try {
      const inPlace = mode === "existing" && mainCheckout;
      const s = await create.mutateAsync({
        kind: "worker",
        worker: worker?.id ?? null,
        task: false,
        prompt: inPlace
          ? `只读查看本地 ${branchLabel} 的当前代码并回答：${branchLabel} 上的现状。`
          : mode === "existing"
            ? `在 ${branchLabel} 分支上继续推进当前改动。`
            : `从 ${base} 拉出一个新分支继续推进。`,
        project_id: projectId,
        base: mode === "new" ? base : undefined,
        branch: mode === "existing" ? { mode: "existing", name: branch } : { mode: "new", name: null },
        model: null,
        effort: null,
        read_only: inPlace,
        in_place: inPlace,
        machine_id: null,
      });
      if (mode === "existing") {
        shell.go(workspaceKey(projectId, branch), new URLSearchParams({ session: s.id }));
      } else {
        // The new worker lands on its own random branch; open that session directly.
        shell.openSession(s.id);
      }
    } catch {
      shell.toast("Agent 启动失败，请重试");
    }
  };

  return (anchor: HTMLElement) => {
    const live = liveSessions.filter((s) => s.status === "running" || s.status === "waiting");
    shell.menu(anchor, [
      {
        label: (
          <span className="mi-stack">
            <span>新建分支工作区（推荐）</span>
            <small>基于 {base} 新建，独立工作目录，与运行中的 Agent 互不影响</small>
          </span>
        ),
        onPick: () => void start("new"),
      },
      mainCheckout
        ? {
            label: (
              <span className="mi-stack">
                <span>在本地启动只读 Agent</span>
                <small>不创建分支、不修改文件，直接读取当前检出的代码</small>
              </span>
            ),
            onPick: () => void start("existing"),
          }
        : {
            label: (
              <span className="mi-stack">
                <span>在当前工作区再启动一个</span>
                <small>
                  {live.length
                    ? `将与 ${live.length} 个运行中的 Agent 共用目录：${live.map((s) => s.title).slice(0, 2).join("、")}`
                    : "与此分支共用目录"}
                </small>
              </span>
            ),
            onPick: () => {
              if (
                live.length &&
                !window.confirm(
                  `此分支已有 ${live.length} 个 Agent 在同一工作区运行，同时修改文件可能互相覆盖。仍要再启动一个吗？`,
                )
              ) {
                return;
              }
              void start("existing");
            },
          },
    ]);
  };
}

function BranchWorkspaceEmpty({
  projectId,
  branch,
  row,
  branchLabel,
  base,
  mainCheckout,
  branchChanges,
  machineId,
}: {
  projectId: string;
  branch: string;
  row?: TreeProjectBranch;
  branchLabel: string;
  base: string;
  mainCheckout: boolean;
  branchChanges: ChangeStat | null;
  machineId: string | null;
}) {
  const shell = useShell();
  const create = useCreateSession();
  const workers = useWorkers();
  const general = useGeneralSettings();
  const diff = useBranchDiff(projectId, branch);
  const [error, setError] = useState<string | null>(null);
  const worker = workers.data?.items.find((w) => w.id === general.data?.default_coder) ?? workers.data?.items[0];
  const noWorker = !!workers.data && workers.data.items.length === 0;

  const start = async (inPlace: boolean) => {
    setError(null);
    try {
      const s = await create.mutateAsync({
        kind: "worker",
        worker: worker?.id ?? null,
        task: false,
        prompt: inPlace
          ? `只读查看本地 ${branchLabel} 的当前代码并回答问题。`
          : `在 ${branchLabel} 分支上继续推进当前改动。`,
        project_id: projectId,
        branch: { mode: "existing", name: branch },
        model: null,
        effort: null,
        read_only: inPlace,
        in_place: inPlace,
        machine_id: machineId,
      });
      // The pane target is explicit so it survives the tree refetch; the URL
      // stays branch-centric and clean (the view selects the newest session).
      shell.openWorkerPane(s.id, "changes");
      shell.go(workspaceKey(projectId, branch));
    } catch {
      setError("Agent 启动失败，请重试");
    }
  };

  const startNewBranch = async () => {
    setError(null);
    try {
      const s = await create.mutateAsync({
        kind: "worker",
        worker: worker?.id ?? null,
        task: false,
        prompt: `从 ${base} 拉出一个新分支继续推进。`,
        project_id: projectId,
        base,
        branch: { mode: "new", name: null },
        model: null,
        effort: null,
        read_only: false,
        machine_id: machineId,
      });
      shell.openSession(s.id);
    } catch {
      setError("Agent 启动失败，请重试");
    }
  };

  return (
    <div className="body" data-sk={workspaceKey(projectId, branch)}>
      {mainCheckout ? null : <WorkspaceHeader projectId={projectId} branch={branch} row={row} sessions={[]} />}
      <div className="ws">
        <div className="ws-head">
          {mainCheckout ? (
            <div className="ws-title">
              <Icon name="branch" />
              <span className="mono">
                {projectId} / {branchLabel}
              </span>
              <span className="base-tag">本地</span>
              <span className="ws-stat">
                <DiffStat add={branchChanges?.added ?? undefined} del={branchChanges?.removed ?? undefined} />
              </span>
            </div>
          ) : null}
          {mainCheckout ? (
            <span className="ws-actions">
              <Button variant="quiet" onClick={() => void startNewBranch()} disabled={create.isPending || noWorker}>
                新建分支改代码
              </Button>
              <Button variant="pri" onClick={() => void start(true)} disabled={create.isPending || noWorker}>
                {create.isPending ? "启动中…" : "在本地启动只读 Agent"}
              </Button>
            </span>
          ) : (
            <Button variant="pri" onClick={() => void start(false)} disabled={create.isPending || noWorker}>
              {create.isPending ? "启动中…" : "在此分支启动 Agent"}
            </Button>
          )}
        </div>
        <p className="ws-sub">
          {mainCheckout
            ? "这是你本机的代码目录。只读 Agent 直接在此阅读代码，不创建分支；如需修改代码，请新建分支工作区。"
            : "此分支暂无对话。启动 Agent 后，这里显示它的时间线，右侧显示文件、改动和终端。"}
        </p>
        {noWorker ? (
          <p className="ws-no-worker" role="alert">
            暂无可用的编码 Agent。请先在插件页安装并启用 Claude Code 或 Codex，并确认已登录。
            <Button
              variant="quiet"
              onClick={() => shell.go("plug", new URLSearchParams({ view: "mine" }))}
            >
              去插件页
            </Button>
          </p>
        ) : null}
        {error ? (
          <p className="errt" role="alert">
            {error}
          </p>
        ) : null}
        <div className="docv">
          <div className="dh">
            <span className="mono">{diff.data?.head ? `${diff.data.base ?? "主分支"} → ${diff.data.head}` : "分支改动"}</span>
            <span className="sp" />
            {diff.data ? (
              <span className="mono">
                <span className="add">+{diff.data.added ?? 0}</span> <span className="del">−{diff.data.removed ?? 0}</span>
              </span>
            ) : null}
          </div>
          {diff.isError ? (
            <div className="empty">
              这个分支的改动读不到。
              <Button variant="quiet" onClick={() => void diff.refetch()}>
                重试
              </Button>
            </div>
          ) : diff.data ? (
            diff.data.files?.length ? (
              <DiffView files={diff.data.files ?? []} />
            ) : (
              <div className="empty">
                {mainCheckout
                  ? "本地相对 HEAD 暂无未提交的改动"
                  : `相对 ${diff.data.base ?? "base"} 暂无改动`}
              </div>
            )
          ) : null}
        </div>
      </div>
    </div>
  );
}
