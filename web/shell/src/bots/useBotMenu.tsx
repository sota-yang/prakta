import { useCallback } from "react";
import { useCopyBot, useDeleteBot } from "../api/bots";
import { useUpdateAgent } from "../api/queries";
import type { Agent } from "../api/types";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import type { MenuAnchor } from "../ui/Menu";

/** What can be done to a Bot. The main one can only be copied. */
export function useBotMenu() {
  const shell = useShell();
  const update = useUpdateAgent().mutateAsync;
  const copy = useCopyBot().mutateAsync;
  const remove = useDeleteBot().mutateAsync;
  return useCallback(
    (bot: Agent, at: MenuAnchor) => {
      const open = (tab: string) => () => go(path("b", bot.id, tab));
      const attempt = async (work: () => Promise<unknown>) => {
        try {
          await work();
        } catch (error) {
          shell.failed(error);
        }
      };
      const pause = () =>
        attempt(async () => {
          await update({ agentId: bot.id, body: { paused: !bot.paused } });
          shell.toast(bot.paused ? `已启用「${bot.name}」` : `已停用「${bot.name}」，运行中的任务会继续完成`);
        });
      const erase = async () => {
        const sure = await shell.ask({
          title: `删除「${bot.name}」？`,
          note: "对话记录保留，其会话和未完成的任务转交主 Bot。",
          confirm: "删除",
          danger: true,
        });
        if (!sure) return;
        await attempt(async () => {
          await remove(bot.id);
          go("bots");
        });
      };
      shell.menu(at, [
        { label: "对话", icon: <Icon name="edit" />, run: () => go(path("b", bot.id)) },
        { label: "指令", icon: <Icon name="sliders" />, run: open("soul") },
        { label: "记忆", icon: <Icon name="mem" />, run: open("memory") },
        { label: "工具与权限", icon: <Icon name="plug" />, run: open("tools") },
        { label: "变更记录", icon: <Icon name="clock" />, run: open("history") },
        "-",
        {
          label: "复制",
          icon: <Icon name="copy" />,
          run: () => void attempt(async () => go(path("b", (await copy({ id: bot.id })).id, "soul"))),
        },
        ...(bot.is_owner_assistant
          ? []
          : [
              { label: bot.paused ? "启用" : "停用", icon: <Icon name="stop" />, run: () => void pause() },
              "-" as const,
              { label: "删除", icon: <Icon name="close" />, bad: true, run: () => void erase() },
            ]),
      ]);
    },
    [copy, remove, shell, update],
  );
}
