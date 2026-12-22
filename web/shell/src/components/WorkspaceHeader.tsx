import { useEffect, useRef, useState } from "react";
import { ApiError } from "../api/client";
import {
  fetchBranchStatus,
  useBranchStatus,
  useCommitBranch,
  useDeleteBranch,
  useMergeBranch,
  useOpenPullRequest,
  useRenameWorkspace,
} from "../api/queries";
import type { Glyph, PullRequest, TreeAgentSession, TreeProjectBranch } from "../api/types";
import { workspaceKey } from "../app/router";
import { useDraft } from "../app/drafts";
import { useShell, type Shell } from "../app/shellContext";
import { Icon } from "../icons";
import { Button, IconButton } from "./controls";
import type { MenuItem } from "./Menu";
import { MergeNotice, hasChanges, mergeOutcome, type MergeOutcome } from "./MergeNotice";
import { StateGlyph } from "./StateGlyph";
import { DiffStat } from "./tree";

/** One workspace a menu or confirmation acts on. */
export interface WorkspaceTarget {
  projectId: string;
  branch: string;
  /** What the owner calls it: the title, else the branch name. */
  label: string;
  mainCheckout?: boolean;
  gone?: boolean;
  /** The run 分屏打开 opens beside the current tab. */
  sessionId?: string | null;
}

/**
 * The workspace operations the header and the sidebar share: its ⋯ menu
 * (重命名, 分屏打开, 复制路径, 删除, and from the sidebar the run actions)
 * and the delete confirmation.
 */
/** The draft-store key a sidebar 提交 / 创建 PR / 合并 waits under until that workspace's header runs it. */
export function workspaceActKey(projectId: string, branch: string): string {
  return `ws-act:${projectId}:${branch}`;
}

export function useWorkspaceActions(shell: Pick<Shell, "go" | "split" | "closeTab" | "toast" | "menu" | "drafts">) {
  const del = useDeleteBranch();

  const remove = async (t: WorkspaceTarget) => {
    let status;
    try {
      status = await fetchBranchStatus(t.projectId, t.branch);
    } catch {
      shell.toast("无法读取工作区状态，未删除");
      return;
    }
    if (status.busy) {
      shell.toast(`「${t.label}」中有 Agent 正在运行，请先停止再删除`);
      return;
    }
    const files = status.dirty_count ? `${status.dirty_count} 个未提交的文件将丢失。` : "没有未提交的改动。";
    // `git branch -D` drops commits too, not just the working files.
    const commits = status.ahead
      ? `\n另有 ${status.ahead} 个未合并到 ${status.base || "主分支"} 的提交也会丢失。`
      : "";
    if (!window.confirm(`删除工作区「${t.label}」？\n\n将删除分支 ${t.branch} 及其工作目录；${files}${commits}`)) return;
    try {
      await del.mutateAsync({ projectId: t.projectId, branch: t.branch });
      shell.closeTab(workspaceKey(t.projectId, t.branch));
      shell.toast(`已删除「${t.label}」`);
    } catch (e) {
      shell.toast(e instanceof ApiError ? e.message : "删除失败，请重试");
    }
  };

  /** Copy from the click itself: the path is fetched when the menu opens, and the write waits only if it has not arrived. */
  const copyPath = async (path: Promise<string | null>, known: { value: string | null }) => {
    try {
      const value = known.value ?? (await path);
      if (!value) throw new Error("no path");
      await navigator.clipboard.writeText(value);
      shell.toast("已复制路径");
    } catch {
      shell.toast("复制失败");
    }
  };

  /**
   * The workspace menu. From the sidebar (`opts.full`) it also starts a run
   * and offers 提交 / 创建 PR / 合并, which open the workspace and run in its
   * header (handed over once through the draft store, never the URL) so the
   * header's guards and confirmations apply.
   */
  const menu = (anchor: HTMLElement, t: WorkspaceTarget, opts: { onRename?: () => void; full?: boolean } = {}) => {
    const managed = !t.mainCheckout && !t.gone;
    const key = workspaceKey(t.projectId, t.branch);
    const act = (name: string) => () => {
      shell.drafts.set(workspaceActKey(t.projectId, t.branch), name);
      shell.go(key);
    };
    const known: { value: string | null } = { value: null };
    const path = t.gone
      ? Promise.resolve(null)
      : fetchBranchStatus(t.projectId, t.branch).then(
          (s) => (known.value = s.path ?? null),
          () => null,
        );
    const items: MenuItem[] = [];
    if (opts.full && !t.gone) {
      items.push({
        label: "新建对话",
        onPick: () => shell.go("new", new URLSearchParams({ project: t.projectId, branch: t.branch })),
      });
    }
    if (opts.full && managed) {
      items.push(
        { label: "提交", onPick: act("commit") },
        { label: "创建 PR", onPick: act("pr") },
        { label: "合并", onPick: act("merge") },
      );
    }
    if (managed) {
      items.push({ label: "重命名", onPick: opts.onRename ?? (() => shell.go(key, new URLSearchParams({ rename: "1" }))) });
    }
    if (t.sessionId) items.push({ label: "分屏打开", onPick: () => shell.split(t.sessionId!) });
    if (!t.gone) items.push({ label: "复制路径", onPick: () => void copyPath(path, known) });
    if (managed) items.push({ label: "删除", onPick: () => void remove(t) });
    shell.menu(anchor, items);
  };

  return { menu, remove };
}

function aggregateGlyph(sessions: TreeAgentSession[]): Glyph {
  if (sessions.some((s) => s.status === "waiting")) return "wait";
  if (sessions.some((s) => s.status === "running")) return "run";
  if (sessions.some((s) => s.status === "failed")) return "err";
  if (sessions.some((s) => s.status === "done")) return "done";
  return "idle";
}

const CHECK_GLYPH: Record<PullRequest["checks"], Glyph | null> = {
  running: "run",
  passed: "done",
  failed: "err",
  unknown: null,
};
const CHECK_TEXT: Record<PullRequest["checks"], string> = {
  running: "检查中",
  passed: "检查通过",
  failed: "检查未通过",
  unknown: "没有检查",
};

/**
 * The workspace's one header row: title (inline rename), `branch ← base`,
 * commits ahead/behind, line changes, the PR with its checks and the runs'
 * aggregate state; actions 提交 / 开 PR / 合并 / ⋯. The owner's own checkout
 * shows its live branch and only the menu.
 */
export function WorkspaceHeader({
  projectId,
  branch,
  row,
  sessions,
  selectedId,
  onStart,
}: {
  projectId: string;
  /** The route's branch name (`@base` for the owner's checkout). */
  branch: string;
  row?: TreeProjectBranch;
  sessions: TreeAgentSession[];
  selectedId?: string;
  /** Opens the start menu (another Agent in or beside this workspace). */
  onStart?: (anchor: HTMLElement) => void;
}) {
  const shell = useShell();
  const actions = useWorkspaceActions(shell);
  const gone = !!row?.workspace_gone;
  // A detached incarnation's name may belong to a newer branch: never act on it.
  const status = useBranchStatus(gone ? null : projectId, branch);
  const rename = useRenameWorkspace();
  const commit = useCommitBranch();
  const openPr = useOpenPullRequest();
  const merge = useMergeBranch();
  const mainCheckout = !!row?.main_checkout;
  const managed = !mainCheckout && !gone;
  const [editing, setEditing] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [outcome, setOutcome] = useState<MergeOutcome | null>(null);
  // The sidebar's 重命名 navigates here with `?rename=1`, also when already open.
  const [seenParams, setSeenParams] = useState<URLSearchParams | null>(null);
  if (seenParams !== shell.params) {
    setSeenParams(shell.params);
    if (managed && shell.params.get("rename") === "1") setEditing(true);
  }
  // A sidebar 提交 / 创建 PR / 合并 for this workspace, run once the status is known.
  const actKey = workspaceActKey(projectId, branch);
  const [pendingAct] = useDraft(shell.drafts, actKey);

  const live = sessions.some((s) => s.status === "running" || s.status === "waiting");
  // A run starting or ending changes busy/dirty; the status read is not live.
  const lastLive = useRef(live);
  useEffect(() => {
    if (lastLive.current === live) return;
    lastLive.current = live;
    void status.refetch();
  }, [live, status]);

  const name = mainCheckout ? row?.live_branch || branch : (row?.name ?? branch);
  const title = mainCheckout ? name : row?.title || name;
  const base = row?.base || status.data?.base || "";
  const data = status.data;
  const pr = data?.pr && (data.pr.state === "open" || data.pr.state === "draft") ? data.pr : null;
  const dirty = data?.dirty_count ?? 0;
  const ahead = data?.ahead ?? 0;
  const changes = row?.changes ?? null;
  const target: WorkspaceTarget = {
    projectId,
    branch,
    label: title,
    mainCheckout,
    gone,
    sessionId: selectedId ?? sessions[0]?.id ?? null,
  };

  const saveTitle = (value: string) => {
    setEditing(false);
    const next = value.trim();
    if (next === (row?.title ?? "") || (!row?.title && next === name)) return;
    rename.mutate(
      { projectId, branch, title: next },
      { onError: (e) => shell.toast(e instanceof ApiError ? e.message : "重命名失败") },
    );
  };

  const doCommit = (message: string) => {
    commit.mutate(
      { projectId, branch, message },
      {
        onSuccess: (r) => {
          setCommitting(false);
          shell.toast(`已提交 ${r.files} 个文件`);
        },
        onError: (e) => shell.toast(e instanceof ApiError ? e.message : "提交失败，请重试"),
      },
    );
  };

  const doOpenPr = () =>
    openPr.mutate(
      { projectId, branch },
      {
        onSuccess: (p) => shell.toast(`已创建 PR #${p.number}`),
        onError: (e) => shell.toast(e instanceof ApiError ? e.message : "创建 PR 失败，请重试"),
      },
    );

  const doMerge = () => {
    const question = pr
      ? `将 PR #${pr.number} 合并到 ${base}？\n\nGitHub 的分支保护和必需检查照常生效；合并后删除此工作区的分支和工作目录。`
      : `将 ${name} 合并到 ${base}？\n\n合并成功后会删除此分支及其工作目录；未保存的文件、终端进程和正在运行的开发服务器可能丢失。`;
    if (!window.confirm(question)) return;
    setOutcome(null);
    merge.mutate(
      { projectId, branch },
      {
        onSuccess: (r) => {
          if (!r.merged) {
            setOutcome(mergeOutcome(r));
            return;
          }
          shell.toast(r.via === "github" ? `已通过 PR 合并到 ${base}` : `已合并到 ${base}`);
          shell.closeTab(workspaceKey(projectId, branch));
        },
        onError: (e) => setOutcome(mergeOutcome(null, e)),
      },
    );
  };

  const canMerge = managed && !live && (ahead > 0 || hasChanges(changes));
  const commitHint = live
    ? "有 Agent 正在此工作区运行，请等它停止后再提交"
    : dirty
      ? `提交全部 ${dirty} 个未提交的文件`
      : "没有未提交的改动";
  const prHint = live
    ? "有 Agent 正在运行，请等它停止后再创建 PR"
    : dirty
      ? "请先提交未提交的改动"
      : ahead
        ? `推送并创建合并到 ${base} 的 PR，标题为工作区名称`
        : `相对 ${base} 暂无提交`;

  // Run an act the sidebar asked for once the status is known; a refusal says why.
  useEffect(() => {
    if (!pendingAct) return;
    // Read the store, not this render's copy: a second header of the same
    // workspace (a parked tab) must find it already taken.
    const act = shell.drafts.get(actKey);
    if (!act) return;
    if (!managed || status.isError) {
      shell.drafts.delete(actKey);
      if (status.isError) shell.toast("无法读取工作区状态，操作未执行");
      return;
    }
    if (!data) return;
    shell.drafts.delete(actKey);
    if (act === "commit") {
      if (live || !dirty) shell.toast(commitHint);
      // An act is an event the status unblocks, not state derived from it.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      else setCommitting(true);
    } else if (act === "pr") {
      if (!data.github) shell.toast("该项目未关联 GitHub，无法创建 PR");
      else if (pr) shell.toast(`已有 PR #${pr.number}`);
      else if (live || dirty || !ahead) shell.toast(prHint);
      else doOpenPr();
    } else if (act === "merge") {
      if (canMerge) doMerge();
      else shell.toast(live ? "有 Agent 正在此工作区运行，请等它停止后再合并" : `相对 ${base} 没有可合并的改动`);
    }
    // The handlers read this render's status; the act runs once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingAct, data, status.isError]);

  return (
    <div className="ws-bar">
      <div className="ws-row" role="group" aria-label="工作区">
        <StateGlyph state={aggregateGlyph(sessions)} />
        {editing ? (
          <input
            className="ws-name-in"
            aria-label="工作区名字"
            defaultValue={row?.title ?? title}
            autoFocus
            onBlur={(e) => saveTitle(e.currentTarget.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") e.currentTarget.blur();
              if (e.key === "Escape") setEditing(false);
            }}
          />
        ) : !managed ? (
          <span className={`ws-name${mainCheckout ? " mono" : ""}`}>{title}</span>
        ) : (
          <button type="button" className="ws-name" title="点击重命名" onClick={() => setEditing(true)}>
            {title}
          </button>
        )}
        {mainCheckout ? <span className="base-tag">本地</span> : null}
        {!mainCheckout && (title !== name || base) ? (
          <span className="ws-branch mono" title={row?.id ?? `${projectId}/${branch}`}>
            {title !== name ? name : null}
            {base ? <span className="ws-base"> ← {base}</span> : null}
          </span>
        ) : null}
        {!mainCheckout && data && data.ahead != null ? (
          <span className="ws-ab mono" title={`领先 ${data.ahead} 个提交，落后 ${data.behind ?? 0} 个`}>
            ↑{data.ahead} ↓{data.behind ?? 0}
          </span>
        ) : null}
        <span className="ws-stat mono">
          <DiffStat add={changes?.added ?? undefined} del={changes?.removed ?? undefined} />
        </span>
        {pr ? (
          <a
            className="ws-pr"
            href={pr.url}
            target="_blank"
            rel="noreferrer"
            title={`${pr.title ? `${pr.title} · ` : ""}${CHECK_TEXT[pr.checks]}`}
          >
            <Icon name="gh" />#{pr.number}
            {CHECK_GLYPH[pr.checks] ? <StateGlyph state={CHECK_GLYPH[pr.checks]} /> : null}
          </a>
        ) : null}
        <span className="sp" />
        {managed ? (
          <>
            <Button
              size="sm"
              title={commitHint}
              disabled={live || !data || !dirty || committing}
              onClick={() => setCommitting(true)}
            >
              提交{dirty ? ` ${dirty}` : ""}
            </Button>
            {data?.github && !pr ? (
              <Button size="sm" title={prHint} disabled={live || !!dirty || !ahead || openPr.isPending} onClick={doOpenPr}>
                {openPr.isPending ? "创建中…" : "创建 PR"}
              </Button>
            ) : null}
            <Button
              size="sm"
              title={pr ? `合并 PR #${pr.number}（分支保护和必需检查照常生效）` : `合并到 ${base}，完成后删除分支和工作目录`}
              disabled={!canMerge || merge.isPending}
              onClick={doMerge}
            >
              {merge.isPending ? "合并中…" : pr ? `合并 PR #${pr.number}` : "合并"}
            </Button>
          </>
        ) : null}
        {onStart ? <IconButton icon="plus" label="启动 Agent" onClick={(e) => onStart(e.currentTarget)} /> : null}
        <Button
          size="sm"
          variant="quiet"
          aria-label="更多操作"
          title="更多操作"
          onClick={(e) => actions.menu(e.currentTarget, target, { onRename: () => setEditing(true) })}
        >
          ⋯
        </Button>
      </div>
      {committing ? (
        <CommitForm
          files={dirty}
          initial={row?.title ?? ""}
          pending={commit.isPending}
          onCancel={() => setCommitting(false)}
          onCommit={doCommit}
        />
      ) : null}
      {outcome ? (
        <MergeNotice outcome={outcome} base={base} onOpenSession={shell.openSession} onDismiss={() => setOutcome(null)} />
      ) : null}
    </div>
  );
}

function CommitForm({
  files,
  initial,
  pending,
  onCancel,
  onCommit,
}: {
  files: number;
  initial: string;
  pending: boolean;
  onCancel: () => void;
  onCommit: (message: string) => void;
}) {
  const [message, setMessage] = useState(initial);
  return (
    <form
      className="ws-commit"
      onSubmit={(e) => {
        e.preventDefault();
        if (message.trim()) onCommit(message);
      }}
    >
      <input
        aria-label="提交说明"
        placeholder="提交说明"
        value={message}
        autoFocus
        onChange={(e) => setMessage(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") onCancel();
        }}
      />
      <span className="d">{files} 个文件全部收进这次提交</span>
      <Button size="sm" variant="pri" type="submit" disabled={pending || !message.trim()}>
        {pending ? "提交中…" : "确认提交"}
      </Button>
      <Button size="sm" variant="quiet" type="button" onClick={onCancel}>
        取消
      </Button>
    </form>
  );
}
