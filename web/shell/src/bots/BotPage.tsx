import { useAgents } from "../api/queries";
import { Page } from "../frame/Page";
import { BotAuto } from "./BotAuto";
import { BotChat } from "./BotChat";
import { BotHistory } from "./BotHistory";
import { BotMemory } from "./BotMemory";
import { BotSoul } from "./BotSoul";
import { BotTalk } from "./BotTalk";
import { BotTools } from "./BotTools";

/** One Bot; `tab` and `item` as the address names them. */
export function BotPage({ botId, tab = "chat", item }: { botId: string; tab?: string; item?: string }) {
  const { data } = useAgents();
  const bot = data?.items.find((b) => b.id === botId);
  if (!bot) return <Page>{data ? <p className="none pad">找不到这个 Bot，可能已经删掉了</p> : null}</Page>;
  switch (tab) {
    case "soul":
      return <BotSoul bot={bot} beside={item} />;
    case "memory":
      return <BotMemory bot={bot} file={item} />;
    case "tools":
      return <BotTools bot={bot} skillId={item} />;
    case "talk":
      return <BotTalk bot={bot} sessionId={item} />;
    case "auto":
      return <BotAuto bot={bot} />;
    case "history":
      return <BotHistory bot={bot} commitId={item} />;
    default:
      return <BotChat bot={bot} />;
  }
}
