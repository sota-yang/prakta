import type { ComponentProps, ReactNode, Ref } from "react";
import type { LiveTail } from "../api/liveCache";
import type { Ask, Session, SessionEntry } from "../api/types";
import { useDraft, type DraftStore } from "../app/drafts";
import { useScrollPin } from "../hooks/useScrollPin";
import { AskCard } from "./AskCard";
import { Composer, ReadOnlyComposer, type ComposerHandle } from "./Composer";
import { LiveTailRow } from "./LiveTail";
import { Timeline, type DisclosureState, type LatestResult, type TimelineCallbacks } from "./Timeline";

/**
 * One conversation: its header, the timeline, and at the bottom the open
 * question over the composer. Scroll pinning and stable keys live here.
 */
export function SessionView({
  session,
  entries,
  asksById,
  disclosure,
  drafts,
  draftKey,
  cb,
  header,
  lead,
  notice,
  latest,
  commands,
  composerBar,
  composerLeft,
  composerRef,
  placeholder,
  machineName,
  typeAnswers = false,
  onStop,
  onSend,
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
  header?: ReactNode;
  /** Above the first entry, inside the scroll. */
  lead?: ReactNode;
  /** Between the timeline and the composer: what sending will do that is not obvious. */
  notice?: ReactNode;
  latest?: LatestResult;
  commands?: boolean;
  composerBar?: ReactNode;
  composerLeft?: ReactNode;
  composerRef?: Ref<ComposerHandle>;
  placeholder?: string;
  machineName?: string;
  /** What is typed answers the open question. */
  typeAnswers?: boolean;
  onStop?: () => void;
  onSend?: (text: string) => void | boolean | Promise<void | boolean>;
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
  const open = (session.open_asks ?? []).map((id) => asksById.get(id)).filter((a): a is Ask => a?.state === "open");
  const readOnly = session.own_terminal
    ? `正在${machineName ? ` ${machineName} ` : ""}的终端里运行，这里只能看`
    : session.workspace_gone
      ? "工作目录已经删除。这是历史记录，不能接着做"
      : null;

  return (
    <>
      {header}
      <div className="body" data-sk={`s:${session.id}:main`} ref={scrollRef} onScroll={measureScroll}>
        <div className="col timeline">
          {lead}
          <Timeline
            session={session}
            entries={entries}
            asksById={asksById}
            bandCaption={caption}
            disclosure={disclosure}
            cb={cb}
            commands={commands}
            latest={latest}
          />
          <LiveTailRow entries={entries} tail={tail} working={working} />
        </div>
      </div>
      <div className="dock">
        <div className="col">
          {open[0] ? (
            <AskCard
              key={open[0].id}
              ask={open[0]}
              mode="dock"
              waiting={open.length - 1}
              typeBelow={typeAnswers}
              onAnswer={cb?.onAnswer}
              onExtra={cb?.onAskExtra}
              onDraft={cb?.onDraft}
            />
          ) : null}
          {notice}
          {readOnly ? (
            <ReadOnlyComposer>{readOnly}</ReadOnlyComposer>
          ) : (
            <DraftComposer
              drafts={drafts}
              draftKey={draftKey}
              onSend={onSend}
              onStop={onStop}
              placeholder={placeholder}
              left={composerLeft}
              textareaRef={composerRef}
              bar={composerBar}
            />
          )}
        </div>
      </div>
    </>
  );
}

/** The composer bound to one draft of the store. */
export function DraftComposer({
  drafts,
  draftKey,
  ...rest
}: { drafts: DraftStore; draftKey: string } & Omit<ComponentProps<typeof Composer>, "value" | "onChange">) {
  const [value, setValue] = useDraft(drafts, draftKey);
  return <Composer value={value} onChange={setValue} {...rest} />;
}
