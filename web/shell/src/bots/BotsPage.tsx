import { useAgentPlugins } from "../api/plugins";
import { useAgents } from "../api/queries";
import type { Agent } from "../api/types";
import { Page } from "../frame/Page";
import { go } from "../frame/route";
import { Button } from "../ui/controls";
import { BotMark, PluginMark } from "../ui/marks";
import { Hero } from "../ui/rows";
import { botPath } from "./BotFrame";
import { useBotMenu, useNewBot } from "./useBotMenu";

export function BotsPage() {
  const bots = useAgents().data?.items;
  const newBot = useNewBot();
  return (
    <Page>
      <div className="page">
        <Hero title="Bot" about="每个 Bot 有自己的说明、记忆和能用的东西">
          <Button icon="plus" onClick={() => void newBot()}>
            新建 Bot
          </Button>
        </Hero>
        <div className="cards">
          {(bots ?? []).map((b) => (
            <BotCard key={b.id} bot={b} />
          ))}
        </div>
      </div>
    </Page>
  );
}

function BotCard({ bot }: { bot: Agent }) {
  const menu = useBotMenu();
  const plugins = useAgentPlugins(bot.id).data?.items.filter((p) => p.on);
  return (
    <button
      type="button"
      className="bcard"
      onClick={() => go(botPath(bot.id))}
      onContextMenu={(e) => {
        e.preventDefault();
        menu(bot, { x: e.clientX, y: e.clientY });
      }}
    >
      <BotMark bot={bot} size="xl" />
      <b>{bot.name}</b>
      <p>{bot.paused ? "停下了，不接新的事" : bot.description}</p>
      <span className="icons">
        {plugins?.slice(0, 8).map((p) => (
          <PluginMark key={p.plugin_id} icon={p.icon} id={p.plugin_id} />
        ))}
      </span>
    </button>
  );
}
