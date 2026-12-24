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

const CHECKS = { unknown: "", running: "检查在跑", passed: "检查都过了", failed: "有检查没过" } as const;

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
        合并到 {now?.base} 了，这个分支和它的目录已经删掉
      </p>
    );
  }
  if (status.error instanceof ApiError && status.error.status === 404) return <p className="work">这个分支已经合并或删掉了</p>;
  if (!now || now.main_checkout) return null;
  const pr = now.pr && (now.pr.state === "open" || now.pr.state === "draft") ? now.pr : null;
  const working = commit.isPending || merge.isPending;

  const takeIn = async () => {
    // Someone may have written more since it was last read.
    const dirty = (await status.refetch()).data?.dirty_count ?? 0;
    const sure = await shell.ask({
      title: pr ? `合并 PR #${pr.number}？` : `合并到 ${now.base}？`,
      note: `${dirty ? `还有 ${dirty} 个文件没提交，会先一起提交。` : ""}合并以后，这个分支和它的目录会删掉，目录里没保存的东西和开着的终端也没有了。`,
      confirm: "合并",
    });
    if (!sure) return;
    setOutcome(null);
    try {
      if (dirty) await commit.mutateAsync({ projectId, branch, message: title });
      const result = mergeOutcome(await merge.mutateAsync({ projectId, branch }));
      setOutcome(result);
      if (result.kind === "merged") shell.toast(`合并到 ${now.base} 了`);
    } catch (error) {
      setOutcome(mergeOutcome(null, error));
    }
  };
  const propose = async () => {
    try {
      if (now.dirty_count) await commit.mutateAsync({ projectId, branch, message: title });
      const made = await openPr.mutateAsync({ projectId, branch });
      shell.toast(`开好了 PR #${made.number}`);
    } catch (error) {
      shell.failed(error, "没能开 PR，请重试");
    }
  };
  const erase = async () => {
    const sure = await shell.ask({
      title: `删掉分支 ${now.name}？`,
      note: "这些改动会一起没有，不能找回来。",
      confirm: "删掉",
      danger: true,
    });
    if (!sure) return;
    try {
      await remove.mutateAsync({ projectId, branch });
      shell.toast("删掉了");
    } catch (error) {
      shell.failed(error, "没能删掉，请重试");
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
            看 PR
          </a>
        ) : now.github ? (
          <Button kind="quiet" busy={openPr.isPending} disabled={now.busy} onClick={() => void propose()}>
            开 PR
          </Button>
        ) : null}
        <span className="hint">{now.busy ? "还在改，等它停下来再合并" : pr ? CHECKS[pr.checks] : now.name}</span>
        <span className="sp" />
        <IconButton
          icon="more"
          label="这个分支的更多操作"
          aria-haspopup="menu"
          onClick={(e) =>
            shell.menu(e.currentTarget, [
              { label: "看文件", icon: <Icon name="doc" />, run: () => go(`${path("r", projectId, "files")}?branch=${encodeURIComponent(branch)}`) },
              { label: "打开终端", icon: <Icon name="term" />, run: () => go(`${path("r", projectId, "terminal")}?branch=${encodeURIComponent(branch)}`) },
              "-",
              { label: "不要了，删掉", icon: <Icon name="close" />, bad: true, run: () => void erase() },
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
          <b>和目标分支有冲突，没有合并</b>
          <Files files={outcome.files} />
          <p>在对话里让它先解决冲突，再合并。</p>
        </div>
      );
    case "dirty":
      return (
        <div role="alert">
          <b>有没提交的改动，没有合并</b>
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
          <b>还有人在这个分支上干活，等做完再合并</b>
          {outcome.sessionId ? (
            <button type="button" className="tx" onClick={() => onSession(outcome.sessionId!)}>
              看看是谁
            </button>
          ) : null}
        </div>
      );
    case "refused":
      return (
        <div role="alert">
          <b>GitHub 没让合并，这里什么都没变</b>
          {outcome.message ? <p className="mono">{outcome.message}</p> : null}
        </div>
      );
    case "offline":
      return (
        <div role="alert">
          <b>那台机器没连上，连上后再合并</b>
        </div>
      );
    case "failed":
      return (
        <div role="alert">
          <b>没能合并</b>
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
