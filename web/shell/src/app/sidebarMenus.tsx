import { ApiError } from "../api/client";
import {
  useBindings,
  useChannels,
  useCreateBranch,
  useDeleteSchedule,
  useModels,
  useSchedules,
  useUpdateAgent,
  useUpdateBinding,
  useUpdateSchedule,
} from "../api/queries";
import { AGENT_COLORS, type Agent, type TreeAgentSession } from "../api/types";
import { Aic, ColorDot } from "../components/Avatar";
import type { MenuItem } from "../components/Menu";
import { Icon } from "../icons";
import { agentRef } from "./lookups";
import { workspaceKey } from "./router";
import type { Shell } from "./shellContext";

const MORE = <Icon name="chev" />;

/**
 * The sidebar's row menus (right-click and the hover ⋯): one-click actions
 * run here; edits that need words open a 我的助理 conversation.
 */
export function useSidebarMenus(shell: Pick<Shell, "go" | "menu" | "toast">, agents: Agent[]) {
  const models = useModels();
  const { data: bindings } = useBindings();
  const { data: channels } = useChannels();
  const { data: schedules } = useSchedules();
  const updateAgent = useUpdateAgent();
  const updateBinding = useUpdateBinding();
  const updateSchedule = useUpdateSchedule();
  const deleteSchedule = useDeleteSchedule();
  const createBranch = useCreateBranch();

  const failed = (e: unknown, what: string) => shell.toast(e instanceof ApiError ? `${what}：${e.message}` : what);
  /** A second-level list opened at the row (a hover ⋯ is hidden once the pointer is in the menu). */
  const sub = (anchor: HTMLElement, items: MenuItem[]) => {
    const at = anchor.closest<HTMLElement>(".row") ?? anchor;
    requestAnimationFrame(() => {
      if (at.isConnected) shell.menu(at, items);
    });
  };

  const agentMenu = (anchor: HTMLElement, agentId: string) => {
    const agent = agents.find((a) => a.id === agentId);
    if (!agent) return;
    const save = (body: Record<string, string>) =>
      updateAgent.mutate(
        { agentId, body },
        { onSuccess: () => shell.toast("已保存"), onError: (e) => failed(e, "保存失败") },
      );
    const choices = models.data?.agent_model_choices ?? [];
    shell.menu(anchor, [
      { icon: <Icon name="edit" />, label: "新建对话", onPick: () => shell.go("new", new URLSearchParams({ who: agentId })) },
      { icon: <Icon name="sliders" />, label: "编辑", onPick: () => shell.go(`editbot:${agentId}`) },
      { icon: <Icon name="clock" />, label: "新建定时任务", onPick: () => shell.go(`newsched:${agentId}`) },
      {
        icon: <Icon name="model" />,
        label: "模型",
        right: MORE,
        onPick: () =>
          sub(
            anchor,
            choices.length
              ? choices.map((m) => ({ label: m, mono: true, checked: m === agent.model, onPick: () => save({ model: m }) }))
              : [{ label: "没有其他可选模型，请先在 设置 → 模型 中添加" }],
          ),
      },
      {
        icon: <ColorDot hue={AGENT_COLORS.find(([k]) => k === agent.color)?.[2] ?? 0} />,
        label: "颜色",
        right: MORE,
        onPick: () =>
          sub(
            anchor,
            AGENT_COLORS.map(([key, label, hue]) => ({
              icon: <ColorDot hue={hue} />,
              label,
              checked: key === agent.color,
              onPick: () => save({ color: key }),
            })),
          ),
      },
    ]);
  };

  /** A conversation row under a Bot: read state, and for a channel chat its binding. */
  const chatMenu = (anchor: HTMLElement, s: TreeAgentSession, read: { unread: boolean; onToggle: () => void }) => {
    const items: MenuItem[] = [{ label: read.unread ? "标为已读" : "标为未读", onPick: read.onToggle }];
    const binding = (bindings?.items ?? []).find((b) => (b.session_ids ?? []).includes(s.id));
    if (binding?.match_type === "group") {
      const route = (body: Record<string, string>, said: string) =>
        updateBinding.mutate(
          { bindingId: binding.id, body },
          { onSuccess: () => shell.toast(said), onError: (e) => failed(e, "修改失败") },
        );
      items.push(
        {
          label: "分配给",
          right: MORE,
          onPick: () =>
            sub(
              anchor,
              agents.map((a) => ({
                icon: <Aic actor={agentRef(a)} size="sm" />,
                label: a.name,
                checked: a.id === binding.agent_id,
                onPick: () => a.id !== binding.agent_id && route({ agent_id: a.id }, `已分配给「${a.name}」`),
              })),
            ),
        },
        {
          label: "触发方式",
          right: MORE,
          onPick: () =>
            sub(anchor, [
              {
                label: "所有消息",
                checked: binding.wake_mode === "every_message",
                onPick: () => route({ wake_mode: "every_message" }, "已改为回复所有消息"),
              },
              {
                label: "仅 @ 时",
                checked: binding.wake_mode !== "every_message",
                onPick: () => route({ wake_mode: "mention" }, "已改为仅在 @ 时回复"),
              },
            ]),
        },
      );
    }
    const channel = binding?.channel ?? s.channel;
    const plugin = channel ? (channels?.items ?? []).find((c) => c.id === channel)?.plugin_id : undefined;
    if (plugin) {
      items.push({ label: "渠道设置", onPick: () => shell.go("plug", new URLSearchParams({ view: "mine", id: plugin })) });
    }
    shell.menu(anchor, items);
  };

  const scheduleOf = (sessionId: string) =>
    (schedules?.items ?? []).find((x) => (x.session_ids ?? []).includes(sessionId));

  /** A scheduled run's row acts on the schedule that made it. */
  const scheduleMenu = (anchor: HTMLElement, s: TreeAgentSession) => {
    const schedule = scheduleOf(s.id);
    if (!schedule) return;
    const items: MenuItem[] = [
      {
        label: schedule.enabled ? "暂停" : "恢复",
        onPick: () =>
          updateSchedule.mutate(
            { id: schedule.id, body: { enabled: !schedule.enabled } },
            {
              onSuccess: () => shell.toast(schedule.enabled ? "已暂停" : "已恢复"),
              onError: (e) => failed(e, "修改失败"),
            },
          ),
      },
    ];
    if (schedule.kind === "job") {
      // A plugin job's schedule comes and goes with its plugin; it is edited there.
      if (schedule.plugin_id) {
        items.push({ label: "编辑", onPick: () => shell.go("plug", new URLSearchParams({ view: "mine", id: schedule.plugin_id! })) });
      }
    } else {
      items.push(
        { label: "编辑", onPick: () => shell.go(`editsched:${schedule.id}`) },
        {
          label: "删除",
          onPick: () => {
            if (!window.confirm(`删除定时任务「${schedule.title}」？已运行的对话会保留。`)) return;
            deleteSchedule.mutate(schedule.id, {
              onSuccess: () => shell.toast("已删除"),
              onError: (e) => failed(e, "删除失败"),
            });
          },
        },
      );
    }
    shell.menu(anchor, items);
  };

  const projectMenu = (anchor: HTMLElement, projectId: string) =>
    shell.menu(anchor, [
      {
        icon: <Icon name="branch" />,
        label: "新建工作区",
        onPick: () => {
          const name = window.prompt("新工作区的分支名")?.trim();
          if (!name) return;
          createBranch.mutate(
            { projectId, name },
            {
              onSuccess: (b) => shell.go(workspaceKey(projectId, b.name ?? name)),
              onError: (e) => failed(e, "创建失败"),
            },
          );
        },
      },
      { icon: <Icon name="edit" />, label: "新建对话", onPick: () => shell.go("new", new URLSearchParams({ project: projectId })) },
    ]);

  return { agentMenu, chatMenu, scheduleMenu, hasSchedule: (id: string) => !!scheduleOf(id), projectMenu };
}
