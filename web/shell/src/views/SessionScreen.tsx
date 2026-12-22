import { useQueries } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { api, must } from "../api/client";
import { qk } from "../api/liveCache";
import { useLiveTopics } from "../api/LiveProvider";
import {
  useAgentThings,
  useLiveTail,
  useMergeBranch,
  useModels,
  useSendMessage,
  useSession,
  useSessionContext,
  useSessionEntries,
  useSessions,
  useStopSession,
  useTree,
  useUpdateAgent,
  useWorkers,
} from "../api/queries";
import { cjkSpace, clock, type Ask, type Session } from "../api/types";
import { SessionView, type MergeControl } from "../components/SessionView";
import { EarlierEntries } from "../components/EarlierEntries";
import { MergeNotice, hasChanges, mergeOutcome, type MergeOutcome } from "../components/MergeNotice";
import type { TimelineCallbacks } from "../components/Timeline";
import { ListRow, SectionHeader } from "../components/Overview";
import { handoffTarget, useAgentLookup, useMachinesInfo, useSessionLookup } from "../app/lookups";
import { useShell } from "../app/shellContext";
import { findWorkspaceRow } from "../app/router";

/** Asks referenced by a session (its own and the ones its entries show). */
export function useAskMap(ids: string[]): Map<string, Ask> {
  return useQueries({
    queries: ids.map((id) => ({
      queryKey: qk.ask(id),
      queryFn: async () => must(await api.GET("/api/asks/{askId}", { params: { path: { askId: id } } })),
    })),
    combine: combineAsks,
  });
}

function combineAsks(results: Array<{ data?: Ask }>): Map<string, Ask> {
  const m = new Map<string, Ask>();
  for (const r of results) if (r.data) m.set(r.data.id, r.data);
  return m;
}

/**
 * A conversation or worker session in a centre pane (main or split): timeline
 * with live updates, asks answered in place, composer.
 */
export function SessionScreen({
  sessionId,
  pane = "main",
  inWorkspace = false,
}: {
  sessionId: string;
  pane?: "main" | "split";
  /** Shown inside its workspace screen, whose header carries the branch and 合并. */
  inWorkspace?: boolean;
}) {
  const shell = useShell();
  useLiveTopics([`session:${sessionId}`]);
  const { data: session, isError } = useSession(sessionId);
  const { data: entries } = useSessionEntries(sessionId);
  const tail = useLiveTail(sessionId);
  const lookup = useSessionLookup();
  const agent = useAgentLookup();
  const machines = useMachinesInfo();
  const models = useModels();
  const send = useSendMessage();
  const stop = useStopSession();
  const updateAgent = useUpdateAgent();
  const { data: tree } = useTree();
  const { data: sessionsData } = useSessions();
  const { data: workersData } = useWorkers();
  const workerPlugin = (id: string) => workersData?.items.find((w) => w.id === id)?.plugin_id ?? id;
  const merge = useMergeBranch();
  const [mergeConfirm, setMergeConfirm] = useState(false);
  const [merged, setMerged] = useState<MergeOutcome | null>(null);

  const askIds = useMemo(() => {
    const ids = new Set<string>(session?.open_asks ?? []);
    for (const e of entries ?? []) if (e.kind === "ask" && e.ask_id) ids.add(e.ask_id);
    return [...ids];
  }, [session?.open_asks, entries]);
  const asksById = useAskMap(askIds);
  // Stable while the shell is: the timeline's items skip re-rendering on it.
  const cb = useMemo<TimelineCallbacks>(
    () => ({
      onAnswer: shell.answer,
      onOpenSession: shell.openSession,
      onSplit: shell.split,
      onAskExtra: (ask, i) => {
        const x = ask.extra_actions?.[i];
        if (x?.open_pane?.session_id) shell.openWorkerPane(x.open_pane.session_id, (x.open_pane.tab as never) ?? "diff");
        else if (x?.open_doc) shell.go(`doc:${x.open_doc.agent_id}:${x.open_doc.file_id}`);
      },
      onDraft: shell.saveAskDraft,
      resolveSession: (id) => handoffTarget(lookup(id)),
    }),
    [shell, lookup],
  );

  if (isError) return <div className="empty">找不到这个对话。</div>;
  if (!session) return <div className="body" />;

  const isWorker = session.kind === "worker" || session.actor.kind === "worker";
  const ag = isWorker ? undefined : agent(session.actor.id);
  const isDm = !!ag && ag.dm_session_id === session.id && !ag.is_owner_assistant;
  const chat = session.place.kind === "chat";
  const draftKey = `s:${session.id}:${pane}`;
  const terminalWorker =
    isWorker && ["done", "failed", "interrupted", "cancelled"].includes(session.status);
  const placeholder = cjkSpace(
    terminalWorker
      ? `让${session.actor.name}在原目录中继续运行…`
      : chat
        ? `给${session.actor.name}发消息（${session.is_group ? "群成员" : session.title}不可见）…`
        : `给${session.actor.name}发消息…`,
  );
  // Worker runs record the model they started with; a null means the engine
  // default (the demo replay), so don't substitute the plugin's configured
  // default here — it is not necessarily what this run used.
  const model = isWorker ? (session.model ?? undefined) : (ag?.model ?? session.model ?? undefined);
  // A worker stops on its question, so what the owner types answers it; an
  // agent's question never stops its conversation, so typing stays a message.
  const openAsk = isWorker
    ? (session.open_asks ?? []).map((id) => asksById.get(id)).find((a) => a && a.state === "open")
    : undefined;

  // Agent conversations: picking a model writes the agent's SOUL.md (the same
  // path as the right-pane picker), so every later turn uses it. A worker's
  // model is fixed when its run starts — mid-session changes cannot apply.
  const choices = models.data?.agent_model_choices ?? [];
  const canPickModel = !isWorker && !!ag && choices.length > 0;
  const pickModel = (el: HTMLElement) => {
    if (!ag) return;
    shell.menu(
      el,
      choices.map((m) => ({
        label: m,
        mono: true,
        checked: m === model,
        onPick: () =>
          updateAgent.mutate(
            { agentId: ag.id, body: { model: m } },
            {
              onSuccess: () => shell.toast(`已改为 ${m}，下次回复起生效`),
              onError: () => shell.toast("修改失败，SOUL.md 格式可能有误"),
            },
          ),
      })),
    );
  };

  // The tree lists a branch until it is merged or deleted; its change count is the live one.
  const treeProject = tree?.projects.find((p) => p.project.id === session.place.project_id);
  const treeBranch =
    session.workspace_gone || !session.place.branch
      ? undefined
      : findWorkspaceRow(treeProject?.branches ?? [], session.place.branch);
  const base = session.base ?? treeBranch?.base ?? treeProject?.project.default_branch ?? "主分支";
  // The server refuses while any worker still runs or waits in the branch.
  const live = (s: Pick<Session, "status">) => s.status === "running" || s.status === "waiting";
  const branchBusy = (sessionsData?.items ?? []).some(
    (s) => s.place.project_id === session.place.project_id && s.place.branch === session.place.branch && live(s),
  );
  const canMerge =
    !inWorkspace &&
    isWorker &&
    !session.own_terminal &&
    !live(session) &&
    !branchBusy &&
    !session.workspace_gone &&
    session.can_merge !== false &&
    !!treeBranch &&
    hasChanges(treeBranch.changes ?? session.changes) &&
    merged?.kind !== "merged";
  const mergeControl: MergeControl | undefined = canMerge
    ? {
        base,
        confirming: mergeConfirm,
        busy: merge.isPending,
        onClick: () => {
          if (!mergeConfirm) {
            setMergeConfirm(true);
            return;
          }
          if (
            !window.confirm(
              `将 ${session.place.branch} 合并到 ${base}？\n\n` +
                "合并成功后会删除此分支及其工作目录；未保存的文件、终端进程和正在运行的开发服务器可能丢失。",
            )
          ) {
            setMergeConfirm(false);
            return;
          }
          setMergeConfirm(false);
          merge.mutate(
            { projectId: session.place.project_id!, branch: session.place.branch!, sessionId: session.id },
            {
              onSuccess: (r) => setMerged(mergeOutcome(r)),
              onError: (e) => setMerged(mergeOutcome(null, e)),
            },
          );
        },
      }
    : undefined;
  const mergeNotice = merged ? (
    <MergeNotice outcome={merged} base={base} onOpenSession={shell.openSession} onDismiss={() => setMerged(null)} />
  ) : undefined;

  const last = entries?.[entries.length - 1];
  // A live tool card already shows the agent at work.
  const working = !isWorker && session.status === "running" && !(last?.kind === "tool" && last.live);
  const scrollKey = `${entries?.length ?? 0}:${last?.text?.length ?? 0}:${last?.tools?.length ?? 0}:${
    tail?.said.length ?? 0
  }:${working}`;

  return (
    <SessionView
      session={session}
      entries={entries ?? []}
      asksById={asksById}
      disclosure={shell.disclosure}
      drafts={shell.drafts}
      draftKey={draftKey}
      placeholder={placeholder}
      machine={isWorker ? machines.machine(session.machine_id) : undefined}
      scrollKey={scrollKey}
      tail={tail}
      working={working}
      lead={
        <>
          {isDm && ag ? <AgentLead agentId={ag.id} /> : mergeNotice}
          <EarlierEntries sessionId={session.id} oldestId={entries?.[0]?.id} />
        </>
      }
      merge={mergeControl}
      inWorkspace={inWorkspace}
      onAgent={() =>
        isWorker
          ? shell.go("plug", new URLSearchParams({ view: "mine", id: workerPlugin(session.actor.id) }))
          : shell.openAgentPane(session.actor.id, "afiles")
      }
      onTrace={() => shell.go(`trace:${session.id}`)}
      onNew={isWorker ? undefined : () => shell.go("new", new URLSearchParams({ who: session.actor.id }))}
      onOpenParent={() => session.parent_session_id && shell.openSession(session.parent_session_id)}
      onStop={
        (session.status === "running" || session.status === "waiting") && !session.own_terminal
          ? () => {
              if (
                session.status === "waiting" &&
                openAsk &&
                !window.confirm("还有未回答的问题。停止会关闭这些问题并结束本次运行，确定吗？")
              ) {
                return;
              }
              stop.mutate(session.id, {
                onSuccess: () => shell.toast("已停止"),
                onError: () => shell.toast("停止失败，请重试"),
              });
            }
          : undefined
      }
      onSend={async (text) => {
        // `shell.answer` already shows the failure toast and rethrows.
        if (openAsk) {
          try {
            await shell.answer(openAsk.id, -1, text);
            return true;
          } catch {
            return false;
          }
        }
        try {
          await send.mutateAsync({ sessionId: session.id, text });
          return true;
        } catch {
          shell.toast("发送失败，草稿已保留");
          return false;
        }
      }}
      cb={cb}
      composerBar={
        isWorker ? (
          <span className="no-m">
            <span className="pick static" title="Agent 的模型在启动时确定，新建对话时可选择">
              {session.actor.name} {model ? <span className="mono">{model}</span> : null}
            </span>
          </span>
        ) : canPickModel ? (
          <span className="no-m">
            <button type="button" className="pick" onClick={(e) => pickModel(e.currentTarget)} title="更换模型">
              <span className="mono">{model ?? "默认"}</span>
            </button>
            <ContextFill sessionId={session.id} status={session.status} />
          </span>
        ) : (
          <span className="no-m">
            <span className="pick static" title="没有其他可选模型，请先在 设置 → 模型 中添加">
              <span className="mono">{model ?? "默认"}</span>
            </span>
            <ContextFill sessionId={session.id} status={session.status} />
          </span>
        )
      }
    />
  );
}

/** How full the last turn's context was; nothing until both the prompt size and the model's window are known. */
function ContextFill({ sessionId, status }: { sessionId: string; status: string }) {
  const { data } = useSessionContext(sessionId, status);
  if (!data?.input_tokens || !data.context_window) return null;
  const pct = Math.min(100, Math.round((data.input_tokens / data.context_window) * 100));
  return (
    <span
      className={`ctxfill${pct >= 80 ? " hi" : ""}`}
      title={`上一轮上下文 ${data.input_tokens.toLocaleString()} / ${data.context_window.toLocaleString()} token（${data.model ?? ""}）`}
    >
      上下文 {pct}%
    </span>
  );
}

/** "当前事项": an agent's open asks and running work, above its direct chat. */
function AgentLead({ agentId }: { agentId: string }) {
  const shell = useShell();
  const { data: things } = useAgentThings(agentId);
  const lookup = useSessionLookup();
  if (!things) return null;
  const data = { asks: things.asks ?? [], running: things.running ?? [] };
  const rows = data.asks.length + data.running.length;
  return (
    <>
      <SectionHeader title="当前事项" count={rows || undefined} />
      {data.asks.map((a) => (
        <ListRow
          key={a.id}
          state="waiting"
          title={a.title ?? a.question}
          who={<span className="dim">{lookup(a.session_id)?.title ?? ""}</span>}
          now="待处理"
          time={clock(a.created_at)}
          onClick={() => shell.openSession(a.session_id)}
        />
      ))}
      {data.running.map((s: Session) => (
        <ListRow
          key={s.id}
          state={s.status}
          title={s.title}
          who={<span className="dim">{s.place.chat_title ?? s.place.branch ?? ""}</span>}
          now={<span className="mono">{s.now ?? s.state_text ?? ""}</span>}
          time={clock(s.started_at ?? s.created_at)}
          onClick={() => shell.openSession(s.id)}
        />
      ))}
    </>
  );
}
