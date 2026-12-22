import { Icon, type IconName } from "../icons";
import type { LiveTail } from "../api/liveCache";
import { cjkSpace, type Ask, type Session, type SessionEntry } from "../api/types";
import { Aic } from "./Avatar";
import { Composer, ReadOnlyComposer } from "./Composer";
import { useDraft, type DraftStore } from "../app/drafts";
import { LiveTailRow } from "./LiveTail";
import { Timeline, type DisclosureState, type TimelineCallbacks } from "./Timeline";
import { useScrollPin } from "../hooks/useScrollPin";

export interface MergeControl {
  base: string;
  /** The first click asks for a second one. */
  confirming: boolean;
  busy: boolean;
  onClick: () => void;
}

/** Conversation header (`.chead`), one of the prototype's three shapes. */
export function ConversationHeader({
  session: s,
  machineName,
  onAgent,
  onTrace,
  onNew,
  onOpenParent,
  onStop,
  merge,
  inWorkspace,
}: {
  session: Session;
  /** Shown as a tag when the session runs on a machine other than the main one. */
  machineName?: string;
  onAgent?: () => void;
  onTrace?: () => void;
  /** 新建对话 with the same Bot. */
  onNew?: () => void;
  onOpenParent?: () => void;
  onStop?: () => void;
  /** 合并: shown while the branch has changes to merge and no worker runs in it. */
  merge?: MergeControl;
  /** Inside a workspace screen, whose own header already names the project and branch. */
  inWorkspace?: boolean;
}) {
  const actor = s.actor;
  const isWorker = actor.kind === "worker";
  const agentButton = (
    <button type="button" className="agl" onClick={onAgent} title={isWorker ? "Agent 设置" : "查看文件"}>
      <Aic actor={actor} size="sm" />
      {actor.name}
    </button>
  );

  const branch = s.place.branch ? (
    <>
      {inWorkspace ? null : (
        <span className="at mono">
          <Icon name="branch" />
          {s.place.project_id} / {s.place.branch}
        </span>
      )}
      {machineName ? <span className="mtag">{machineName}</span> : null}
    </>
  ) : null;

  let body: React.ReactNode;
  if (s.own_terminal) {
    body = (
      <>
        <span className="who">{agentButton}</span>
        {branch}
        <span className="at started">
          <Icon name="term" />
          由你在终端中启动
        </span>
      </>
    );
  } else if (s.kind === "conversation" && s.place.kind === "chat") {
    body = (
      <>
        <span className="who">
          <Icon name={(s.place.icon ?? s.place.channel ?? s.channel ?? "web") as IconName} />
          {s.title}
        </span>
        <span className="at">由</span>
        {agentButton}
        <span className="at">回复</span>
      </>
    );
  } else {
    const startedBy = s.started_by;
    body = (
      <>
        <span className="who">{agentButton}</span>
        {branch}
        {s.trigger ? (
          <span className="at">
            <Icon name="clock" />
            {s.trigger}
          </span>
        ) : null}
        {s.parent_session_id && startedBy ? (
          <button type="button" className="at lk2 started" onClick={onOpenParent}>
            由{startedBy.name}{isWorker ? "启动" : "委派"}
          </button>
        ) : isWorker ? (
          <span className="at started">由你启动</span>
        ) : null}
      </>
    );
  }

  return (
    <div className="chead">
      {body}
      <span className="sp" />
      {merge ? (
        <button
          type="button"
          className={`gbtn mergeb${merge.confirming ? " on" : ""}`}
          onClick={merge.onClick}
          disabled={merge.busy}
          title={`合并到 ${merge.base}，完成后删除分支和工作目录`}
        >
          <Icon name="branch" />
          {merge.busy ? "合并中…" : merge.confirming ? `确认合并到 ${merge.base}` : "合并"}
        </button>
      ) : null}
      {onStop ? (
        <button type="button" className="gbtn" onClick={onStop} title="停止运行">
          <Icon name="close" />
          停止
        </button>
      ) : null}
      {onNew ? (
        <button type="button" className="gbtn" onClick={onNew}>
          <Icon name="edit" />
          新建对话
        </button>
      ) : null}
      <button type="button" className="gbtn" onClick={onTrace}>
        <Icon name="trace" />
        过程
      </button>
    </div>
  );
}

/**
 * Full session view: sticky header, optional "当前事项" lead, timeline and
 * composer. Scroll pinning + stable keys live here.
 */
export function SessionView({
  session,
  entries,
  asksById,
  disclosure,
  drafts,
  draftKey,
  cb,
  composerBar,
  composerLeft,
  placeholder,
  machine,
  onAgent,
  onTrace,
  onNew,
  onOpenParent,
  onStop,
  merge,
  inWorkspace,
  onSend,
  lead,
  scrollKey,
  tail,
  working = false,
}: {
  session: Session;
  entries: SessionEntry[];
  asksById: Map<string, Ask>;
  disclosure?: DisclosureState;
  /** Where the composer keeps its draft; typing re-renders only the composer. */
  drafts: DraftStore;
  draftKey: string;
  cb?: TimelineCallbacks;
  composerBar?: React.ReactNode;
  composerLeft?: React.ReactNode;
  placeholder?: string;
  machine?: { name: string; isMain: boolean };
  onAgent?: () => void;
  onTrace?: () => void;
  onNew?: () => void;
  onOpenParent?: () => void;
  onStop?: () => void;
  merge?: MergeControl;
  /** The workspace header names the project/branch and owns 合并. */
  inWorkspace?: boolean;
  onSend?: (text: string) => void;
  lead?: React.ReactNode;
  /** Changes whenever content grows (entries, streamed text) to keep the pin. */
  scrollKey?: string;
  /** The reply streaming in, shown after the timeline. */
  tail?: LiveTail;
  /** The agent is in a turn: a "思考中…" row shows until something streams. */
  working?: boolean;
}) {
  const chat = session.place.kind === "chat";
  const caption = chat ? `${session.is_group ? "群成员" : session.title}不可见` : undefined;
  const { ref: scrollRef, measure: measureScroll } = useScrollPin({
    deps: [session.id, scrollKey],
  });

  return (
    <>
      <div className="body" data-sk={`s:${session.id}:main`} ref={scrollRef} onScroll={measureScroll}>
        <div className="col">
          <ConversationHeader
            session={session}
            machineName={machine && !machine.isMain ? machine.name : undefined}
            onAgent={onAgent}
            onTrace={onTrace}
            onNew={onNew}
            onOpenParent={onOpenParent}
            onStop={onStop}
            merge={inWorkspace ? undefined : merge}
            inWorkspace={inWorkspace}
          />
          {lead}
          <Timeline
            session={session}
            entries={entries}
            asksById={asksById}
            bandCaption={caption}
            disclosure={disclosure}
            cb={cb}
          />
          <LiveTailRow actor={session.actor} entries={entries} tail={tail} working={working} />
        </div>
      </div>
      {session.own_terminal ? (
        <ReadOnlyComposer className="chat-comp">
          正在 {machine?.name ?? ""} 的终端中运行，此处只读
        </ReadOnlyComposer>
      ) : session.workspace_gone ? (
        <ReadOnlyComposer className="chat-comp">
          工作区已删除；这是历史记录，无法在原目录中继续运行或合并
        </ReadOnlyComposer>
      ) : (
        <DraftComposer
          className="chat-comp"
          drafts={drafts}
          draftKey={draftKey}
          onSend={onSend}
          placeholder={
            placeholder ??
            (session.kind === "worker" &&
            ["done", "failed", "interrupted", "cancelled"].includes(session.status)
              ? cjkSpace(`让${session.actor.name}在原目录中继续运行…`)
              : cjkSpace(`给${session.actor.name}发消息…`))
          }
          left={
            composerLeft ??
            (session.place.branch && !inWorkspace ? (
              <span className="pick mono">
                <Icon name="branch" />
                {session.place.branch}
              </span>
            ) : undefined)
          }
          bar={composerBar}
        />
      )}
    </>
  );
}

/** The composer bound to one draft of the store. */
function DraftComposer({
  drafts,
  draftKey,
  ...rest
}: { drafts: DraftStore; draftKey: string } & Omit<React.ComponentProps<typeof Composer>, "value" | "onChange">) {
  const [value, setValue] = useDraft(drafts, draftKey);
  return <Composer value={value} onChange={setValue} {...rest} />;
}
