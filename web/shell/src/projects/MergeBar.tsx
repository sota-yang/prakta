import { useState } from "react";
import { ApiError } from "../api/client";
import {
  useBranchStatus,
  useCommitBranch,
  useDeleteBranch,
  useMergeBranch,
  useOpenPullRequest,
} from "../api/queries";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { Button, IconButton } from "../ui/controls";
import { mergeOutcome, type MergeOutcome } from "./mergeOutcome";

const CHECKS = { unknown: "", running: "检查中", passed: "检查通过", failed: "检查未通过" } as const;

/** Takes a branch's changes in: merge them, open a pull request, or look at the files first. */
export function MergeBar({
  projectId,
  branch,
  title,
  onSession,
}: {
  projectId: string;
  branch: string;
  /** What uncommitted work is committed as. */
  title: string;
  onSession: (sessionId: string) => void;
}) {
  const shell = useShell();
  const status = useBranchStatus(projectId, branch);
  const commit = useCommitBranch();
  const merge = useMergeBranch();
  const openPr = useOpenPullRequest();
  const remove = useDeleteBranch();
  const [outcome, setOutcome] = useState<MergeOutcome | null>(null);
  const now = status.data;
  if (outcome?.kind === "merged") {
    return (
      <p className="work">
        <Icon name="tick" />
        已合并到 {now?.base}，分支及其目录已删除
      </p>
    );
  }
  if (status.error instanceof ApiError && status.error.status === 404) return <p className="work">分支已合并或删除</p>;
  if (!now || now.main_checkout) return null;
  const pr = now.pr && (now.pr.state === "open" || now.pr.state === "draft") ? now.pr : null;
  const working = commit.isPending || merge.isPending;

  const takeIn = async () => {
    // Someone may have written more since it was last read.
    const dirty = (await status.refetch()).data?.dirty_count ?? 0;
    const sure = await shell.ask({
      title: pr ? `合并 PR #${pr.number}？` : `合并到 ${now.base}？`,
      note: `${dirty ? `${dirty} 个未提交的文件将一并提交。` : ""}合并后删除该分支及其目录，未保存的内容和打开的终端会丢失。`,
      confirm: "合并",
    });
    if (!sure) return;
    setOutcome(null);
    try {
      if (dirty) await commit.mutateAsync({ projectId, branch, message: title });
      const result = mergeOutcome(await merge.mutateAsync({ projectId, branch }));
      setOutcome(result);
      if (result.kind === "merged") shell.toast(`已合并到 ${now.base}`);
    } catch (error) {
      setOutcome(mergeOutcome(null, error));
    }
  };
  const propose = async () => {
    try {
      if (now.dirty_count) await commit.mutateAsync({ projectId, branch, message: title });
      const made = await openPr.mutateAsync({ projectId, branch });
      shell.toast(`已创建 PR #${made.number}`);
    } catch (error) {
      shell.failed(error, "创建 PR 失败，请重试");
    }
  };
  const erase = async () => {
    const sure = await shell.ask({
      title: `删除分支 ${now.name}？`,
      note: "分支上的变更将丢失，无法恢复。",
      confirm: "删除",
      danger: true,
    });
    if (!sure) return;
    try {
      await remove.mutateAsync({ projectId, branch });
      shell.toast("已删除");
    } catch (error) {
      shell.failed(error, "删除失败，请重试");
    }
  };

  return (
    <div className="mergebar">
      {outcome ? <Refused outcome={outcome} onSession={onSession} /> : null}
      <div className="acts">
        <Button kind="pri" icon="branch" busy={working} disabled={now.busy} onClick={() => void takeIn()}>
          {pr ? `合并 PR #${pr.number}` : `合并到 ${now.base}`}
        </Button>
        {pr ? (
          <a className="btn sm quiet" href={pr.url} target="_blank" rel="noreferrer">
            <Icon name="gh" />
            查看 PR
          </a>
        ) : now.github ? (
          <Button kind="quiet" busy={openPr.isPending} disabled={now.busy} onClick={() => void propose()}>
            创建 PR
          </Button>
        ) : null}
        <span className="hint">{now.busy ? "正在修改，停止后可合并" : pr ? CHECKS[pr.checks] : now.name}</span>
        <span className="sp" />
        <IconButton
          icon="more"
          label="更多分支操作"
          aria-haspopup="menu"
          onClick={(e) =>
            shell.menu(e.currentTarget, [
              { label: "查看文件", icon: <Icon name="doc" />, run: () => go(`${path("r", projectId, "files")}?branch=${encodeURIComponent(branch)}`) },
              { label: "打开终端", icon: <Icon name="term" />, run: () => go(`${path("r", projectId, "terminal")}?branch=${encodeURIComponent(branch)}`) },
              "-",
              { label: "删除", icon: <Icon name="close" />, bad: true, run: () => void erase() },
            ])
          }
        />
      </div>
    </div>
  );
}

function Refused({ outcome, onSession }: { outcome: MergeOutcome; onSession: (sessionId: string) => void }) {
  switch (outcome.kind) {
    case "merged":
      return null;
    case "conflict":
      return (
        <div role="alert">
          <b>合并失败：存在冲突</b>
          <Files files={outcome.files} />
          <p>在对话中解决冲突后重试</p>
        </div>
      );
    case "dirty":
      return (
        <div role="alert">
          <b>合并失败：存在未提交的变更</b>
          {outcome.sides.map((s) => (
            <div key={s.where}>
              {s.where}
              <Files files={s.files} />
            </div>
          ))}
        </div>
      );
    case "busy":
      return (
        <div role="alert">
          <b>合并失败：分支正在使用</b>
          {outcome.sessionId ? (
            <button type="button" className="tx" onClick={() => onSession(outcome.sessionId!)}>
              查看对话
            </button>
          ) : null}
        </div>
      );
    case "refused":
      return (
        <div role="alert">
          <b>合并失败：GitHub 拒绝了请求</b>
          {outcome.message ? <p className="mono">{outcome.message}</p> : null}
        </div>
      );
    case "offline":
      return (
        <div role="alert">
          <b>合并失败：机器离线</b>
        </div>
      );
    case "failed":
      return (
        <div role="alert">
          <b>合并失败</b>
          {outcome.message ? <p className="mono">{outcome.message}</p> : null}
        </div>
      );
  }
}

function Files({ files }: { files: string[] }) {
  return (
    <ul className="mono">
      {files.map((f) => (
        <li key={f}>{f}</li>
      ))}
    </ul>
  );
}
