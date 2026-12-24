import { useCallback } from "react";
import { useCopyBot, useCreateBot, useDeleteBot } from "../api/bots";
import { useUpdateAgent } from "../api/queries";
import type { Agent } from "../api/types";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import type { MenuAnchor } from "../ui/Menu";

/** Asks for a name and what it is for, then opens the new Bot's page. */
export function useNewBot() {
  const shell = useShell();
  const create = useCreateBot().mutateAsync;
  return useCallback(async () => {
    let made = "";
    const done = await shell.ask({
      title: "新建 Bot",
      note: "说一句它负责什么就行，说明之后都能改。",
      fields: [
        { key: "name", title: "名字", type: "string", required: true },
        { key: "about", title: "它负责什么", type: "text" },
      ],
      confirm: "新建",
      failed: "没能新建，请重试",
      submit: async (filled) => {
        const about = String(filled.about).trim();
        ({ id: made } = await create({
          name: String(filled.name).trim(),
          ...(about ? { description: about.split("\n")[0]!.slice(0, 60) } : {}),
          persona: `## 你是谁\n${about ? `你负责${about}` : ""}\n\n## 怎么做事\n- 拿不准的先问我\n\n## 不做的事\n`,
        }));
      },
    });
    if (done) go(path("b", made, "soul"));
  }, [create, shell]);
}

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
          shell.toast(bot.paused ? `「${bot.name}」继续工作了` : `「${bot.name}」停下了：不接新的事，做到一半的会做完`);
        });
      const erase = async () => {
        const sure = await shell.ask({
          title: `删除「${bot.name}」？`,
          note: "它的对话会留着，它负责的聊天和没做完的任务交给主 Bot。",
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
        { label: "跟它说话", icon: <Icon name="edit" />, run: () => go(path("b", bot.id)) },
        { label: "改它的说明", icon: <Icon name="sliders" />, run: open("soul") },
        { label: "看它的记忆", icon: <Icon name="mem" />, run: open("memory") },
        { label: "能用什么", icon: <Icon name="plug" />, run: open("tools") },
        { label: "改动记录", icon: <Icon name="clock" />, run: open("history") },
        "-",
        {
          label: "复制一个",
          icon: <Icon name="copy" />,
          run: () => void attempt(async () => go(path("b", (await copy({ id: bot.id })).id, "soul"))),
        },
        ...(bot.is_owner_assistant
          ? []
          : [
              { label: bot.paused ? "让它继续" : "先停下", icon: <Icon name="stop" />, run: () => void pause() },
              "-" as const,
              { label: "删除", icon: <Icon name="close" />, bad: true, run: () => void erase() },
            ]),
      ]);
    },
    [copy, remove, shell, update],
  );
}
