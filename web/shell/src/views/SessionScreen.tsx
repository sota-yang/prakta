import { useQueries } from "@tanstack/react-query";
import { useMemo, useRef, useState } from "react";
import { api, must } from "../api/client";
import { qk } from "../api/liveCache";
import { useLiveTopics } from "../api/LiveProvider";
import {
  useAgentThings,
  useBranchDiff,
  useLiveTail,
  useMergeBranch,
  useSendMessage,
  useSession,
  useSessionContext,
  useSessionEntries,
  useSessionPreview,
  useSessions,
  useTree,
  useWorkers,
} from "../api/queries";
import { channelName, cjkSpace, type Ask, type Session, type SessionEntry } from "../api/types";
import { baseLabel, handoffTarget, useAgentLookup, useMachinesInfo, useSessionLookup } from "../app/lookups";
import { findWorkspaceRow, workspaceKey } from "../app/router";
import { useShell } from "../app/shellContext";
import { canStop, useStopRun } from "../app/useStopRun";
import { changeNotes, splitChanges } from "../components/changeNotes";
import type { ComposerHandle } from "../components/Composer";
import { ComposerAdds } from "../components/ComposerAdds";
import { Button } from "../components/controls";
import { ActorButton, ChangesButton, ConversationHeader } from "../components/ConversationHeader";
import { EarlierEntries } from "../components/EarlierEntries";
import type { MenuItem } from "../components/Menu";
import { MergeNotice, hasChanges, mergeOutcome, type MergeOutcome } from "../components/MergeNotice";
import { RunRow } from "../components/RunRow";
import { SessionView } from "../components/SessionView";
import type { LatestResult, TimelineCallbacks } from "../components/Timeline";
import { editedFiles } from "../components/workSteps";
import { Icon } from "../icons";
import { useConversationModel } from "./conversationModel";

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

const isLive = (s: Pick<Session, "status">) => s.status === "running" || s.status === "waiting";

/**
 * A conversation in a centre pane (main or split): timeline with live
 * updates, the open question and the composer. A split has its own title bar;
 * a workspace brings its own header.
 */
export function SessionScreen({
  sessionId,
  pane = "main",
  inWorkspace = false,
}: {
  sessionId: string;
  pane?: "main" | "split";
  /** Shown under its workspace's header, which carries the branch and 合并. */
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
  const send = useSendMessage();
  const stop = useStopRun();
  const composer = useRef<ComposerHandle>(null);

  const isWorker = !!session && (session.kind === "worker" || session.actor.kind === "worker");
  const ag = session && !isWorker ? agent(session.actor.id) : undefined;
  const { data: tree } = useTree();
  // The tree lists a branch until it is merged or deleted; its change count is the live one.
  const project = tree?.projects.find((p) => p.project.id === session?.place.project_id);
  const row =
    session?.place.branch && !session.workspace_gone
      ? findWorkspaceRow(project?.branches ?? [], session.place.branch)
      : undefined;
  const changes = row?.changes ?? session?.changes;
  const { data: preview } = useSessionPreview(isWorker ? sessionId : null);
  const latest = useLatestResult(session, entries, changes);
  const model = useConversationModel({
    session,
    agent: ag,
    workspace: row ? { branch: row.name, mainCheckout: !!row.main_checkout } : undefined,
    onStarted: (s) =>
      inWorkspace && row
        ? shell.go(workspaceKey(s.place.project_id ?? "", row.name), new URLSearchParams({ session: s.id }))
        : shell.openSession(s.id),
  });
  const merge = useMergeControl(session, {
    base: baseLabel(session?.base ?? row?.base ?? project?.project.default_branch ?? "", project?.project, shell.pro),
    offered: isWorker && !inWorkspace && !!row && hasChanges(changes),
  });

  const askIds = useMemo(() => {
    const ids = new Set<string>(session?.open_asks ?? []);
    for (const e of entries ?? []) if (e.kind === "ask" && e.ask_id) ids.add(e.ask_id);
    return [...ids];
  }, [session?.open_asks, entries]);
  const asksById = useAskMap(askIds);
  const hasPreview = !!preview?.url;
  // Stable while the shell is: the timeline's items skip re-rendering on it.
  const cb = useMemo<TimelineCallbacks>(
    () => ({
      onAnswer: shell.answer,
      onOpenSession: shell.openSession,
      onSplit: shell.split,
      onAskExtra: (ask, i) => {
        const x = ask.extra_actions?.[i];
        if (x?.open_pane?.session_id) shell.openWorkerPane(x.open_pane.session_id, x.open_pane.tab ?? undefined);
        else if (x?.open_doc) shell.go(`doc:${x.open_doc.agent_id}:${x.open_doc.file_id}`);
      },
      onDraft: shell.saveAskDraft,
      onOpenChanges: isWorker ? (path) => shell.openWorkerPane(sessionId, "changes", path) : undefined,
      onOpenPreview: hasPreview ? () => shell.openWorkerPane(sessionId, "browser") : undefined,
      resolveSession: (id) => handoffTarget(lookup(id)),
    }),
    [shell, lookup, isWorker, sessionId, hasPreview],
  );

  if (isError) return <div className="body empty">找不到这个对话。</div>;
  if (!session) return <div className="body" />;

  const draftKey = `s:${session.id}:${pane}`;
  const machine = isWorker ? machines.machine(session.machine_id) : undefined;
  // A worker stops on its question, so what the owner types answers it; an
  // agent's question never stops its conversation, so typing stays a message.
  const openAsk = isWorker
    ? (session.open_asks ?? []).map((id) => asksById.get(id)).find((a) => a?.state === "open")
    : undefined;
  const name = session.actor.name;
  const placeholder = openAsk
    ? "直接说你的决定，也可以补充想法"
    : session.status === "running"
      ? "补充要求，会马上告诉它"
      : session.place.kind === "chat"
        ? `给「${name}」发消息，${session.is_group ? "群成员" : session.title}看不到`
        : isWorker
          ? cjkSpace(`给${name}发消息`)
          : `给「${name}」发消息`;

  const last = entries?.[entries.length - 1];
  // A live tool card already shows the agent at work.
  const working = !isWorker && session.status === "running" && !(last?.kind === "tool" && last.live);
  const scrollKey = `${entries?.length ?? 0}:${last?.text?.length ?? 0}:${last?.tools?.length ?? 0}:${
    tail?.said.length ?? 0
  }:${working}`;

  const stopRun = canStop(session) ? () => stop(session) : undefined;

  return (
    <SessionView
      session={session}
      entries={entries ?? []}
      asksById={asksById}
      disclosure={shell.disclosure}
      drafts={shell.drafts}
      draftKey={draftKey}
      cb={cb}
      commands={shell.pro}
      header={
        inWorkspace ? null : (
          <SessionHeader
            session={session}
            split={pane === "split"}
            onStop={stopRun}
            machineName={machine && !machine.isMain ? machine.name : undefined}
          >
            {isWorker ? <ChangesButton changes={changes} onClick={() => shell.openWorkerPane(session.id, "changes")} /> : null}
            {merge.button}
          </SessionHeader>
        )
      }
      lead={
        <>
          {ag && ag.dm_session_id === session.id && !ag.is_owner_assistant ? <AgentThings agentId={ag.id} /> : null}
          <EarlierEntries sessionId={session.id} oldestId={entries?.[0]?.id} />
        </>
      }
      notice={
        <>
          {merge.notice}
          {model.notice}
        </>
      }
      latest={latest}
      placeholder={placeholder}
      machineName={machine?.name}
      typeAnswers={!!openAsk}
      scrollKey={scrollKey}
      tail={tail}
      working={working}
      onStop={session.status === "running" ? stopRun : undefined}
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
        if (model.start) return model.start(text);
        try {
          await send.mutateAsync({ sessionId: session.id, text });
          return true;
        } catch {
          shell.toast("发送失败，草稿已保留");
          return false;
        }
      }}
      composerRef={composer}
      composerLeft={
        <ComposerAdds
          files={row && project ? { projectId: project.project.id, branch: row.name } : null}
          agentId={ag?.id}
          onInsert={(text) => {
            const draft = shell.drafts.get(draftKey);
            shell.drafts.set(draftKey, draft && !/\s$/.test(draft) ? `${draft} ${text}` : `${draft}${text}`);
            requestAnimationFrame(() => composer.current?.focus());
          }}
        />
      }
      composerBar={
        <>
          {shell.pro && !isWorker ? <ContextFill sessionId={session.id} status={session.status} /> : null}
          {model.button}
        </>
      }
    />
  );
}

/**
 * The files the last turn changed, for a coding agent that finished without
 * listing them itself.
 */
function useLatestResult(
  session: Session | undefined,
  entries: SessionEntry[] | undefined,
  changes: Session["changes"],
): LatestResult | undefined {
  const since = (entries ?? []).findLastIndex((e) => e.kind === "message" && e.speaker.kind === "owner");
  const turn = (entries ?? []).slice(since + 1);
  const wanted =
    session?.status === "done" &&
    !session.workspace_gone &&
    !!session.place.branch &&
    editedFiles(turn) &&
    !turn.some((e) => e.kind === "message" && splitChanges(e.text ?? "").notes.length);
  const { data } = useBranchDiff(wanted ? session.place.project_id : null, session?.place.branch);
  if (!wanted || !data?.files?.length) return undefined;
  const why = changeNotes(entries ?? []);
  const total = { added: `+${data.added ?? 0}`, removed: `−${data.removed ?? 0}` };
  return { changes: changes ?? total, notes: data.files.map((f) => ({ path: f.path, why: why.get(f.path) ?? "" })) };
}

/** Title, who does it and where, and what can be done with the conversation. */
function SessionHeader({
  session: s,
  split,
  machineName,
  onStop,
  children,
}: {
  session: Session;
  split: boolean;
  /** Set when it runs on a machine other than the main one. */
  machineName?: string;
  onStop?: () => void;
  children?: React.ReactNode;
}) {
  const shell = useShell();
  const { data: workers } = useWorkers();
  const isWorker = s.kind === "worker" || s.actor.kind === "worker";
  const plugin = workers?.items.find((w) => w.id === s.actor.id)?.plugin_id ?? s.actor.id;
  const openActor = () => {
    if (isWorker) shell.go("plug", new URLSearchParams({ id: plugin }));
    else if (shell.pro) shell.openAgentPane(s.actor.id, "afiles");
    else shell.go("bots");
  };
  const { project_id: projectId, branch } = s.place;
  const channel = s.place.kind === "chat" ? channelName(s.place.channel ?? s.channel) : undefined;
  const more = (anchor: HTMLElement) => {
    const items: MenuItem[] = [];
    if (onStop) items.push({ icon: <Icon name="stop" />, label: "停止", onPick: onStop });
    if (!isWorker) {
      items.push(
        {
          icon: <Icon name="edit" />,
          label: `和「${s.actor.name}」新建对话`,
          onPick: () => shell.go("home", new URLSearchParams({ who: s.actor.id })),
        },
        { icon: <Icon name="sliders" />, label: "编辑这个助手", onPick: () => shell.go(`editbot:${s.actor.id}`) },
      );
    } else {
      items.push({ icon: <Icon name="sliders" />, label: `${s.actor.name} 的设置`, onPick: openActor });
    }
    if (shell.pro) items.push({ icon: <Icon name="trace" />, label: "查看完整过程", onPick: () => shell.go(`trace:${s.id}`) });
    shell.menu(anchor, items);
  };
  return (
    <ConversationHeader
      pane={!split}
      onMore={more}
      title={split ? undefined : <h1 className="el">{s.title}</h1>}
      about={
        <>
          {/* An assistant's main conversation is already titled with its name. */}
          {split || s.title !== s.actor.name ? <ActorButton actor={s.actor} onClick={openActor} /> : <span>主对话</span>}
          {channel ? <span>{channel}</span> : null}
          {projectId ? (
            shell.pro && branch ? (
              <span className="mono el">
                {projectId} / {branch}
              </span>
            ) : (
              <span className="el">{projectId}</span>
            )
          ) : null}
          {machineName ? <span>{machineName}</span> : null}
          {s.own_terminal ? <span>你在终端里启动的</span> : null}
          {s.trigger ? <span>{s.trigger}</span> : null}
          {s.parent_session_id && s.started_by && s.started_by.kind !== "owner" ? (
            <button type="button" className="lk2" onClick={() => shell.openSession(s.parent_session_id!)}>
              由「{s.started_by.name}」交办
            </button>
          ) : null}
        </>
      }
    >
      {children}
    </ConversationHeader>
  );
}

/** 合并 of a finished run's branch, and what came of it. */
function useMergeControl(session: Session | undefined, { base, offered }: { base: string; offered: boolean }) {
  const shell = useShell();
  const { data: sessions } = useSessions();
  const merge = useMergeBranch();
  const [outcome, setOutcome] = useState<MergeOutcome | null>(null);
  const notice = outcome ? (
    <MergeNotice outcome={outcome} base={base} onOpenSession={shell.openSession} onDismiss={() => setOutcome(null)} />
  ) : null;
  const { project_id: projectId, branch } = session?.place ?? {};
  // The server refuses while any worker still runs or waits in the branch.
  const busy = (sessions?.items ?? []).some((s) => s.place.project_id === projectId && s.place.branch === branch && isLive(s));
  if (
    !session ||
    !projectId ||
    !branch ||
    !offered ||
    busy ||
    isLive(session) ||
    session.own_terminal ||
    session.can_merge === false ||
    outcome?.kind === "merged"
  ) {
    return { button: null, notice };
  }
  const run = () => {
    const question =
      `把这些改动合并到${base}？\n\n` +
      `合并成功后会删除${shell.pro ? `分支 ${branch} ` : "这个分支"}和它的工作目录；没保存的文件、终端和正在运行的开发服务器可能丢失。`;
    if (!window.confirm(question)) return;
    merge.mutate(
      { projectId, branch, sessionId: session.id },
      {
        onSuccess: (r) => setOutcome(mergeOutcome(r)),
        onError: (e) => setOutcome(mergeOutcome(null, e)),
      },
    );
  };
  return {
    notice,
    button: (
      <Button size="sm" title={`合并到${base}，完成后删除分支和工作目录`} disabled={merge.isPending} onClick={run}>
        {merge.isPending ? "合并中…" : "合并改动"}
      </Button>
    ),
  };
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

/** An assistant's open questions and running work, above its main conversation. */
function AgentThings({ agentId }: { agentId: string }) {
  const shell = useShell();
  const { data: things } = useAgentThings(agentId);
  const asks = things?.asks ?? [];
  const running = things?.running ?? [];
  if (!asks.length && !running.length) return null;
  return (
    <section aria-label="它手上的事">
      <h2 className="leadhead">它手上的事</h2>
      <div className="runs">
        {asks.map((a) => (
          <RunRow key={a.id} state="waiting" title={a.title ?? a.question} now="等你决定" onClick={() => shell.openSession(a.session_id)} />
        ))}
        {running.map((s) => (
          <RunRow
            key={s.id}
            state={s.status}
            actor={s.actor}
            title={s.title}
            now={s.state_text ?? ""}
            onClick={() => shell.openSession(s.id)}
          />
        ))}
      </div>
    </section>
  );
}
