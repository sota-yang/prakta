import { useSessions } from "../api/queries";
import { cjkSpace, type SessionEntry } from "../api/types";
import { Icon } from "../icons";
import { ActorMark } from "../ui/marks";
import { clock } from "../ui/when";
import { splitChanges } from "./changeNotes";

/** How a Worker's report opens: who it was, then how it ended. */
const HEAD = /^.*?）(.+?)。?$/;

/** Work handed to another Bot or Worker, or handed back, in one line that opens its conversation. */
export function Handover({ entry: e, onOpen }: { entry: SessionEntry; onOpen: (sessionId: string) => void }) {
  const h = e.handoff ?? {};
  const other = h.direction === "send" ? h.to_session_id : h.direction === "inbox" ? h.from_session_id : h.child_session_id;
  const session = useSessions().data?.items.find((s) => s.id === other);
  const name = session?.actor.name ?? h.child_worker ?? h.to_agent_id ?? h.from_agent_id ?? "其他对话";
  const [first = "", second] = splitChanges(e.text ?? "").text.split("\n").filter((l) => l.trim());
  const how = [first.match(HEAD)?.[1] ?? first.replace(/。$/, ""), session?.status === "failed" ? second : ""].filter(Boolean).join("：");
  const line = {
    spawn: `派 ${cjkSpace(name)}：${session?.title ?? first}`,
    child_ended: session ? `${session.title}：${how}` : first.replace(/。$/, ""),
    send: `${cjkSpace(`发送给${name}`)}：${first}`,
    inbox: `${cjkSpace(`${name}回复`)}：${first}`,
  }[h.direction ?? "send"];
  return (
    <button type="button" className="work" disabled={!other} title={clock(e.at)} onClick={() => onOpen(other!)}>
      {session ? <ActorMark actor={session.actor} /> : <Icon name="tick" />}
      <span className="el">{line}</span>
    </button>
  );
}
