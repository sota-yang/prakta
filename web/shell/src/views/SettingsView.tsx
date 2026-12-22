import { useMemo, useState } from "react";
import { ApiError } from "../api/client";
import {
  useAbout,
  useAgents,
  useChannels,
  useCreateMachine,
  useCreateProvider,
  useGeneralSettings,
  useMachines,
  useModels,
  useSaveGeneralSettings,
  useUpdateMachine,
  useSetDefaultModel,
  useTree,
  useWorkers,
} from "../api/queries";
import { cjkSpace, type ActorRef } from "../api/types";
import { Aic } from "../components/Avatar";
import {
  AboutPage,
  AppearancePage,
  GeneralPage,
  MachinesPage,
  ModelsPage,
  SettingsLayout,
  type SettingsPageId,
} from "../components/Settings";
import { SkillsPageView } from "./SkillsPageView";
import { useShell } from "../app/shellContext";
import { useWorkerActor } from "../app/lookups";
import { useBrowserNotify } from "../app/useNotifications";

const TIMEZONES = ["Asia/Shanghai", "Asia/Tokyo", "Europe/Berlin", "America/New_York", "UTC"];
const BROWSER_NOTIFY_NOTES: Partial<Record<NotificationPermission | "unsupported", string>> = {
  default: "开启时浏览器会请求通知权限",
  denied: "浏览器已阻止通知，请在浏览器的网站设置中允许",
  unsupported: "这个浏览器不支持通知",
};

/** `#/set[/<page>]`: the six settings pages with the mobile two-pane paging. */
export function SettingsView({ page: pageParam }: { page: string }) {
  const shell = useShell();
  const page = (["gen", "mach", "model", "skill", "look", "about"].includes(pageParam)
    ? pageParam
    : "gen") as SettingsPageId;
  const mobile = shell.mobile;
  // A deep link to a concrete page shows the page on mobile (with back);
  // bare #/set shows the nav list.
  const [paged, setPaged] = useState(() => mobile && pageParam !== "gen" ? true : mobile && !!shell.params.get("page"));

  const goPage = (p: SettingsPageId) => {
    setPaged(true);
    const q = new URLSearchParams({ page: p });
    shell.go("set", q);
  };

  return (
    <div className="body" data-sk={`set:${page}`}>
      <SettingsLayout
        page={page}
        paged={mobile && paged}
        onPage={goPage}
        onBack={() => setPaged(false)}
        wide={page === "skill"}
      >
        {page === "gen" ? <GeneralSettingsPage /> : null}
        {page === "mach" ? <MachinesSettingsPage /> : null}
        {page === "model" ? <ModelsSettingsPage /> : null}
        {page === "skill" ? <SkillsPageView /> : null}
        {page === "look" ? <AppearanceSettingsPage /> : null}
        {page === "about" ? <AboutSettingsPage /> : null}
      </SettingsLayout>
    </div>
  );
}

function useActorOptions() {
  const { data: agents } = useAgents();
  return useMemo<ActorRef[]>(
    () =>
      (agents?.items ?? []).map((a) => ({ kind: "agent", id: a.id, name: a.name, color: a.color, icon: a.icon })),
    [agents],
  );
}

function GeneralSettingsPage() {
  const shell = useShell();
  const { data: s } = useGeneralSettings();
  const agents = useActorOptions();
  const { data: agentList } = useAgents();
  const workerActor = useWorkerActor();
  const workers = useWorkers();
  const { data: channels } = useChannels();
  const save = useSaveGeneralSettings();
  const browserNotify = useBrowserNotify();
  if (!s) return <div className="pg" />;
  // Unset values still have an effective choice: routing falls back to the
  // owner's assistant, starts fall back to the first installed worker.
  const ownerAssistant = agentList?.items.find((a) => a.is_owner_assistant)?.id;
  const fallback = agents.find((a) => a.id === (s.fallback_agent || ownerAssistant));
  const coder = workerActor(s.default_coder || workers.data?.items[0]?.id);
  const channelLabel = (c: string) => channels?.items.find((x) => x.id === c)?.label ?? c;
  const notifyLabel = (c: string) => (c === "web" ? "网页" : `${channelLabel(c)} 私聊`);
  // No chat to notify on that channel until the owner writes to the bot there.
  const unreachable = (c: string) => (s.notify_unreachable ?? []).includes(c);
  const firstWrite = (c: string) => cjkSpace(`请先在${channelLabel(c)}中向机器人发送一条消息`);

  const update = (patch: Record<string, unknown>, toast?: string) =>
    save.mutate(patch, { onSuccess: () => toast && shell.toast(toast), onError: () => shell.toast("保存失败，请重试") });

  return (
    <GeneralPage
      fallback={fallback}
      fallbackImplicit={!s.fallback_agent}
      coder={coder}
      coderImplicit={!s.default_coder}
      notify={s.notify_channel}
      notifyLabel={notifyLabel(s.notify_channel)}
      notifyNote={unreachable(s.notify_channel) ? `${firstWrite(s.notify_channel)}，之后才能收到通知` : undefined}
      backupDir={s.backup_dir}
      timezone={s.timezone}
      selfUpgrade={!!s.self_upgrade}
      rollbackVerified={!!s.rollback_verified}
      browserNotify={{
        on: browserNotify.on,
        disabled: browserNotify.permission === "denied" || browserNotify.permission === "unsupported",
        note: BROWSER_NOTIFY_NOTES[browserNotify.permission],
      }}
      onToggleBrowserNotify={browserNotify.setOn}
      onPickFallback={(el) =>
        shell.menu(
          el,
          agents.map((a) => ({
            icon: <Aic actor={a} size="sm" />,
            label: a.name,
            checked: a.id === s.fallback_agent,
            onPick: () => update({ fallback_agent: a.id }, "已更换默认 Bot"),
          })),
        )
      }
      onPickCoder={
        workers.data?.items.length
          ? (el) =>
              shell.menu(
                el,
                workers.data.items.map((w) => ({
                  icon: <Aic actor={{ kind: "worker" as const, id: w.id, name: w.name, icon: w.icon ?? w.id }} size="sm" />,
                  label: w.name,
                  checked: w.id === s.default_coder,
                  onPick: () => update({ default_coder: w.id }, "已更换默认编码 Agent"),
                })),
              )
          : undefined
      }
      onPickNotify={(el) =>
        shell.menu(
          el,
          (s.notify_choices ?? []).map((c) => ({
            label: notifyLabel(c),
            right: unreachable(c) ? "尚未私聊" : undefined,
            checked: c === s.notify_channel,
            onPick: () =>
              update(
                { notify_channel: c },
                unreachable(c) ? `已更换通知渠道；${firstWrite(c)}后才能收到` : "已更换通知渠道",
              ),
          })),
        )
      }
      onSaveBackup={async (dir) => {
        try {
          await save.mutateAsync({ backup_dir: dir });
          shell.toast("已更换备份目录");
          return null;
        } catch (e) {
          return e instanceof ApiError ? `更换失败：${e.message}` : "更换失败，请重试";
        }
      }}
      onPickTimezone={(el) =>
        shell.menu(
          el,
          TIMEZONES.map((tz) => ({
            mono: true,
            label: tz,
            checked: tz === s.timezone,
            onPick: () => update({ timezone: tz }, "已更新时区"),
          })),
        )
      }
      onToggleSelfUpgrade={(on) => update({ self_upgrade: on }, on ? "已开启自动升级" : "已关闭自动升级")}
    />
  );
}

const MACHINE_STATUS: Record<string, string> = { online: "已连接", offline: "未连接", connecting: "连接中" };
const PROVIDER_STATUS: Record<string, string> = { ok: "可用", unknown: "未使用" };
/** The about page's raw states (`connected`, `enabled`…) in words. */
const ABOUT_STATUS: Record<string, string> = {
  connected: "已连接",
  disconnected: "未连接",
  enabled: "已启用",
  disabled: "未启用",
  active: "运行中",
  inactive: "未运行",
  unknown: "未知",
  yes: "是",
  no: "否",
  success: "成功",
  failed: "失败",
  none: "暂无",
  online: "在线",
  offline: "未连接",
  connecting: "连接中",
  not_registered: "未注册",
};

/** About-page text: a raw `unknown` from the server reads as a dash, not a value. */
function text(v: string | null | undefined): string {
  return !v || v === "unknown" ? "—" : v;
}

function ago(seconds: number | null | undefined): string {
  if (seconds == null) return "年龄未知";
  if (seconds < 60) return "刚刚";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} 分钟前`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} 小时前`;
  return `${Math.floor(seconds / 86400)} 天前`;
}

function MachinesSettingsPage() {
  const shell = useShell();
  const { data } = useMachines();
  const { data: tree } = useTree();
  const create = useCreateMachine();
  const updateMachine = useUpdateMachine();
  const [joinToken, setJoinToken] = useState<string>();
  const [joinCommand, setJoinCommand] = useState("");
  const [legacyJoinCommand, setLegacyJoinCommand] = useState<string>();
  const machines = (data?.items ?? []).map((m) => ({
    id: m.id,
    name: m.name,
    main: m.is_main,
    root: m.projects_root ?? "",
    projectCount: m.project_count ?? 0,
    version: m.service_version ?? "",
    online: m.status === "online",
    status: MACHINE_STATUS[m.status] ?? m.status,
  }));
  const copyJoin = async (command: string) => {
    if (!command) return;
    try {
      await navigator.clipboard.writeText(command);
      shell.toast("已复制");
    } catch {
      shell.toast("复制失败，请手动选择命令");
    }
  };
  const askAssistant = (command: string) => {
    const main = tree?.agents.find((a) => a.agent.is_owner_assistant)?.agent.dm_session_id;
    if (!main || !command) return;
    shell.drafts.set(`s:${main}:main`, `请 SSH 到该机器，运行下面的命令安装 Prakta Daemon：\n${command}`);
    shell.openSession(main);
  };
  return (
    <MachinesPage
      machines={machines}
      joinCommand={joinCommand}
      joinToken={joinToken}
      legacyJoinCommand={legacyJoinCommand}
      defaultServerUrl={globalThis.location?.origin ?? ""}
      joining={create.isPending}
      joinError={create.isError ? "生成加入命令失败，请关闭后重新点击「添加机器」" : undefined}
      onCopy={(command) => void copyJoin(command)}
      onAskInstall={askAssistant}
      onAdd={(serverUrl) => {
        setJoinToken(undefined);
        setJoinCommand("");
        setLegacyJoinCommand(undefined);
        create.mutate({ server_url: serverUrl || undefined }, {
          onSuccess: (m) => {
            setJoinToken(m.join_token);
            setJoinCommand(m.install_command ?? m.join_command ?? "");
            setLegacyJoinCommand(m.join_command ?? "");
          },
        });
      }}
      onSaveRoot={(machineId, root) =>
        updateMachine.mutate(
          { machineId, body: { projects_root: root } },
          { onError: () => shell.toast("新项目目录保存失败") },
        )
      }
    />
  );
}

function ModelsSettingsPage() {
  const shell = useShell();
  const { data } = useModels();
  const setDefault = useSetDefaultModel();
  const createProvider = useCreateProvider();
  const defaultModel = data?.default_model ?? "";
  const providers = (data?.providers ?? []).map((p) => ({
    name: p.name,
    rows: [
      ...(p.endpoint ? [{ label: "地址", value: p.endpoint }] : []),
      {
        label: "模型",
        value: (p.models as Array<string | { id?: string }> | undefined)?.length
          ? (p.models as Array<string | { id?: string }>).map((m) => (typeof m === "string" ? m : (m.id ?? ""))).join(", ")
          : `${p.model_count ?? 0} 个模型`,
      },
      ...(p.key_masked ? [{ label: "密钥", value: p.key_masked }] : []),
      {
        label: "状态",
        status: p.status === "error" ? `出错${p.status_text ? `：${p.status_text}` : ""}` : (PROVIDER_STATUS[p.status] ?? p.status),
        ok: p.status === "ok",
        error: p.status === "error",
      },
    ],
  }));
  return (
    <ModelsPage
      defaultModel={defaultModel}
      providers={providers}
      onCreate={async (body) => {
        try {
          const p = await createProvider.mutateAsync(body);
          shell.toast(`已添加「${p.name}」`);
          return null;
        } catch (e) {
          return e instanceof ApiError ? `添加失败：${e.message}` : "添加失败，请重试";
        }
      }}
      onDefault={
        data?.agent_model_choices?.length
          ? (el) =>
              shell.menu(
                el,
                data.agent_model_choices.map((m) => ({
                  mono: true,
                  label: m,
                  checked: m === defaultModel,
                  onPick: () =>
                    setDefault.mutate(m, { onSuccess: () => shell.toast(`默认模型：${m}`), onError: () => shell.toast("修改失败，请重试") }),
                })),
              )
          : undefined
      }
    />
  );
}

function AppearanceSettingsPage() {
  const shell = useShell();
  return <AppearancePage theme={shell.themePref} onChange={shell.setTheme} />;
}

function AboutSettingsPage() {
  const { data: a } = useAbout();
  if (!a) return <div className="pg" />;
  const ops = a.ops;
  const machine = ops?.machine;
  const backup = ops?.backup;
  const heartbeat = machine?.last_heartbeat
    ? `${machine.last_heartbeat} · ${ago(machine.heartbeat_age_seconds)}`
    : "没有心跳记录";
  return (
    <AboutPage
      rows={[
        [
          "Prakta",
          ops?.server.commit ? `${a.prakta} · ${ops.server.commit.slice(0, 12)}` : (a.prakta ?? ""),
        ],
        ["noeta", a.noeta ?? ""],
        ["地址", text(a.address)],
        ["数据目录", text(a.data_dir)],
        ["数据库", a.database ?? "", a.database_status ? (ABOUT_STATUS[a.database_status] ?? a.database_status) : undefined],
        [
          "服务运行",
          ops?.service.unit ?? "prakta.service",
          ops ? (ABOUT_STATUS[ops.service.active] ?? ops.service.active) : "未知",
        ],
        ["开机自启", a.autostart === "manual" ? "手动" : text(a.autostart), a.autostart_status ? (ABOUT_STATUS[a.autostart_status] ?? a.autostart_status) : undefined],
        ["linger", text(ops?.linger), ops?.linger ? (ABOUT_STATUS[ops.linger] ?? ops.linger) : undefined],
        [
          "主 Daemon",
          machine?.id ?? "未注册",
          machine?.status ? (ABOUT_STATUS[machine.status] ?? machine.status) : undefined,
        ],
        ["Daemon 协议", machine?.protocol == null ? "—" : String(machine.protocol)],
        ["Daemon 版本", machine?.version ?? "—"],
        ["最后心跳", heartbeat],
        [
          "最近备份",
          backup?.last_at ?? (backup?.status === "none" ? "暂无已完成的备份" : "—"),
          backup?.status && backup.status !== "unknown" && backup.status !== "none"
            ? (ABOUT_STATUS[backup.status] ?? backup.status)
            : undefined,
        ],
        ...(backup?.last_at ? [["备份年龄", ago(backup.age_seconds)] as [string, string]] : []),
      ]}
    />
  );
}
