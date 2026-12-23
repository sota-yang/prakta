import { useEffect, useState } from "react";
import { listWorkspaceSessions, useSession, useTree } from "../api/queries";
import { clock, type TreeAgentSession } from "../api/types";
import {
  findWorkspaceRow,
  isGoneWorkspace,
  legacyBaseBranch,
  workspaceKey,
} from "../app/router";
import { useShell } from "../app/shellContext";
import { ChangesPanel } from "../components/ChangesPanel";
import { Button } from "../components/controls";
import { StateGlyph } from "../components/StateGlyph";
import { WorkspaceHeader } from "../components/WorkspaceHeader";
import { SessionScreen } from "./SessionScreen";

/**
 * A branch and every conversation working on it (`#/w/<project>/<branch>`).
 * One header names it; with more than one conversation a row switches between
 * them; without any it shows the branch's changes and a way to start one.
 */
export function BranchWorkspaceView({ projectId, branch }: { projectId: string; branch: string }) {
  const shell = useShell();
  const { data: tree } = useTree();
  const project = tree?.projects.find((p) => p.project.id === projectId);
  const row = project ? findWorkspaceRow(project.branches, branch) : undefined;
  const gone = isGoneWorkspace(branch);
  const sessions: TreeAgentSession[] = row?.sessions?.length ? row.sessions : row?.session ? [row.session] : [];
  const legacyBase = project ? legacyBaseBranch(project, branch) : null;
  useEffect(() => {
    if (!legacyBase) return;
    shell.go(workspaceKey(projectId, legacyBase), shell.params, { history: "replace" });
    shell.closeTab(workspaceKey(projectId, branch));
  }, [legacyBase, shell, projectId, branch]);

  // The conversation on screen stays while it exists, whichever starts next.
  const asked = shell.params.get("session");
  const [selected, setSelected] = useState<string | null>(asked);
  const has = (id: string | null) => !!id && sessions.some((s) => s.id === id);
  // One just started, or older than the listed ones, is known by its own record.
  const { data: unlisted, isPending } = useSession(has(asked) ? null : asked);
  const belongs = unlisted?.place.project_id === projectId && unlisted.place.branch === branch;
  const current =
    (has(asked) || belongs ? asked : has(selected) ? selected : undefined) ??
    sessions.find((s) => s.status === "running" || s.status === "waiting")?.id ??
    sessions[0]?.id;
  if (current && current !== selected) setSelected(current);

  if (!tree || legacyBase || (asked && !has(asked) && isPending)) return <div className="body" />;
  if (!project) {
    return (
      <div className="body empty">
        找不到项目 <span className="mono">{projectId}</span>。
      </div>
    );
  }
  if (gone && !sessions.length) {
    return <div className="body empty">工作目录已经删除，也没有留下对话</div>;
  }

  const mainCheckout = !!row?.main_checkout;
  const label = row?.live_branch || row?.name || branch;
  const start = (extra: Record<string, string>) =>
    shell.go("home", new URLSearchParams({ project: projectId, ...extra }));
  const startHere = () => start(mainCheckout ? { branch, readonly: "1" } : { branch });
  const startMenu = (anchor: HTMLElement) => {
    if (!shell.pro) return startHere();
    shell.menu(anchor, [
      {
        label: "开一个新分支",
        detail: `从 ${label} 分出去，目录独立，互不影响`,
        onPick: () => start({ from: label }),
      },
      mainCheckout
        ? { label: "只读，直接看本地代码", detail: "不建分支，也不改文件", onPick: startHere }
        : { label: "就在这个分支上", detail: "和这里的其他对话共用一个目录", onPick: startHere },
    ]);
  };
  const header = (
    <WorkspaceHeader
      projectId={projectId}
      branch={branch}
      row={row}
      sessions={sessions}
      selectedId={current}
      onStart={gone ? undefined : startMenu}
    />
  );
  if (current) {
    const runs = Math.max(row?.session_count ?? 0, sessions.length + (row?.older_sessions_count ?? 0));
    return (
      <>
        {header}
        {runs > 1 ? (
          <WorkspaceSwitcher
            projectId={projectId}
            branch={branch}
            sessions={sessions}
            selectedId={current}
            olderCount={row?.older_sessions_count ?? 0}
            olderCursor={row?.sessions_next_cursor ?? null}
          />
        ) : null}
        <SessionScreen key={current} sessionId={current} inWorkspace />
      </>
    );
  }
  return (
    <>
      {header}
      <div className="body changesview" data-sk={workspaceKey(projectId, branch)}>
        <div className="workspacestart">
          <p>{mainCheckout ? "这是你本机的代码。可以让助手只读着看，或者开一个新分支去改。" : "这个分支上还没有对话。"}</p>
          {mainCheckout ? (
            <Button variant="pri" onClick={() => start({})}>
              开一个新分支去改
            </Button>
          ) : null}
          <Button variant={mainCheckout ? "default" : "pri"} onClick={startHere}>
            {mainCheckout ? "只读，问问代码" : "在这里开始对话"}
          </Button>
        </div>
        <ChangesPanel projectId={projectId} branch={branch} />
      </div>
    </>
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
  olderCount: number;
  olderCursor: string | null;
}) {
  const shell = useShell();
  const showOlder = async (anchor: HTMLElement, cursor: string | null | undefined = olderCursor) => {
    try {
      const page = await listWorkspaceSessions(projectId, branch, cursor);
      shell.menu(anchor, [
        ...page.items.map((s) => ({ label: s.title, onPick: () => shell.go(`s:${s.id}`) })),
        ...(page.next_cursor
          ? [{ label: "还有更早的对话", onPick: () => void showOlder(anchor, page.next_cursor) }]
          : []),
      ]);
    } catch {
      shell.toast("更早的对话没有加载出来");
    }
  };
  return (
    <div className="switcher">
      <div className="switchtabs" role="tablist" aria-label="这个分支上的对话">
        {sessions.map((s) => (
          <button
            key={s.id}
            type="button"
            role="tab"
            aria-selected={s.id === selectedId}
            title={s.title}
            onClick={() => shell.go(workspaceKey(projectId, branch), new URLSearchParams({ session: s.id }))}
          >
            <StateGlyph state={s.status} />
            <span className="el">{s.title}</span>
            {s.updated_at ? <span className="dim">{clock(s.updated_at)}</span> : null}
          </button>
        ))}
      </div>
      {olderCount ? (
        <Button size="sm" variant="quiet" onClick={(e) => void showOlder(e.currentTarget)}>
          更早的 {olderCount} 个
        </Button>
      ) : null}
    </div>
  );
}
