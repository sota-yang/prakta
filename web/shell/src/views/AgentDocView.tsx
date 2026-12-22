import { useMemo, useState } from "react";
import {
  useAgentFile,
  useAgentFileCommit,
  useAgentFileHistory,
  useRevertAgentFile,
  useSaveAgentFile,
} from "../api/queries";
import { clock, type AgentFile, type DiffFile, type FileCommit } from "../api/types";
import { ChangeCard } from "../components/AgentFiles";
import { FileEditor } from "../components/FileEditor";
import { Aic } from "../components/Avatar";
import { Button } from "../components/controls";
import { DiffView } from "../components/panes";
import { Icon } from "../icons";
import { useShell } from "../app/shellContext";
import { useAgentLookup, agentRef } from "../app/lookups";

/**
 * Centre tab for one agent file (`#/doc/<agentId>/<fileId...>`): SOUL.md,
 * USER.md, MEMORY.md index, memory entries or an agent-dir path.
 */
export function AgentDocView({ agentId, fileId }: { agentId: string; fileId: string }) {
  const { data: file, isLoading } = useAgentFile(agentId, fileId);
  if (isLoading || !file) return <div className="body" data-sk={`doc:${agentId}:${fileId}`} />;
  return <DocBody key={`${agentId}:${fileId}`} agentId={agentId} routeFileId={fileId} file={file} />;
}

/** What the editor edits: the whole file (a SOUL.md's frontmatter included). */
function editable(file: AgentFile): string {
  return file.content ?? file.body_md ?? "";
}

function DocBody({ agentId, routeFileId, file }: { agentId: string; routeFileId: string; file: AgentFile }) {
  const shell = useShell();
  const agent = useAgentLookup()(agentId);
  // Writes and reads share the route's file id, so a save or a revert
  // replaces the file this view shows (its frontmatter included).
  const save = useSaveAgentFile(agentId, routeFileId);
  const revert = useRevertAgentFile(agentId, routeFileId);
  const [historyOpen, setHistoryOpen] = useState(false);

  const canEdit = !file.read_only && (file.kind === "soul" || file.kind === "user" || file.kind === "other");
  const isUser = file.kind === "user";

  const reviewer = file.reviewer_change;
  const changeCard = reviewer ? (
    <ChangeCard
      title={reviewer.summary}
      line={reviewer.added_line ?? ""}
      onRevert={
        reviewer.commit_id
          ? () =>
              revert.mutate(reviewer.commit_id!, {
                onSuccess: () => shell.toast("已撤销这次修改"),
                onError: () => shell.toast("撤销失败：这次修改和现在的文件冲突"),
              })
          : undefined
      }
    />
  ) : null;

  return (
    <div className="body" data-sk={`doc:${agentId}:${routeFileId}`}>
      <FileEditor
        draftKey={`doc:${agentId}:${routeFileId}`}
        tabKey={`doc:${agentId}:${routeFileId}`}
        path={file.path}
        content={editable(file)}
        readOnly={!canEdit}
        lead={
          isUser ? (
            <span>所有 Bot 共用</span>
          ) : agent ? (
            <>
              <Aic actor={agentRef(agent)} size="sm" />
              <span>{agent.name}</span>
            </>
          ) : null
        }
        actions={
          canEdit ? (
            <Button variant="quiet" onClick={() => setHistoryOpen((v) => !v)} aria-pressed={historyOpen}>
              历史
            </Button>
          ) : null
        }
        notice={
          changeCard || historyOpen ? (
            <>
              {changeCard}
              {historyOpen ? <HistoryPanel agentId={agentId} fileId={routeFileId} /> : null}
            </>
          ) : null
        }
        validate={(text) =>
          file.kind === "soul" && !soulLooksValid(text)
            ? "SOUL.md 格式错误：需要以 --- 开头的头部，并包含合法的 name。文件未修改。"
            : null
        }
        onSave={(text) => save.mutateAsync(text)}
      />
    </div>
  );
}

function HistoryPanel({ agentId, fileId }: { agentId: string; fileId: string }) {
  const shell = useShell();
  const { data } = useAgentFileHistory(agentId, fileId);
  const revert = useRevertAgentFile(agentId, fileId);
  const [openCommit, setOpenCommit] = useState<string | null>(null);
  const items = data?.items ?? [];
  return (
    <div className="dochistp">
      <div className="dh">
        <Icon name="clock" />
        <span>历史版本</span>
        <span className="sp" />
        <span className="d">{items.length} 个版本</span>
      </div>
      {data && items.length === 0 ? <div className="none">暂无历史版本</div> : null}
      {items.map((c) => (
        <div key={c.id} className="hcommit">
          <div
            className="hrow"
            role="button"
            tabIndex={0}
            onClick={() => setOpenCommit((x) => (x === c.id ? null : c.id))}
            onKeyDown={(e) => e.key === "Enter" && setOpenCommit((x) => (x === c.id ? null : c.id))}
          >
            <Aic actor={c.author} size="xs" />
            <span className="hm" title={c.summary ? c.message : undefined}>
              {c.summary ?? c.message}
            </span>
            <span className="sp" />
            <span className="d">{c.author.name}</span>
            <span className="mono d">{c.short_id ?? c.id.slice(0, 7)}</span>
            <span className="d">{formatAt(c.at)}</span>
            <Button
              size="sm"
              onClick={(e) => {
                e.stopPropagation();
                revert.mutate(c.id, {
                  onSuccess: () => shell.toast(`已恢复到 ${c.short_id ?? c.id.slice(0, 7)}`),
                  onError: () => shell.toast("恢复失败：这个版本和现在的文件冲突"),
                });
              }}
            >
              恢复
            </Button>
          </div>
          {openCommit === c.id ? <CommitDiff agentId={agentId} fileId={fileId} commit={c} /> : null}
        </div>
      ))}
    </div>
  );
}

/** The change a commit made to the file, fetched when its row opens. */
function CommitDiff({ agentId, fileId, commit }: { agentId: string; fileId: string; commit: FileCommit }) {
  const { data, isLoading, isError } = useAgentFileCommit(agentId, fileId, commit.id);
  const files = useMemo<DiffFile[]>(() => {
    const diff = data?.diff ?? "";
    const lines = diff.split("\n");
    const start = lines.findIndex((l) => l.startsWith("@@"));
    if (start < 0) return [];
    const hunks = lines
      .slice(start)
      .filter((l) => l !== "" && !l.startsWith("\\"))
      .map((text) => ({
        type: text.startsWith("@@") ? ("hunk" as const) : text.startsWith("+") ? ("add" as const) : text.startsWith("-") ? ("remove" as const) : ("context" as const),
        text,
      }));
    return [
      {
        path: commit.files?.[0] ?? "",
        added: hunks.filter((h) => h.type === "add").length,
        removed: hunks.filter((h) => h.type === "remove").length,
        hunks,
      },
    ];
  }, [data?.diff, commit.files]);
  if (isLoading) return <div className="hdiff none">正在加载…</div>;
  if (isError) return <div className="hdiff none">加载失败，请重试</div>;
  if (!files.length) return <div className="hdiff none">这个版本没有修改此文件</div>;
  return (
    <div className="hdiff">
      <DiffView files={files} />
    </div>
  );
}

function formatAt(at: string): string {
  const m = /T(\d{2}:\d{2})/.exec(at);
  const d = /^(\d{4})-(\d{2})-(\d{2})/.exec(at);
  return d ? `${Number(d[2])}-${Number(d[3])} ${m?.[1] ?? ""}` : clock(at);
}

/**
 * Client-side mirror of the server's SOUL parse gate (Decision 9): a save
 * that would make the agent unusable is rejected before the request too.
 */
export function soulLooksValid(content: string): boolean {
  const m = /^---[ \t]*\r?\n([\s\S]*?)\r?\n---/.exec(content);
  if (!m) return false;
  return /^name:\s*\S/m.test(m[1]!) && !/^name:\s*\S*:\S*/m.test(m[1]!);
}
