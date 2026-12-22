import { ApiError } from "../api/client";
import type { ChangeStat } from "../api/types";
import { Icon } from "../icons";
import { Button } from "./controls";

type DirtySide = "branch" | "main" | "base";

export type MergeOutcome =
  | { kind: "merged"; via?: string | null; commit?: string | null }
  | { kind: "conflict"; files: string[] }
  | { kind: "dirty"; sides: Array<{ side: DirtySide; files: string[] }> }
  | { kind: "busy"; message: string; sessionId?: string }
  | { kind: "refused"; message: string }
  | { kind: "offline" }
  | { kind: "failed"; message: string };

const SIDE_LABEL: Record<DirtySide, string> = {
  branch: "分支目录",
  main: "你的主目录（当前检出了目标分支）",
  base: "另一个检出了目标分支的目录",
};

/** Whether a branch has anything to merge. */
export function hasChanges(c: ChangeStat | null | undefined): boolean {
  if (!c) return false;
  if (c.added_count != null || c.removed_count != null) return (c.added_count ?? 0) + (c.removed_count ?? 0) > 0;
  return [c.added, c.removed].some((s) => /[1-9]/.test(s ?? ""));
}

/** A merge call's result or refusal as what the owner should know. */
export function mergeOutcome(result: { merged: boolean; conflicts?: string[]; via?: string; commit?: string | null } | null, error?: unknown): MergeOutcome {
  if (result) {
    return result.merged
      ? { kind: "merged", via: result.via, commit: result.commit }
      : { kind: "conflict", files: result.conflicts ?? [] };
  }
  if (!(error instanceof ApiError)) return { kind: "failed", message: "" };
  const detail = error.details[0] ?? {};
  if (error.code === "dirty") {
    const sides = (["branch", "main", "base"] as const)
      .map((side) => ({ side, files: Array.isArray(detail[side]) ? (detail[side] as unknown[]).map(String) : [] }))
      .filter((s) => s.files.length);
    return { kind: "dirty", sides };
  }
  if (error.code === "busy") {
    return { kind: "busy", message: error.message, sessionId: typeof detail.session_id === "string" ? detail.session_id : undefined };
  }
  if (error.code === "merge_refused") return { kind: "refused", message: error.message };
  if (error.code === "machine_offline" || error.status === 503) return { kind: "offline" };
  return { kind: "failed", message: error.message };
}

function Files({ files }: { files: string[] }) {
  return (
    <ul className="mfiles mono">
      {files.map((f) => (
        <li key={f}>{f}</li>
      ))}
    </ul>
  );
}

/** What came of 合并, under the session header. */
export function MergeNotice({
  outcome,
  base,
  onOpenSession,
  onDismiss,
}: {
  outcome: MergeOutcome;
  base: string;
  onOpenSession?: (id: string) => void;
  onDismiss?: () => void;
}) {
  let body: React.ReactNode;
  let tone = "err";
  switch (outcome.kind) {
    case "merged":
      tone = "ok";
      body = (
        <b>
          {outcome.via === "github" ? `已通过 PR 合并到 ${base}` : `已合并到 ${base}`}，分支和工作目录已删除
          {outcome.commit ? <span className="mono d"> {outcome.commit.slice(0, 7)}</span> : null}
        </b>
      );
      break;
    case "conflict":
      body = (
        <>
          <b>有冲突，未合并；分支保持不变</b>
          <Files files={outcome.files} />
          <span className="d">请让 Agent 在此分支上合入 {base} 并解决冲突，然后再合并。</span>
        </>
      );
      break;
    case "dirty":
      body = (
        <>
          <b>有未提交的改动，未合并</b>
          {outcome.sides.map((s) => (
            <div key={s.side}>
              <span className="d">{SIDE_LABEL[s.side]}：</span>
              <Files files={s.files} />
            </div>
          ))}
          <span className="d">请先提交或暂存改动，再合并。</span>
        </>
      );
      break;
    case "busy":
      body = (
        <>
          <b>{outcome.message || "有 Agent 正在此分支运行，请等它完成后再合并"}</b>
          {outcome.sessionId ? (
            <span>
              <Button size="sm" variant="quiet" onClick={() => onOpenSession?.(outcome.sessionId!)}>
                查看
              </Button>
            </span>
          ) : null}
        </>
      );
      break;
    case "refused":
      body = (
        <>
          <b>GitHub 拒绝合并，工作区保持不变</b>
          {outcome.message ? <span className="mono d">{outcome.message}</span> : null}
          <span className="d">未满足分支保护或必需检查，请在 PR 中处理后再合并。</span>
        </>
      );
      break;
    case "offline":
      body = <b>该机器的 Daemon 未连接，连接后再合并</b>;
      break;
    case "failed":
      body = (
        <>
          <b>合并失败</b>
          {outcome.message ? <span className="mono d">{outcome.message}</span> : null}
        </>
      );
      break;
  }
  return (
    <div className={`mergen ${tone}`} role="status">
      <div className="mbody">{body}</div>
      {onDismiss && outcome.kind !== "merged" ? (
        <button type="button" className="gbtn" onClick={onDismiss} aria-label="收起">
          <Icon name="close" />
        </button>
      ) : null}
    </div>
  );
}
