import { useEffect, useRef, useState, type ReactNode } from "react";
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
  usePlugins,
  useSaveGeneralSettings,
  useSetDefaultModel,
  useSkills,
  useTree,
  useUpdateMachine,
  useWorkers,
} from "../api/queries";
import { cjkSpace, type ActorRef, type GeneralSettings, type Tier } from "../api/types";
import { agentRef, useWorkerActor } from "../app/lookups";
import { BOT_SOURCE, TIER_TEXT, botSource, tierValue, workerSources } from "../app/modelChoice";
import { useShell } from "../app/shellContext";
import { useBrowserNotify } from "../app/useNotifications";
import { Aic } from "../components/Avatar";
import { ModelButton } from "../components/ModelPicker";
import { Fold, Row, State } from "../components/Rows";
import { AboutRows, InlineEdit, MachineJoin, ProviderForm } from "../components/Settings";
import { Button, Picker, Segmented, Toggle } from "../components/controls";
import { Icon } from "../icons";
import { BrandMark } from "../icons/brand";
import { useChannelIcon } from "../plugins/useChannelIcon";
import { SkillsPageView } from "./SkillsPageView";

const TIMEZONES = ["Asia/Shanghai", "Asia/Tokyo", "Europe/Berlin", "America/New_York", "UTC"];
/** Links to these open 更多设置 in simple mode. */
const EXPERT_PAGES = new Set(["mach", "about"]);

/** `#/set`: every setting on one page; `?page=` scrolls to a part of it, and `skill` is a page of its own. */
export function SettingsView({ page }: { page: string }) {
  const shell = useShell();
  const [more, setMore] = useState(() => EXPERT_PAGES.has(page));
  const ref = useRef<HTMLDivElement>(null);
  const general = useGeneralSettings();
  const models = useModels();
  const workers = useWorkers();
  const loaded = !!general.data && !!models.data && !!workers.data;
  const [linked, setLinked] = useState(page);
  if (linked !== page) {
    setLinked(page);
    if (EXPERT_PAGES.has(page)) setMore(true);
  }

  useEffect(() => {
    // Parts above it still grow until the first answers are in.
    if (!loaded || page === "gen" || page === "skill") return;
    ref.current?.querySelector(`[data-part="${page}"]`)?.scrollIntoView?.({ block: "start" });
  }, [loaded, page]);

  const open = (to: string) => shell.go("set", new URLSearchParams({ page: to }));

  if (page === "skill") {
    return (
      <div className="body" data-sk="set:skill">
        <button type="button" className="backlink" onClick={() => shell.go("set", new URLSearchParams())}>
          <Icon name="back" />
          设置
        </button>
        <div className="page skillpage">
          <div className="pagehead">
            <h1>技能</h1>
          </div>
          <SkillsPageView />
        </div>
      </div>
    );
  }
  const expert = <ExpertSettings onSkills={() => open("skill")} />;
  return (
    <div className="body" data-sk="set" ref={ref}>
      <div className="page narrow">
        <div className="pagehead">
          <h1>设置</h1>
        </div>
        <InterfaceSettings />
        <QuickTiers />
        <ModelSources />
        <GeneralSections onAbout={() => open("about")} />
        {shell.pro ? (
          expert
        ) : (
          <Fold title="更多设置" about="机器、技能、自动升级" open={more} onToggle={() => setMore(!more)}>
            {expert}
          </Fold>
        )}
      </div>
    </div>
  );
}

function Part({ id, title, action, children }: { id?: string; title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <>
      <div className="sect" data-part={id}>
        <h2>{title}</h2>
        <span className="sp" />
        {action}
      </div>
      {children}
    </>
  );
}

function InterfaceSettings() {
  const shell = useShell();
  return (
    <div className="rows" data-part="look">
      <Row label="界面模式" about="专业模式会显示分支、具体模型、终端和每一步命令">
        <Segmented
          label="界面模式"
          value={shell.mode}
          onChange={shell.setMode}
          options={[
            { value: "simple", label: "普通" },
            { value: "pro", label: "专业" },
          ]}
        />
      </Row>
      <Row label="外观">
        <Segmented
          label="外观"
          value={shell.themePref}
          onChange={shell.setTheme}
          options={[
            { value: "auto", label: "跟随系统" },
            { value: "light", label: "浅色" },
            { value: "dark", label: "深色" },
          ]}
        />
      </Row>
    </div>
  );
}

/** Saves a part of the general settings; a refusal says so and changes nothing. */
function useSaveGeneral() {
  const shell = useShell();
  const save = useSaveGeneralSettings();
  return {
    save: (patch: Record<string, unknown>, done?: string) =>
      save.mutate(patch, { onSuccess: () => done && shell.toast(done), onError: () => shell.toast("没能保存，请重试") }),
    saveAsync: save.mutateAsync,
  };
}

function QuickTiers() {
  const { data: general } = useGeneralSettings();
  const { data: workers } = useWorkers();
  const { save } = useSaveGeneral();
  const tiers = general?.quick_tiers ?? [];
  const sources = workerSources(workers?.items ?? []);
  if (!tiers.length || !sources.length) return null;
  const set = (tier: Tier, choice: object | null) => save({ quick_tiers: { [tier]: choice } });
  return (
    <Part title="快捷档位">
      <div className="rows">
        {tiers.map((t) => (
          <Row key={t.tier} label={TIER_TEXT[t.tier].name} about={TIER_TEXT[t.tier].about}>
            {t.custom ? (
              <Button size="sm" variant="quiet" aria-label={`${TIER_TEXT[t.tier].name}恢复默认`} onClick={() => set(t.tier, null)}>
                恢复默认
              </Button>
            ) : null}
            <ModelButton
              variant="button"
              sources={sources}
              value={tierValue(t)}
              onChange={(v) => set(t.tier, { worker: v.source, model: v.model, effort: v.effort })}
            />
          </Row>
        ))}
      </div>
    </Part>
  );
}

function ModelSources() {
  const shell = useShell();
  const { data: models } = useModels();
  const { data: workers } = useWorkers();
  const { data: machines } = useMachines();
  const { data: plugins } = usePlugins();
  const setDefault = useSetDefaultModel();
  const createProvider = useCreateProvider();
  const [adding, setAdding] = useState(false);
  const installs = (machines?.items ?? []).flatMap((m) => m.workers ?? []);
  const engines = (workers?.items ?? []).filter((w) => w.enabled !== false);
  return (
    <Part
      id="model"
      title="模型来源"
      action={
        adding ? null : (
          <Button size="sm" variant="quiet" icon="plus" onClick={() => setAdding(true)}>
            添加来源
          </Button>
        )
      }
    >
      {adding ? (
        <ProviderForm
          onDone={() => setAdding(false)}
          onCreate={async (body) => {
            try {
              const p = await createProvider.mutateAsync(body);
              shell.toast(`已添加「${p.name}」`);
              return null;
            } catch (e) {
              return e instanceof ApiError ? `没能添加：${e.message}` : "没能添加，请重试";
            }
          }}
        />
      ) : null}
      <div className="rows">
        {engines.map((w) => {
          const mine = installs.filter((i) => i.worker_id === w.id);
          const ready = mine.some((i) => i.state === "installed" && i.logged_in !== false);
          const state = ready ? "可用" : mine.some((i) => i.state === "installed") ? "没登录" : "没安装";
          const plugin = plugins?.items.find((p) => p.id === w.plugin_id);
          return (
            <Row
              key={w.id}
              mark={<BrandMark name={w.icon ?? w.id} size="l" />}
              label={w.name}
              about={`${w.models.length} 个模型`}
              onOpen={plugin ? () => shell.go("plug", new URLSearchParams({ id: plugin.id })) : undefined}
            >
              {mine.length ? <State text={state} ok={ready} /> : null}
            </Row>
          );
        })}
        {(models?.providers ?? []).map((p) => (
          <Row
            key={p.id}
            mark={<BrandMark name={p.id} size="l" />}
            label={p.name}
            about={[
              `${p.models?.length || p.model_count || 0} 个模型`,
              shell.pro ? p.endpoint : null,
              shell.pro ? p.key_masked : null,
            ]
              .filter(Boolean)
              .join("，")}
          >
            <State
              text={p.status === "error" ? `出错${p.status_text ? `：${p.status_text}` : ""}` : p.status === "ok" ? "可用" : "还没用过"}
              ok={p.status === "ok"}
              bad={p.status === "error"}
            />
          </Row>
        ))}
        {models ? (
          <Row label="助手默认用的模型" about="没有单独选模型的助手用它">
            {models.agent_model_choices.length ? (
              <ModelButton
                variant="button"
                sources={[botSource(models, undefined)]}
                value={{ source: BOT_SOURCE, model: models.default_model, effort: null }}
                onChange={(v) => setDefault.mutate(v.model, { onError: () => shell.toast("没能保存，请重试") })}
              />
            ) : (
              <span className="v">{models.default_model ? <span className="mono">{models.default_model}</span> : "先添加一个来源"}</span>
            )}
          </Row>
        ) : null}
      </div>
    </Part>
  );
}

const BROWSER_NOTIFY_NOTES: Partial<Record<NotificationPermission | "unsupported", string>> = {
  default: "打开时浏览器会问你是否允许",
  denied: "浏览器拦住了，请在浏览器的网站设置里允许",
  unsupported: "这个浏览器不支持",
};

/** Who takes what nobody was picked for, where notices go, the backup, and the ways to usage and versions. */
function GeneralSections({ onAbout }: { onAbout: () => void }) {
  const shell = useShell();
  const { data: s } = useGeneralSettings();
  const { data: about } = useAbout();
  if (!s) return null;
  return (
    <>
      <DefaultAssistants settings={s} />
      <Notifications settings={s} />
      <Part title="其他">
        <div className="rows">
          <BackupRow dir={s.backup_dir} />
          <Row label="用量" about="今天和最近 7 天用了多少" onOpen={() => shell.go("usage")} />
          {shell.pro ? null : (
            <Row label="关于" onOpen={onAbout}>
              <span className="v">Prakta {about?.prakta}</span>
            </Row>
          )}
        </div>
      </Part>
    </>
  );
}

function DefaultAssistants({ settings: s }: { settings: GeneralSettings }) {
  const shell = useShell();
  const { data: agents } = useAgents();
  const { data: workers } = useWorkers();
  const workerActor = useWorkerActor();
  const { save } = useSaveGeneral();
  const bots = (agents?.items ?? []).map(agentRef);
  const coders = (workers?.items ?? []).map((w) => workerActor(w.id)!);
  // Unset values still have an effective choice: routing falls back to the
  // owner's assistant, starts fall back to the first installed worker.
  const fallback = s.fallback_agent || agents?.items.find((a) => a.is_owner_assistant)?.id;
  const coder = s.default_coder || coders[0]?.id;
  const pick = (label: string, actors: ActorRef[], current: string | undefined, choose: (a: ActorRef) => void) => {
    const now = actors.find((a) => a.id === current);
    return (
      <Picker
        aria-label={`${label}：${now?.name ?? "没选"}`}
        disabled={!actors.length}
        onClick={(e) =>
          shell.menu(
            e.currentTarget,
            actors.map((a) => ({
              icon: <Aic actor={a} size="sm" />,
              label: a.name,
              checked: a.id === current,
              onPick: () => choose(a),
            })),
          )
        }
      >
        {now ? <Aic actor={now} size="sm" /> : null}
        {now?.name ?? "没选"}
      </Picker>
    );
  };
  return (
    <Part title="默认助手">
      <div className="rows">
        <Row label="聊天里没指定助手时" about="群和私聊里没有单独选助手的，由它回复">
          {pick("聊天里没指定助手时", bots, fallback, (a) => save({ fallback_agent: a.id }))}
        </Row>
        <Row label="写代码时">{pick("写代码时", coders, coder, (a) => save({ default_coder: a.id }))}</Row>
      </div>
    </Part>
  );
}

function Notifications({ settings: s }: { settings: GeneralSettings }) {
  const shell = useShell();
  const { data: channels } = useChannels();
  const { save } = useSaveGeneral();
  const browser = useBrowserNotify();
  const label = (c: string) => channels?.items.find((x) => x.id === c)?.label ?? c;
  const iconOf = useChannelIcon();
  const mark = (c: string) => (c === "web" ? <Icon name="desktop" /> : <BrandMark name={iconOf(c)} size="sm" />);
  const place = (c: string) => (c === "web" ? "网页" : `${label(c)} 私聊`);
  // No chat to notify on that channel until the owner writes to the bot there.
  const unreachable = (c: string) => (s.notify_unreachable ?? []).includes(c);
  const writeFirst = (c: string) => cjkSpace(`先在${label(c)}里给机器人发一条消息，才能收到通知`);
  return (
    <Part title="通知">
      <div className="rows">
        <Row
          label="有事找你时发到"
          about={unreachable(s.notify_channel) ? <span className="waitt">{writeFirst(s.notify_channel)}</span> : null}
        >
          <Picker
            aria-label={`有事找你时发到：${place(s.notify_channel)}`}
            onClick={(e) =>
              shell.menu(
                e.currentTarget,
                (s.notify_choices ?? []).map((c) => ({
                  icon: mark(c),
                  label: place(c),
                  detail: unreachable(c) ? "还没跟机器人说过话" : undefined,
                  checked: c === s.notify_channel,
                  onPick: () => save({ notify_channel: c }),
                })),
              )
            }
          >
            {mark(s.notify_channel)}
            {place(s.notify_channel)}
          </Picker>
        </Row>
        <Row label="浏览器通知" about={BROWSER_NOTIFY_NOTES[browser.permission] ?? "页面在后台时，有事找你或做完了会弹出来"}>
          <Toggle
            on={browser.on}
            onChange={browser.setOn}
            label="浏览器通知"
            disabled={browser.permission === "denied" || browser.permission === "unsupported"}
          />
        </Row>
      </div>
    </Part>
  );
}

function BackupRow({ dir }: { dir: string }) {
  const shell = useShell();
  const { saveAsync } = useSaveGeneral();
  return (
    <Row label="每天备份到">
      <InlineEdit
        value={dir}
        label="备份目录"
        onSave={async (next) => {
          try {
            await saveAsync({ backup_dir: next });
            shell.toast("已换备份目录");
            return null;
          } catch (e) {
            return e instanceof ApiError ? `没能保存：${e.message}` : "没能保存，请重试";
          }
        }}
      />
    </Row>
  );
}

function ExpertSettings({ onSkills }: { onSkills: () => void }) {
  const shell = useShell();
  const { data: s } = useGeneralSettings();
  const { data: skills } = useSkills();
  const { save } = useSaveGeneral();
  return (
    <>
      <Machines />
      <Part title="技能和升级">
        <div className="rows">
          <Row label="技能" about="助手做事时照着做的说明" onOpen={onSkills}>
            {skills ? <span className="v">{skills.items.length} 个</span> : null}
          </Row>
          {s ? (
            <Row
              label="自动升级"
              about={
                s.rollback_verified ? (
                  "有新版本时自己合并并升级"
                ) : (
                  <>
                    先运行 <span className="mono">prakta ops verify-rollback</span> 验证能退回旧版本，才能打开
                  </>
                )
              }
            >
              <Toggle
                on={!!s.self_upgrade}
                onChange={(on) => save({ self_upgrade: on })}
                label="自动升级"
                disabled={!s.self_upgrade && !s.rollback_verified}
              />
            </Row>
          ) : null}
          {s?.timezone ? (
            <Row label="时区">
              <Picker
                aria-label={`时区：${s.timezone}`}
                onClick={(e) =>
                  shell.menu(
                    e.currentTarget,
                    TIMEZONES.map((tz) => ({ mono: true, label: tz, checked: tz === s.timezone, onPick: () => save({ timezone: tz }) })),
                  )
                }
              >
                <span className="mono">{s.timezone}</span>
              </Picker>
            </Row>
          ) : null}
        </div>
      </Part>
      <About />
    </>
  );
}

const MACHINE_STATUS: Record<string, string> = { online: "在线", offline: "没连上", connecting: "正在连接" };

function Machines() {
  const shell = useShell();
  const { data } = useMachines();
  const { data: tree } = useTree();
  const create = useCreateMachine();
  const update = useUpdateMachine();
  const [joining, setJoining] = useState(false);
  const joined = create.data;
  const copy = async (command: string) => {
    try {
      await navigator.clipboard.writeText(command);
      shell.toast("已复制");
    } catch {
      shell.toast("没能复制，请选中命令自己复制");
    }
  };
  const assistantChat = tree?.agents.find((a) => a.agent.is_owner_assistant)?.agent.dm_session_id;
  const askAssistant = (sessionId: string, command: string) => {
    shell.drafts.set(`s:${sessionId}:main`, `请 SSH 到这台机器，运行下面的命令，把它连到 Prakta：\n${command}`);
    shell.openSession(sessionId);
  };
  return (
    <Part
      id="mach"
      title="机器"
      action={
        <Button
          size="sm"
          variant="quiet"
          icon={joining ? undefined : "plus"}
          onClick={() => {
            setJoining(!joining);
            if (!joining) create.mutate({ server_url: globalThis.location?.origin || undefined });
          }}
        >
          {joining ? "收起" : "添加机器"}
        </Button>
      }
    >
      {joining ? (
        <MachineJoin
          joinCommand={joined?.install_command ?? joined?.join_command ?? ""}
          joinToken={joined?.join_token}
          legacyJoinCommand={joined?.join_command}
          defaultServerUrl={globalThis.location?.origin ?? ""}
          joining={create.isPending}
          error={create.isError ? "没能生成命令，收起后再点一次「添加机器」" : undefined}
          onCopy={(command) => void copy(command)}
          onAskInstall={assistantChat ? (command) => askAssistant(assistantChat, command) : undefined}
        />
      ) : null}
      <div className="rows">
        {(data?.items ?? []).map((m) => (
          <Row
            key={m.id}
            label={m.name}
            about={[`${m.project_count ?? 0} 个项目`, m.is_main ? "Prakta 运行在这里" : null, m.service_version].filter(Boolean).join("，")}
          >
            <InlineEdit
              value={m.projects_root ?? ""}
              label={`${m.name}上新项目放的目录`}
              onSave={async (root) => {
                try {
                  await update.mutateAsync({ machineId: m.id, body: { projects_root: root } });
                  return null;
                } catch {
                  return "没能保存";
                }
              }}
            />
            <State text={MACHINE_STATUS[m.status] ?? m.status} ok={m.status === "online"} />
          </Row>
        ))}
      </div>
    </Part>
  );
}

/** The about rows' raw states (`connected`, `enabled`…) in words. */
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
const word = (v: string) => ABOUT_STATUS[v] ?? v;

/** A raw `unknown` from the server reads as a dash, not a value. */
function text(v: string | null | undefined): string {
  return !v || v === "unknown" ? "—" : v;
}

function ago(seconds: number | null | undefined): string {
  if (seconds == null) return "时间未知";
  if (seconds < 60) return "刚刚";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} 分钟前`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} 小时前`;
  return `${Math.floor(seconds / 86400)} 天前`;
}

function About() {
  const { data: a } = useAbout();
  if (!a) return null;
  const ops = a.ops;
  const machine = ops?.machine;
  const backup = ops?.backup;
  return (
    <Part id="about" title="关于">
      <AboutRows
        rows={[
          ["Prakta", ops?.server.commit ? `${a.prakta} (${ops.server.commit.slice(0, 12)})` : (a.prakta ?? "")],
          ["noeta", a.noeta ?? ""],
          ["地址", text(a.address)],
          ["数据目录", text(a.data_dir)],
          ["数据库", a.database ?? "", a.database_status ? word(a.database_status) : undefined],
          ["服务运行", ops?.service.unit ?? "prakta.service", ops ? word(ops.service.active) : "未知"],
          ["开机自启", a.autostart === "manual" ? "手动" : text(a.autostart), a.autostart_status ? word(a.autostart_status) : undefined],
          ["退出登录后继续运行", text(ops?.linger && word(ops.linger))],
          ["主机器的后台程序", machine?.id ?? "未注册", machine?.status ? word(machine.status) : undefined],
          ["后台程序协议", machine?.protocol == null ? "—" : String(machine.protocol)],
          ["后台程序版本", machine?.version ?? "—"],
          ["最后一次联系", machine?.last_heartbeat ? `${machine.last_heartbeat} (${ago(machine.heartbeat_age_seconds)})` : "还没有"],
          [
            "最近备份",
            backup?.last_at ? `${backup.last_at} (${ago(backup.age_seconds)})` : backup?.status === "none" ? "还没有备份过" : "—",
            backup?.status && backup.status !== "unknown" && backup.status !== "none" ? word(backup.status) : undefined,
          ],
        ]}
      />
    </Part>
  );
}
