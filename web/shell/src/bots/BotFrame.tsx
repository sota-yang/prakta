import type { ReactNode } from "react";
import { useChats } from "../api/chats";
import { useMemories } from "../api/memories";
import { useOpenAsks } from "../api/queries";
import type { Agent } from "../api/types";
import { Page, PageWho, type PaneSpec } from "../frame/Page";
import { go, path } from "../frame/route";
import { setupPane } from "../setup/SetupPane";
import { useOpenSetup } from "../setup/useStartSetup";
import { useShell } from "../frame/shell";
import { Button, IconButton } from "../ui/controls";
import { intoView } from "../ui/intoView";
import { BotMark } from "../ui/marks";
import { useUpdateAgent } from "../api/queries";
import { useBotMenu } from "./useBotMenu";

type BotTab = "chat" | "soul" | "memory" | "tools" | "talk" | "auto" | "history";

const TABS: ReadonlyArray<readonly [BotTab, string]> = [
  ["chat", "对话"],
  ["soul", "指令"],
  ["memory", "记忆"],
  ["tools", "工具与权限"],
  ["talk", "渠道"],
  ["auto", "自动化"],
];

/** Where a tab of a Bot's page is; its chat is the page itself. */
export const botPath = (id: string, tab: BotTab = "chat", ...rest: string[]) =>
  tab === "chat" ? path("b", id) : path("b", id, tab, ...rest);

/** The top of a Bot's page, the same on all its tabs. */
export function BotFrame({
  bot,
  tab,
  pane,
  scroll = true,
  children,
}: {
  bot: Agent;
  tab: BotTab;
  /** What was opened beside; else the main Bot stands there to change this one. */
  pane?: PaneSpec | null;
  scroll?: boolean;
  children: ReactNode;
}) {
  const shell = useShell();
  const menu = useBotMenu();
  const openSetup = useOpenSetup();
  const update = useUpdateAgent().mutateAsync;
  const memories = useMemories(bot.id).data?.total;
  const look = useChats(bot.id).data?.look.filter((l) => l.kind === "ask").length;
  const waiting = useOpenAsks().data?.items.some((a) => a.session_id === bot.dm_session_id);
  const count: Partial<Record<BotTab, number>> = { memory: memories, talk: look };
  const goOn = async () => {
    try {
      await update({ agentId: bot.id, body: { paused: false } });
      shell.toast(`已启用「${bot.name}」`);
    } catch (error) {
      shell.failed(error);
    }
  };
  return (
    <Page
      head={<PageWho mark={<BotMark bot={bot} />} name={bot.name} about={bot.paused ? "已停用" : bot.description} />}
      actions={
        <>
          {bot.paused ? <Button onClick={() => void goOn()}>启用</Button> : null}
          {pane || tab === "chat" || shell.pane.open ? null : (
            <Button aria-label="让主 Bot 配置" onClick={() => openSetup({ kind: "bot", id: bot.id })}>
              {shell.phone ? "配置" : "让主 Bot 配置"}
            </Button>
          )}
          <IconButton icon="more" label={`「${bot.name}」的更多操作`} aria-haspopup="menu" onClick={(e) => menu(bot, e.currentTarget)} />
        </>
      }
      pane={pane ?? (tab === "chat" ? null : setupPane("bot", bot.id))}
      scroll={false}
    >
      <nav className="btabs" aria-label="Bot 页面">
        {TABS.map(([id, label]) => (
          <button key={id} ref={id === tab ? intoView : undefined} type="button" aria-pressed={id === tab} onClick={() => go(botPath(bot.id, id))}>
            {label}
            {id === "chat" && waiting ? <span className="dot wait" title="待确认" /> : null}
            {count[id] ? <span className="n">{count[id]}</span> : null}
          </button>
        ))}
      </nav>
      {scroll ? (
        <div className="scroll">
          <div className="page mid">{children}</div>
        </div>
      ) : (
        children
      )}
    </Page>
  );
}
