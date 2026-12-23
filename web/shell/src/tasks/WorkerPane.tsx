import { useSession, useSessionPreview } from "../api/queries";
import { Conversation, useStop } from "../conversation/Conversation";
import type { OpenBeside } from "../conversation/Thread";
import { nowText } from "../conversation/workSteps";
import { PaneHead } from "../frame/Page";
import { SessionModel } from "../models/SessionModel";
import { Button } from "../ui/controls";
import { ActorMark } from "../ui/marks";
import { WorkerMark, workerStep } from "./TaskMark";

const STEP_TEXT = { waiting: "等你定", running: "正在做", done: "做完了", failed: "没做成", idle: "停下了" } as const;

/** A Worker's own conversation: watched, corrected and stopped beside the task. */
export function WorkerPane({ sessionId, open, back }: { sessionId: string; open: OpenBeside; back: () => void }) {
  const { data: session, isError } = useSession(sessionId);
  const page = useSessionPreview(sessionId).data;
  const stop = useStop();
  if (!session) {
    return (
      <>
        <PaneHead title={isError ? "找不到了" : ""} back={back} />
        <div className="pb">{isError ? <p className="none">这段对话已经不在了</p> : <span className="spin" />}</div>
      </>
    );
  }
  const step = workerStep(session.status);
  const now = step === "running" ? nowText(session.now) : "";
  return (
    <>
      <PaneHead title={session.title} back={back}>
        {page?.url && page.status === "running" ? (
          <a className="btn sm quiet" href={page.url} target="_blank" rel="noreferrer" title={page.url}>
            看它跑起来的页面
          </a>
        ) : null}
        {session.status === "running" ? (
          <Button kind="quiet" onClick={() => void stop(session)}>
            停下
          </Button>
        ) : null}
      </PaneHead>
      <div className="wtop">
        <ActorMark actor={session.actor} />
        <span className="x el">
          {session.actor.name}，{now || STEP_TEXT[step]}
        </span>
        <WorkerMark status={session.status} />
      </div>
      <Conversation
        key={sessionId}
        sessionId={sessionId}
        open={open}
        beside
        label="直接跟这个 Worker 说"
        model={<SessionModel session={session} />}
        empty={<p className="none">还没开始</p>}
      />
    </>
  );
}
