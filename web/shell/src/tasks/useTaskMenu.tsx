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
        await shell.ask({
          title: "重命名",
          fields: [{ key: "title", title: "名称", type: "string", required: true }],
          values: { title: task.title },
          submit: ({ title }) => update({ id: task.id, title: String(title).trim() }),
        });
      };
      const others: MenuEntry[] = (bots ?? []).map((b) => ({
        label: b.name,
        icon: <BotMark bot={b} />,
        on: b.id === task.bot_id,
        run: () => void (b.id !== task.bot_id && change(task, { bot_id: b.id }, `已转交「${b.name}」`)),
      }));
      const archive = () => {
        if (onScreen(task.id)) go("");
        void change(task, { archived: !task.archived }, task.archived ? "已取消归档" : "已归档");
      };
      shell.menu(at, [
        { label: "重命名", icon: <Icon name="edit" />, run: () => void rename() },
        { label: task.pinned ? "取消置顶" : "置顶", icon: <Icon name="pin" />, run: () => void change(task, { pinned: !task.pinned }) },
        task.state === "done" && task.seen && !task.archived
          ? {
              label: "标为未读",
              icon: <Icon name="unseen" />,
              run: () => {
                // An open task counts as seen.
                if (onScreen(task.id)) go("tasks");
                void change(task, { seen: false });
              },
            }
          : null,
        { label: "执行过程", icon: <Icon name="trace" />, run: () => goTrace(task.id) },
        others.length > 1 ? { label: "更换 Bot", icon: <Icon name="assistants" />, more: true, run: () => shell.menu(at, others) } : null,
        "-",
        { label: task.archived ? "取消归档" : "归档", icon: <Icon name="archive" />, run: archive },
      ]);
    },
    [bots, change, shell, update],
  );
}
