import { useCallback } from "react";
import { useAgents } from "../api/queries";
import { useUpdateTask } from "../api/tasks";
import type { Task, TaskUpdate } from "../api/types";
import { go, parseRoute, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { BotMark } from "../ui/marks";
import type { MenuAnchor, MenuEntry } from "../ui/Menu";

/** What everyone did in a task, beside its conversation. */
const goTrace = (taskId: string) => go(`${path("t", taskId)}?open=trace`);

const onScreen = (id: string) => {
  const { page, args } = parseRoute(window.location.hash);
  return page === "t" && args[0] === id;
};

/** What can be done to a task, the same wherever it is listed. */
export function useTaskMenu() {
  const shell = useShell();
  const bots = useAgents().data?.items;
  const update = useUpdateTask().mutateAsync;
  const change = useCallback(
    async (task: Task, body: TaskUpdate, told?: string) => {
      try {
        await update({ id: task.id, ...body });
        if (told) shell.toast(told);
      } catch (error) {
        shell.failed(error);
      }
    },
    [shell, update],
  );

  return useCallback(
    (task: Task, at: MenuAnchor) => {
      const rename = async () => {
        const filled = await shell.ask({
          title: "改名",
          fields: [{ key: "title", title: "名字", type: "string", required: true }],
          values: { title: task.title },
        });
        if (filled) await change(task, { title: String(filled.title).trim() });
      };
      const others: MenuEntry[] = (bots ?? []).map((b) => ({
        label: b.name,
        icon: <BotMark bot={b} />,
        on: b.id === task.bot_id,
        run: () => void (b.id !== task.bot_id && change(task, { bot_id: b.id }, `交给「${b.name}」了，它看得到前面说过的`)),
      }));
      const archive = () => {
        if (onScreen(task.id)) go("");
        void change(task, { archived: !task.archived }, task.archived ? "拿回来了" : "已归档，在「任务」里能找到");
      };
      shell.menu(at, [
        { label: "改名", icon: <Icon name="edit" />, run: () => void rename() },
        { label: task.pinned ? "取消置顶" : "置顶", icon: <Icon name="pin" />, run: () => void change(task, { pinned: !task.pinned }) },
        task.state === "done" && task.seen && !task.archived
          ? {
              label: "标为没看",
              icon: <Icon name="unseen" />,
              run: () => {
                // An open task counts as seen.
                if (onScreen(task.id)) go("tasks");
                void change(task, { seen: false });
              },
            }
          : null,
        { label: "过程", icon: <Icon name="trace" />, run: () => goTrace(task.id) },
        others.length > 1 ? { label: "交给别的 Bot", icon: <Icon name="assistants" />, more: true, run: () => shell.menu(at, others) } : null,
        "-",
        { label: task.archived ? "拿回来" : "归档", icon: <Icon name="archive" />, run: archive },
      ]);
    },
    [bots, change, shell],
  );
}
