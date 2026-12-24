import { useEffect } from "react";
import { useSession } from "../api/queries";
import type { Session } from "../api/types";
import { Page, PageWho } from "../frame/Page";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { setupHome } from "../setup/setupHome";
import { SessionModel } from "../models/SessionModel";
import { useOutputBeside } from "../outputs/useOutputBeside";
import { ActorMark } from "../ui/marks";
import { Conversation } from "./Conversation";

/** Where a conversation has its place; null when only its own page shows it. */
function homeOf(session: Session): string | null {
  const subject = setupHome(session.id);
  if (subject) return subject;
  if (session.thing_id === session.id) return path("t", session.id);
  if (session.kind === "worker" && session.root_session_id && session.thing_id === session.root_session_id) {
    return `${path("t", session.root_session_id)}?${new URLSearchParams({ open: `w:${session.id}` })}`;
  }
  if (session.main_chat && session.agent_id) return path("b", session.agent_id);
  if (session.outsider && session.agent_id) return path("b", session.agent_id, "talk", session.id);
  return null;
}

/**
 * Any conversation by its id: links in notifications and chats know only that.
 * Goes on to where it belongs; one that belongs nowhere is shown by itself.
 */
export function SessionPage({ sessionId }: { sessionId: string }) {
  const { pane } = useShell();
  const { data: session, isError } = useSession(sessionId);
  const home = session ? homeOf(session) : null;
  useEffect(() => {
    if (!home) return;
    go(home, { replace: true });
    if (setupHome(sessionId)) pane.set(true);
  }, [home, pane, sessionId]);
  const beside = useOutputBeside();
  if (!session || home) return <Page>{isError ? <p className="none pad">对话不存在</p> : null}</Page>;
  const open = (id: string) => go(path("c", id));
  return (
    <Page head={<PageWho mark={<ActorMark actor={session.actor} />} name={session.title} about={session.actor.name} />} pane={beside.pane} scroll={false}>
      <Conversation sessionId={sessionId} open={{ output: beside.show, worker: open }} label="输入消息" model={<SessionModel session={session} />} />
    </Page>
  );
}
