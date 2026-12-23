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
  useSession,
  useTree,
  useWorkers,
} from "../api/queries";
import type { Glyph, PullRequest, TreeAgentSession, TreeProjectBranch } from "../api/types";
import { workspaceLabel } from "../app/conversationList";
import { baseLabel, useMachinesInfo, useWorkerActor } from "../app/lookups";
import { workspaceKey } from "../app/router";
import { useDraft } from "../app/drafts";
import { useShell, type Shell } from "../app/shellContext";
import { canStop, useStopRun } from "../app/useStopRun";
import { Icon } from "../icons";
import { Button, IconButton } from "./controls";
import { ActorButton, ChangesButton, ConversationHeader } from "./ConversationHeader";
import type { MenuItem } from "./Menu";
import { MergeNotice, hasChanges, mergeOutcome, type MergeOutcome } from "./MergeNotice";
import { StateGlyph } from "./StateGlyph";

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

/** The draft-store key a sidebar 提交 / 创建 PR / 合并 waits under until that workspace's header runs it. */
export function workspaceActKey(projectId: string, branch: string): string {
  return `ws-act:${projectId}:${branch}`;
}

/**
 * What the header and the sidebar share about a workspace: its ⋯ menu and the
 * delete confirmation. Simple mode leaves out what only makes sense to someone
 * who works with git.
 */
export function useWorkspaceActions(shell: Pick<Shell, "go" | "split" | "closeTab" | "toast" | "menu" | "drafts" | "pro">) {
  const del = useDeleteBranch();

  const remove = async (t: WorkspaceTarget) => {
    let status;
    try {
      status = await fetchBranchStatus(t.projectId, t.branch);
    } catch {
      shell.toast("读不到它现在的状态，没有删除");
      return;
    }
    if (status.busy) {
      shell.toast(`「${t.label}」还在进行中，请先停止再删除`);
      return;
    }
    const files = status.dirty_count ? `${status.dirty_count} 个没提交的文件会丢失。` : "没有没提交的改动。";
    // `git branch -D` drops commits too, not just the working files.
    const commits = status.ahead
      ? `\n还有 ${status.ahead} 个没合并${shell.pro && status.base ? `到 ${status.base} ` : ""}的提交也会丢失。`
      : "";
    const what = shell.pro ? `分支 ${t.branch} ` : "这个分支";
    if (!window.confirm(`删除「${t.label}」？\n\n会删除${what}和它的工作目录；${files}${commits}`)) return;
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
   * The workspace menu: `lead` items first, then what can be done to it. 提交 /
   * 创建 PR / 合并 always run in the workspace's header, whose guards and
   * confirmations apply; from elsewhere (not `here`) that opens it first. The
   * request is handed over once through the draft store, never the URL.
   */
  const menu = (
    anchor: HTMLElement,
    t: WorkspaceTarget,
    opts: { lead?: MenuItem[]; here?: boolean; onRename?: () => void } = {},
  ) => {
    const managed = !t.mainCheckout && !t.gone;
    const key = workspaceKey(t.projectId, t.branch);
    const act = (name: string) => () => {
      shell.drafts.set(workspaceActKey(t.projectId, t.branch), name);
      if (!opts.here) shell.go(key);
    };
    const known: { value: string | null } = { value: null };
    const path = t.gone || !shell.pro
      ? Promise.resolve(null)
      : fetchBranchStatus(t.projectId, t.branch).then(
          (s) => (known.value = s.path ?? null),
          () => null,
        );
    const items: MenuItem[] = [...(opts.lead ?? [])];
    if (managed) {
      items.push({
        icon: <Icon name="edit" />,
        label: "重命名",
        onPick: opts.onRename ?? (() => shell.go(key, new URLSearchParams({ rename: "1" }))),
      });
    }
    if (managed && shell.pro) {
      items.push(
        { icon: <Icon name="check" />, label: "提交", onPick: act("commit") },
        { icon: <Icon name="gh" />, label: "创建 PR", onPick: act("pr") },
      );
    }
    if (managed) items.push({ icon: <Icon name="branch" />, label: "合并改动", onPick: act("merge") });
    if (shell.pro && t.sessionId) {
      items.push({ icon: <Icon name="panel" />, label: "分屏打开", onPick: () => shell.split(t.sessionId!) });
    }
    if (shell.pro && !t.gone) {
      items.push({ icon: <Icon name="folder" />, label: "复制路径", onPick: () => void copyPath(path, known) });
    }
    if (managed) {
      items.push({ divider: true }, { icon: <Icon name="close" />, label: "删除", onPick: () => void remove(t) });
    }
    shell.menu(anchor, items);
  };

  return { menu, remove };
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
 * A coding conversation's header: its title (rename in place), who works on
 * it and where, its changes, and merging them. Pro mode adds the branch, its
 * commits, the pull request with its checks, and 提交 / 创建 PR. The owner's
 * own checkout shows its live branch and nothing to merge.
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
  /** Starts another conversation in or beside this workspace. */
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
  const workerActor = useWorkerActor();
  const machines = useMachinesInfo();
  const { data: workers } = useWorkers();
  const { data: selected } = useSession(selectedId);
  const stop = useStopRun();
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
  const title = mainCheckout ? sessions.find((s) => s.id === selectedId)?.title || name : row ? workspaceLabel(row) : name;
  const base = row?.base || status.data?.base || "";
  const { data: tree } = useTree();
  const into = baseLabel(base, tree?.projects.find((p) => p.project.id === projectId)?.project, shell.pro);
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
    if (next === (row?.title ?? "") || next === title) return;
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

  const doMerge = async () => {
    // The status is not live: read what is uncommitted right before asking.
    const dirty = (await status.refetch()).data?.dirty_count ?? 0;
    // Simple mode has no 提交, so what the agent left uncommitted goes in with the merge.
    const commitFirst = !shell.pro && dirty > 0;
    const question = pr
      ? `把 PR #${pr.number} 合并到${into}？\n\nGitHub 的分支保护和必需检查照常生效；合并后会删除这个分支和它的工作目录。`
      : `把这些改动合并到${into}？\n\n合并成功后会删除${shell.pro ? `分支 ${name} ` : "这个分支"}和它的工作目录；没保存的文件、终端和正在运行的开发服务器可能丢失。`;
    if (!window.confirm(commitFirst ? `${question}\n\n还有 ${dirty} 个文件没提交，会先一起提交。` : question)) return;
    setOutcome(null);
    if (commitFirst) {
      try {
        await commit.mutateAsync({ projectId, branch, message: title });
      } catch (e) {
        shell.toast(e instanceof ApiError ? e.message : "提交失败，没有合并");
        return;
      }
    }
    merge.mutate(
      { projectId, branch },
      {
        onSuccess: (r) => {
          if (!r.merged) {
            setOutcome(mergeOutcome(r));
            return;
          }
          shell.toast(r.via === "github" ? `已通过 PR 合并到${into}` : `已合并到${into}`);
          shell.closeTab(workspaceKey(projectId, branch));
        },
        onError: (e) => setOutcome(mergeOutcome(null, e)),
      },
    );
  };

  const canMerge = managed && !live && (ahead > 0 || hasChanges(changes));
  const commitHint = live
    ? "还在进行中，等它停下来再提交"
    : dirty
      ? `提交全部 ${dirty} 个没提交的文件`
      : "没有要提交的改动";
  const prHint = live
    ? "还在进行中，等它停下来再创建 PR"
    : dirty
      ? "请先提交改动"
      : ahead
        ? `推送并创建合并到 ${base} 的 PR，标题用这里的名字`
        : `和 ${base} 比还没有提交`;

  // Run an act the sidebar asked for once the status is known; a refusal says why.
  useEffect(() => {
    if (!pendingAct) return;
    // Read the store, not this render's copy: a second header of the same
    // workspace (a parked tab) must find it already taken.
    const act = shell.drafts.get(actKey);
    if (!act) return;
    if (!managed || status.isError) {
      shell.drafts.delete(actKey);
      if (status.isError) shell.toast("读不到它现在的状态，没有执行");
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
      if (canMerge) void doMerge();
      else shell.toast(live ? "还在进行中，等它停下来再合并" : `没有可合并的改动`);
    }
    // The handlers read this render's status; the act runs once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pendingAct, data, status.isError]);

  const actor = workerActor(sessions.find((s) => s.id === selectedId)?.worker);
  const machine = selected ? machines.machine(selected.machine_id) : undefined;
  const openActor = () =>
    shell.go("plug", new URLSearchParams({ id: workers?.items.find((w) => w.id === actor?.id)?.plugin_id ?? actor?.id ?? "" }));
  const more = (anchor: HTMLElement) => {
    const lead: MenuItem[] = [];
    if (canStop(selected)) lead.push({ icon: <Icon name="stop" />, label: "停止", onPick: () => stop(selected) });
    if (onStart && !shell.pro) lead.push({ icon: <Icon name="plus" />, label: "在这里再开一个对话", onPick: () => onStart(anchor) });
    if (selectedId && shell.pro) {
      lead.push({ icon: <Icon name="trace" />, label: "查看完整过程", onPick: () => shell.go(`trace:${selectedId}`) });
    }
    actions.menu(anchor, target, { lead, here: true, onRename: () => setEditing(true) });
  };
  const mergeLabel = merge.isPending || (commit.isPending && !shell.pro) ? "合并中…" : pr ? `合并 PR #${pr.number}` : "合并改动";

  return (
    <div className="workspacetop">
      <ConversationHeader
        onMore={!managed && !shell.pro && !onStart ? undefined : more}
        title={
          editing ? (
            <input
              className="titleinput"
              aria-label="名字"
              defaultValue={row?.title ?? title}
              autoFocus
              onBlur={(e) => saveTitle(e.currentTarget.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") e.currentTarget.blur();
                if (e.key === "Escape") setEditing(false);
              }}
            />
          ) : (
            <h1 className="el" title={title} onDoubleClick={managed ? () => setEditing(true) : undefined}>
              {title}
            </h1>
          )
        }
        about={
          <>
            {actor ? <ActorButton actor={actor} onClick={openActor} /> : null}
            {shell.pro ? (
              <span className="mono el" title={base ? `合并到 ${base}` : undefined}>
                {projectId} / {name}
              </span>
            ) : (
              <span className="el">{projectId}</span>
            )}
            {mainCheckout ? <span>本地代码，只读</span> : null}
            {gone ? <span>已删除</span> : null}
            {shell.pro && !mainCheckout && data?.ahead != null ? (
              <span className="mono no-m" title={`比 ${base} 多 ${data.ahead} 个提交，少 ${data.behind ?? 0} 个`}>
                ↑{data.ahead} ↓{data.behind ?? 0}
              </span>
            ) : null}
            {machine && !machine.isMain ? <span>{machine.name}</span> : null}
            {pr ? (
              <a
                className="prlink"
                href={pr.url}
                target="_blank"
                rel="noreferrer"
                title={`${pr.title ? `${pr.title}，` : ""}${CHECK_TEXT[pr.checks]}`}
              >
                <Icon name="gh" />#{pr.number}
                {CHECK_GLYPH[pr.checks] ? <StateGlyph state={CHECK_GLYPH[pr.checks]} /> : null}
              </a>
            ) : null}
          </>
        }
      >
        {selectedId ? <ChangesButton changes={changes} uncounted={dirty > 0 || ahead > 0} onClick={() => shell.openWorkerPane(selectedId, "changes")} /> : null}
        {managed && shell.pro ? (
          <>
            {dirty ? (
              <Button
                size="sm"
                className="wide-only"
                title={commitHint}
                disabled={live || committing}
                onClick={() => setCommitting(true)}
              >
                提交 {dirty}
              </Button>
            ) : null}
            {data?.github && !pr && (ahead || dirty) ? (
              <Button
                size="sm"
                className="wide-only"
                title={prHint}
                disabled={live || !!dirty || !ahead || openPr.isPending}
                onClick={doOpenPr}
              >
                {openPr.isPending ? "创建中…" : "创建 PR"}
              </Button>
            ) : null}
          </>
        ) : null}
        {canMerge ? (
          <Button
            size="sm"
            title={pr ? "分支保护和必需检查照常生效" : `合并到${into}，完成后删除分支和工作目录`}
            disabled={merge.isPending || commit.isPending}
            onClick={() => void doMerge()}
          >
            {mergeLabel}
          </Button>
        ) : null}
        {onStart && shell.pro ? (
          <IconButton icon="plus" label="再开一个对话" aria-haspopup="menu" onClick={(e) => onStart(e.currentTarget)} />
        ) : null}
      </ConversationHeader>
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
      <span className="dim">{files} 个文件全部收进这次提交</span>
      <Button size="sm" variant="pri" type="submit" disabled={pending || !message.trim()}>
        {pending ? "提交中…" : "确认提交"}
      </Button>
      <Button size="sm" variant="quiet" type="button" onClick={onCancel}>
        取消
      </Button>
    </form>
  );
}
