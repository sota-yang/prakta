import { useEffect, useMemo } from "react";
import { useClearMissed, useCorrectAnswer, usePostToChat } from "../api/chats";
import { useSessionViews } from "../api/plugins";
import { useSendMessage, useSession, useSessionEntries } from "../api/queries";
import type { ChatsOverview } from "../api/types";
import { Conversation } from "../conversation/Conversation";
import { Composer } from "../conversation/Composer";
import { useDraft } from "../conversation/drafts";
import { go, path } from "../frame/route";
import { PaneHead } from "../frame/Page";
import { useShell } from "../frame/shell";
import { useShownViews } from "../plugins/useShownViews";
import { Widget } from "../plugins/Widget";
import { Button, Segmented } from "../ui/controls";

type As = "bot" | "me";

const talkingAs = (sessionId: string) => `talk-to:${sessionId}`;

/** Whoever comes to a conversation with nothing typed in it talks to the Bot first. */
export function useTalkAnew(sessionId: string | undefined) {
  const { drafts } = useShell();
  useEffect(() => {
    if (sessionId && !drafts.get(`talk:${sessionId}`).trim()) drafts.delete(talkingAs(sessionId));
  }, [drafts, sessionId]);
}

/**
 * A conversation of a Bot with someone else. What the owner writes goes to
 * the Bot, which answers in its own words, or straight into the chat.
 */
export function TalkPane({
  sessionId,
  missed,
  onOutput,
  back,
}: {
  sessionId: string;
  missed?: ChatsOverview["look"][number];
  onOutput: (outputId: string) => void;
  back: () => void;
}) {
  const shell = useShell();
  const { data: session, isError } = useSession(sessionId);
  const entries = useSessionEntries(sessionId).data;
  const offered = useSessionViews(sessionId).data?.items;
  const shown = useShownViews().shown;
  // Beside the draft: words for the other side must not go to the Bot.
  const [kept, setAs] = useDraft(shell.drafts, talkingAs(sessionId));
  const as: As = kept === "me" ? "me" : "bot";
  const tell = useSendMessage().mutateAsync;
  const post = usePostToChat().mutateAsync;
  const clear = useClearMissed();
  const correct = useCorrectAnswer();

  // The Bot's last answer, and what it answered.
  const answer = useMemo(() => {
    const said = (entries ?? []).filter((e) => e.kind === "message" && !e.side_talk);
    const at = said.findLastIndex((e) => e.speaker.kind === "agent");
    if (at < 0) return null;
    return { wrong: said[at]!.text ?? "", question: said.slice(0, at).findLast((e) => e.speaker.kind === "person")?.text ?? "" };
  }, [entries]);

  const fix = async () => {
    if (!answer) return;
    await shell.ask({
      title: "应该怎么答",
      note: "它会记住，以后碰到这个问题就这样答。",
      fields: [
        { key: "right", title: "正确的说法", type: "text", required: true },
        { key: "send", title: "现在就给对方发一条更正", type: "boolean", default: true },
      ],
      confirm: "告诉它",
      submit: async ({ right, send }) => {
        await correct.mutateAsync({
          sessionId,
          right: String(right).trim(),
          send: !!send,
          ...(answer.question ? { question: answer.question } : {}),
          ...(answer.wrong ? { wrong: answer.wrong } : {}),
        });
        shell.toast(send ? "记住了，更正也发出去了" : "记住了");
        // It is corrected already: a mark that stays can be taken off by hand.
        if (missed) await clear.mutateAsync(missed.id).catch(() => {});
      },
    });
  };

  if (!session) {
    return (
      <>
        <PaneHead title={isError ? "找不到了" : ""} back={back} />
        <div className="pb">{isError ? <p className="none">这段对话已经不在了</p> : <span className="spin" />}</div>
      </>
    );
  }
  const sides = (offered ?? []).filter((v) => shown(v.id, "side"));
  return (
    <>
      <PaneHead title={session.title} back={back} />
      <Conversation
        sessionId={sessionId}
        open={{ output: onOutput, worker: (id) => go(path("c", id)) }}
        beside
        label=""
        top={
          <>
            {sides.map((v) => (
              <Widget key={v.id} view={v} place="side" sessionId={sessionId} />
            ))}
            {missed ? (
              <p className="oddn">
                <span className="dot odd" />
                <span className="x">可能没答好{missed.why ? `：${missed.why}` : ""}</span>
                <Button
                  kind="quiet"
                  busy={clear.isPending}
                  onClick={() => void clear.mutateAsync(missed.id).catch((error: unknown) => shell.failed(error))}
                >
                  没事，答得对
                </Button>
              </p>
            ) : null}
          </>
        }
        foot={
          <>
            <div className="as">
              <Segmented<As>
                label="这句话给谁"
                options={[
                  ["bot", "告诉 Bot 怎么回"],
                  ["me", "我自己回"],
                ]}
                value={as}
                onChange={setAs}
              />
              {answer && session.status !== "running" ? (
                <Button kind="quiet" onClick={() => void fix()}>
                  上一句答得不对
                </Button>
              ) : null}
            </div>
            <Composer
              draft={`talk:${sessionId}`}
              label={as === "me" ? "对方会看到这句话" : session.is_group ? "比如：跟他说明天上午给答复" : "比如：可以提前重置，这次例外"}
              onSend={(text) => (as === "me" ? post({ sessionId, text }) : tell({ sessionId, text }))}
            />
          </>
        }
      />
    </>
  );
}
