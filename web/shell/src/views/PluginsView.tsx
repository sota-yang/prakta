import { useMemo, useState } from "react";
import {
  useAddMarketSource,
  useAgents,
  useBindings,
  useCreateBinding,
  useGeneralSettings,
  useInstallMarketEntry,
  useInstallWorker,
  useMachines,
  useMarketEntries,
  useMarketSources,
  usePlugin,
  usePluginSettings,
  usePlugins,
  useSavePluginSettings,
  useSchedules,
  useSetPluginEnabled,
  useUninstallPlugin,
  useUpdateBinding,
  useUpdatePlugin,
  useCheckPluginUpdate,
  useUpdateWorker,
  useUnboundChats,
} from "../api/queries";
import { clock, type ActorRef, type MarketEntry, type PluginDetail, type PluginSettings, type UnboundChat, type WorkerInstall } from "../api/types";
import { EFFORT_LABEL } from "../components/NewView";
import { MarketDetail, MarketGrid, PluginNav, PluginPage, TrustDialog, type PluginCapability, type PluginModel } from "../components/Plugins";
import { PluginSettingsForm } from "../components/PluginSettingsForm";
import { Button, Picker } from "../components/controls";
import { Group, SettingsRow } from "../components/Settings";
import { Aic } from "../components/Avatar";
import { Icon } from "../icons";
import { useShell } from "../app/shellContext";
import { useWorkerActor } from "../app/lookups";
import { sortMarket } from "../plugins/form";

const KIND_LABELS: Record<string, string> = {
  channel: "渠道",
  worker: "Agent",
  connection: "连接",
  card: "总览卡片",
  capability: "能力",
};
const KIND_FILTERS = ["channel", "worker", "connection", "card", "capability"];
const BRING_LABELS: Record<string, string> = {
  channels: "渠道",
  workers: "Agent",
  cards: "总览卡片",
  panels: "右边栏面板",
  jobs: "定时任务",
  skills: "技能",
  extensions: "Bot 的工具",
  agents: "Bot",
  commands: "命令",
  mcp: "MCP",
};

/** `#/plug` singleton tab; view/id live in query params. */
export function PluginsView({ params }: { params: URLSearchParams }) {
  const shell = useShell();
  const { data: marketData } = useMarketEntries();
  const view = params.get("view") === "market" ? "market" : "mine";
  const selectedId = params.get("id") ?? undefined;
  const [query, setQuery] = useState("");
  const kindLabel = KIND_LABELS[params.get("kind") ?? ""] ?? "";
  const [sourcesOpen, setSourcesOpen] = useState(false);
  const [addSourceOpen, setAddSourceOpen] = useState(false);
  const [confirmUninstall, setConfirmUninstall] = useState<string | undefined>();
  const addSource = useAddMarketSource();
  // Mobile shows the nav list until a plugin/market detail is opened; a deep
  // link with an id starts on the page.
  const [paged, setPaged] = useState(() => shell.mobile && !!selectedId);
  const q = query.trim().toLowerCase();
  const marketMatches = useMemo(
    () =>
      (marketData?.items ?? [])
        .map(toMarketModel)
        .filter((m) => !q || (m.name + m.kind + (m.desc ?? "")).toLowerCase().includes(q)),
    [marketData, q],
  );

  const go = (patch: Record<string, string>) => {
    const q = new URLSearchParams(params);
    for (const [k, v] of Object.entries(patch)) {
      if (v) q.set(k, v);
      else q.delete(k);
    }
    shell.go("plug", q);
  };

  const openDetail = (patch: Record<string, string>) => {
    setPaged(true);
    go(patch);
  };

  return (
    <div className="body" data-sk="plug">
      <div className={`setv${shell.mobile && paged ? " paged" : ""}`}>
        <PluginNav
          plugins={useInstalledModels()}
          marketMatches={view === "mine" ? marketMatches : []}
          query={query}
          onQuery={setQuery}
          selectedId={selectedId}
          view={view}
          marketCount={useMarketCount()}
          onSelect={(id) => openDetail({ view: "mine", id })}
          onOpenMarket={(id) => openDetail({ view: "market", id })}
          onMarket={() => openDetail({ view: "market", id: "" })}
        />
        <div className="setpg wide">
          {shell.mobile && paged ? (
            <button type="button" className="gbtn setback" onClick={() => setPaged(false)}>
              <Icon name="back" />
              插件
            </button>
          ) : null}
          {view === "market" ? (
            <MarketPane
              params={params}
              query={query}
              kindLabel={kindLabel}
              sourcesOpen={sourcesOpen}
              addSourceOpen={addSourceOpen}
              onKind={(label) => go({ kind: KIND_FILTERS.find((k) => KIND_LABELS[k] === label) ?? "" })}
              onToggleSources={() => setSourcesOpen((v) => !v)}
              onAddSource={() => setAddSourceOpen(true)}
              onCancelAddSource={() => setAddSourceOpen(false)}
              onSubmitSource={(repo) => {
                addSource.mutate(repo, {
                  onSuccess: () => {
                    setAddSourceOpen(false);
                    shell.toast("已添加市场来源");
                  },
                  onError: () => shell.toast("添加来源失败"),
                });
              }}
              onSelect={(id) => openDetail({ view: "market", id })}
              onInstalled={(id) => openDetail({ view: "mine", id })}
            />
          ) : (
            <MinePane
              selectedId={selectedId}
              confirmUninstall={confirmUninstall}
              onConfirm={setConfirmUninstall}
              onClearConfirm={() => setConfirmUninstall(undefined)}
              onSelect={(id) => openDetail({ view: "mine", id })}
            />
          )}
        </div>
      </div>
    </div>
  );
}

function useInstalledModels(): PluginModel[] {
  const { data } = usePlugins();
  return useMemo(() => (data?.items ?? []).map(toListModel), [data]);
}

function useMarketCount(): number {
  const { data } = useMarketEntries();
  return (data?.items ?? []).filter((m) => !m.installed).length;
}

function MinePane({
  selectedId,
  confirmUninstall,
  onConfirm,
  onClearConfirm,
  onSelect,
}: {
  selectedId?: string;
  confirmUninstall?: string;
  onConfirm: (id: string) => void;
  onClearConfirm: () => void;
  onSelect: (id: string) => void;
}) {
  const shell = useShell();
  const { data: list } = usePlugins();
  const items = list?.items ?? [];
  const id = selectedId || items[0]?.id;
  const { data: detail } = usePlugin(id);
  const { data: settings } = usePluginSettings(detail?.has_settings ? id : null);
  const saveSettings = useSavePluginSettings(id ?? "");
  const toggle = useSetPluginEnabled();
  const update = useUpdatePlugin();
  const uninstall = useUninstallPlugin();
  const { data: machines } = useMachines();
  const agents = useAgents();
  const { data: schedulesData } = useSchedules();
  const checkUpdate = useCheckPluginUpdate(id ?? "");
  const updateWorker = useUpdateWorker();
  const [checked, setChecked] = useState<{
    id: string;
    version?: string;
    note?: string | null;
    latest?: string;
    gives?: PluginCapability[];
  } | null>(null);
  const [trustUpdate, setTrustUpdate] = useState<{ capabilities: PluginCapability[] } | null>(null);
  const [trustEnable, setTrustEnable] = useState(false);
  const [settingsRevision, setSettingsRevision] = useState(0);
  const workerActor = useWorkerActor();

  const agentOptions: ActorRef[] = (agents.data?.items ?? []).map((a) => ({
    kind: "agent",
    id: a.id,
    name: a.name,
    color: a.color,
    icon: a.icon,
  }));

  if (!id) return <div className="pg"><div className="none">暂无插件</div></div>;
  if (!detail) return <div className="pg" />;

  const check = checked?.id === id ? checked : null;
  const p = toDetailModel(detail, detail.worker ? workerActor(detail.worker.id) : undefined, settings);
  // An update's trust prompt lists the new version's declarations, never the
  // installed ones; undefined means the market must be asked again first.
  const updateCapabilities: PluginCapability[] | undefined =
    (check?.version ? check.gives : undefined) ?? detail.update?.gives;
  if (check?.version) {
    p.update = check.version;
    p.updateNote = check.note ?? undefined;
  }
  const pluginSchedules = (schedulesData?.items ?? []).filter((s) => s.plugin_id === id);
  const machineName = (machineId: string) => machines?.items.find((m) => m.id === machineId)?.name ?? machineId;

  const doUninstall = () => {
    if (confirmUninstall !== id) {
      onConfirm(id);
      return;
    }
    uninstall.mutate(id, {
      onSuccess: () => {
        shell.toast("已卸载");
        onClearConfirm();
        onSelect("");
      },
      onError: () => shell.toast("无法卸载：内置插件或正在使用"),
    });
  };

  const doToggle = (on: boolean) => {
    toggle.mutate(
      { pluginId: id, enabled: on },
      {
        onSuccess: (plugin) => {
          if (plugin?.error) shell.toast("已启用，但插件加载有问题；见插件页");
          else shell.toast(plugin?.restart_required ? "重启后生效" : on ? "已开启" : "已关闭");
        },
        onError: () => shell.toast("切换失败"),
      },
    );
  };

  const applyCheck = (r: NonNullable<typeof checkUpdate.data>) => {
    setChecked(
      r.update
        ? { id, version: r.update.version, note: r.update.note, gives: r.update.gives }
        : { id, latest: r.current_version || detail.version || "" },
    );
  };

  const doUpdate = () => {
    update.mutate(id, {
      onSuccess: (plugin) => {
        setTrustUpdate(null);
        if (plugin?.error) {
          setChecked({
            id,
            version: plugin.update?.version ?? p.update ?? undefined,
            note: plugin.update?.note,
          });
          shell.toast("更新后插件仍有错误，不能算更新成功；详情见更新说明");
        } else {
          setChecked(null);
          shell.toast(plugin?.restart_required ? "已更新，重启后完全生效" : "已更新");
        }
      },
      onError: () => shell.toast("更新失败，请重试"),
    });
  };

  const settingsNode = settings ? (
    <Group title="设置">
      <PluginSettingsForm
        key={`${id}:${settingsRevision}`}
        settings={settings}
        saving={saveSettings.isPending}
        onSave={(body) =>
          saveSettings.mutate(body, {
            onSuccess: () => {
              setSettingsRevision((revision) => revision + 1);
              shell.toast("设置已保存");
            },
            onError: () => shell.toast("设置保存失败"),
          })
        }
      />
    </Group>
  ) : null;
  const schedulesNode = pluginSchedules.length ? (
    <Group title="定时">
      {pluginSchedules.map((s) => (
        <SettingsRow key={s.id} kv label={s.title} value={s.when} status={{ text: s.enabled ? "已启用" : "已停用", ok: s.enabled }} />
      ))}
    </Group>
  ) : null;

  return (
    <div className="plugin-detail">
      <PluginPage
        p={p}
        settings={settingsNode}
        schedules={schedulesNode}
        confirmUninstall={confirmUninstall === id}
        onToggle={(on) => {
          if (on && !p.bundled && !p.builtin) setTrustEnable(true);
          else doToggle(on);
        }}
        onUpdate={() => {
          if (p.bundled || p.builtin) {
            doUpdate();
          } else if (updateCapabilities) {
            setTrustUpdate({ capabilities: updateCapabilities });
          } else {
            checkUpdate.mutate(undefined, {
              onSuccess: (r) => {
                applyCheck(r);
                if (r.update) setTrustUpdate({ capabilities: r.update.gives ?? [] });
              },
              onError: () => shell.toast("检查失败，请重试"),
            });
          }
        }}
        onUninstall={doUninstall}
        onCheck={() =>
          checkUpdate.mutate(undefined, {
            onSuccess: applyCheck,
            onError: () => shell.toast("检查失败，请重试"),
          })
        }
        checking={checkUpdate.isPending}
        checkNote={check && !check.version ? `已经是最新的${check.latest ? `（${check.latest}）` : ""}` : undefined}
        installs={detail.worker ? <WorkerInstalls installs={detail.installs ?? []} machineName={machineName} /> : undefined}
        routing={detail.channel ? <ChannelRouting channel={detail.channel} agents={agentOptions} /> : undefined}
        onModel={detail.worker?.model_choices?.length ? (el) => {
          const w = detail.worker;
          if (!w) return;
          shell.menu(
            el,
            (w.model_choices ?? []).map((m) => ({
              mono: true,
              label: m,
              checked: m === w.default_model,
              onPick: () =>
                updateWorker.mutate(
                  { workerId: w.id, body: { default_model: m } },
                  { onSuccess: () => shell.toast(`默认模型：${m}`), onError: () => shell.toast("修改失败，请重试") },
                ),
            })),
          );
        } : undefined}
        onEffort={(el) => {
          const w = detail.worker;
          if (!w) return;
          shell.menu(
            el,
            (w.effort_choices ?? []).map((e) => ({
              label: EFFORT_LABEL[e] ?? e,
              checked: e === w.default_effort,
              onPick: () =>
                updateWorker.mutate(
                  { workerId: w.id, body: { default_effort: e } },
                  { onSuccess: () => shell.toast(`默认强度：${EFFORT_LABEL[e] ?? e}`), onError: () => shell.toast("修改失败，请重试") },
                ),
            })),
          );
        }}
      />
      {trustEnable ? (
        <TrustDialog
          name={p.name}
          action="enable"
          capabilities={installedCapabilities(detail, settings)}
          busy={toggle.isPending}
          onCancel={() => setTrustEnable(false)}
          onConfirm={() => {
            setTrustEnable(false);
            doToggle(true);
          }}
        />
      ) : null}
      {trustUpdate ? (
        <TrustDialog
          name={p.name}
          action="update"
          capabilities={trustUpdate.capabilities}
          busy={update.isPending}
          onCancel={() => setTrustUpdate(null)}
          onConfirm={doUpdate}
        />
      ) : null}
    </div>
  );
}

const WAKE_LABEL: Record<string, string> = { every_message: "回复所有消息", mention: "仅 @ 时回复" };

function chatLabel(c: UnboundChat): string {
  return c.chat_kind === "group"
    ? `群「${c.chat_title || c.chat_id}」`
    : `跟 ${c.chat_title || c.last_sender_name || c.chat_id} 的私聊`;
}

/**
 * 进来的消息给谁: a channel's bindings (agent and, for groups, when to wake),
 * the fallback for chats not listed, and chats seen without a binding, each
 * one pick away from an agent.
 */
function ChannelRouting({ channel, agents }: { channel: string; agents: ActorRef[] }) {
  const shell = useShell();
  const { data: bindingsData } = useBindings();
  const { data: unboundData } = useUnboundChats();
  const { data: general } = useGeneralSettings();
  const update = useUpdateBinding();
  const create = useCreateBinding();
  const [wakes, setWakes] = useState<Record<string, string>>({});
  const bindings = (bindingsData?.items ?? []).filter((b) => b.channel === channel);
  const unbound = (unboundData?.items ?? []).filter((c) => c.channel === channel);
  const agentOf = (id: string): ActorRef => agents.find((a) => a.id === id) ?? { kind: "agent", id, name: id };
  const fallback = general?.fallback_agent ? agentOf(general.fallback_agent) : undefined;

  const agentMenu = (el: HTMLElement, current: string | undefined, pick: (a: ActorRef) => void) =>
    shell.menu(
      el,
      agents.map((a) => ({
        icon: <Aic actor={a} size="sm" />,
        label: a.name,
        checked: a.id === current,
        onPick: () => pick(a),
      })),
    );
  const wakeMenu = (el: HTMLElement, current: string | null | undefined, pick: (w: string) => void) =>
    shell.menu(
      el,
      Object.entries(WAKE_LABEL).map(([value, label]) => ({ label, checked: value === current, onPick: () => pick(value) })),
    );

  const hasAny = bindings.length > 0 || !!fallback || unbound.length > 0;
  return (
    <Group title="消息分配">
      {!hasAny ? (
        <div className="bind-empty">
          暂无聊天接入此渠道。先在下方「设置」填好凭证并保存，等对方发来一条消息后，
          这里会列出群和私聊，可将它们分配给一个 Bot；也可以在设置中指定「未分配消息的默认 Bot」。
        </div>
      ) : null}
      <div className="btable">
        {bindings.map((b) => {
          const agent = agentOf(b.agent_id);
          return (
            <div key={b.id} className={`brow${b.enabled === false ? " off" : ""}`}>
              <span className="bmatch">{b.match}</span>
              {b.match_type === "group" ? (
                <Picker
                  selected
                  aria-label="回复方式"
                  onClick={(e) =>
                    wakeMenu(e.currentTarget, b.wake_mode, (w) =>
                      update.mutate({ bindingId: b.id, body: { wake_mode: w } }, { onError: () => shell.toast("修改失败，请重试") }),
                    )
                  }
                >
                  {WAKE_LABEL[b.wake_mode ?? ""] ?? "回复所有消息"}
                </Picker>
              ) : (
                <span className="d">回复所有消息</span>
              )}
              <Picker
                selected
                aria-label="选择 Bot"
                onClick={(e) =>
                  agentMenu(e.currentTarget, b.agent_id, (a) =>
                    update.mutate(
                      { bindingId: b.id, body: { agent_id: a.id } },
                      { onSuccess: () => shell.toast(`已分配给「${a.name}」`), onError: () => shell.toast("修改失败，请重试") },
                    ),
                  )
                }
              >
                <Aic actor={agent} size="sm" />
                {agent.name}
              </Picker>
              <Button size="sm" variant="quiet" onClick={() => update.mutate({ bindingId: b.id, body: { enabled: b.enabled === false } })}>
                {b.enabled === false ? "启用" : "停用"}
              </Button>
            </div>
          );
        })}
        {fallback ? (
          <div className="brow other">
            <span className="bmatch dim">其他聊天</span>
            <span className="d">群聊仅 @ 时回复；私聊回复所有消息</span>
            <span className="pick static">
              <Aic actor={fallback} size="sm" />
              {fallback.name}
            </span>
            <span />
          </div>
        ) : null}
      </div>
      {unbound.length ? (
        <>
          <div className="bsub">未分配的聊天</div>
          <div className="btable">
            {unbound.map((c) => {
              const key = `${c.channel}:${c.chat_id}`;
              const group = c.chat_kind === "group";
              const wake = wakes[key] ?? "mention";
              return (
                <div key={key} className="brow unb">
                  <span className="bmatch">
                    {chatLabel(c)}
                    <span className="d">
                      {c.last_sender_is_owner ? "你" : c.last_sender_name} {clock(c.last_seen_at)} 来过消息
                    </span>
                  </span>
                  {group ? (
                    <Picker
                      selected
                      aria-label="回复方式"
                      onClick={(e) => wakeMenu(e.currentTarget, wake, (w) => setWakes((m) => ({ ...m, [key]: w })))}
                    >
                      {WAKE_LABEL[wake]}
                    </Picker>
                  ) : (
                    <span className="d">回复所有消息</span>
                  )}
                  <Picker
                    aria-label={`将${chatLabel(c)}分配给`}
                    disabled={create.isPending}
                    onClick={(e) =>
                      agentMenu(e.currentTarget, undefined, (a) =>
                        create.mutate(
                          {
                            channel: c.channel,
                            chat_id: c.chat_id,
                            chat_title: c.chat_title,
                            match: chatLabel(c),
                            match_type: "group",
                            agent_id: a.id,
                            wake_mode: group ? (wake as "mention" | "every_message") : null,
                          },
                          {
                            onSuccess: () => shell.toast(`已将${chatLabel(c)}分配给「${a.name}」`),
                            onError: () => shell.toast("分配失败，请重试"),
                          },
                        ),
                      )
                    }
                  >
                    分配给…
                  </Picker>
                  <span />
                </div>
              );
            })}
          </div>
        </>
      ) : null}
    </Group>
  );
}

function MarketPane({
  params,
  query,
  kindLabel,
  sourcesOpen,
  addSourceOpen,
  onKind,
  onToggleSources,
  onAddSource,
  onCancelAddSource,
  onSubmitSource,
  onSelect,
  onInstalled,
}: {
  params: URLSearchParams;
  query: string;
  kindLabel: string;
  sourcesOpen: boolean;
  addSourceOpen?: boolean;
  onKind: (label: string) => void;
  onToggleSources: () => void;
  onAddSource: () => void;
  onCancelAddSource: () => void;
  onSubmitSource: (repo: string) => void;
  onSelect: (id: string) => void;
  onInstalled: (id: string) => void;
}) {
  const shell = useShell();
  const { data: entries } = useMarketEntries();
  const { data: sources } = useMarketSources();
  const install = useInstallMarketEntry();
  const [trustInstall, setTrustInstall] = useState<{ entry: MarketEntry; capabilities: PluginCapability[] } | null>(null);
  const selectedId = params.get("id");
  const list = sortMarket(entries?.items ?? []);
  const installed = usePlugins();
  const marketModels = list.map(toMarketModel);

  const requestInstall = (entry: MarketEntry) => {
    const capabilities = (entry.gives ?? []).map((g) => ({ what: g.what, detail: g.detail }));
    for (const need of entry.needs_after_install ?? []) {
      capabilities.push({
        what: need.kind === "secret" ? "Secret" : "设置",
        detail: need.label,
      });
    }
    setTrustInstall({ entry, capabilities });
  };

  const confirmInstall = (openInstalled: boolean) => {
    if (!trustInstall) return;
    const entry = trustInstall.entry;
    install.mutate(entry.id, {
      onSuccess: (result) => {
        setTrustInstall(null);
        if (result.plugin.error) {
          shell.toast("代码已复制，但插件没有正常加载；详情见插件页");
        } else if (result.needs_configuration) {
          shell.toast("已安装，还有一项需要填写");
        } else {
          shell.toast("已安装");
        }
        if (openInstalled) onInstalled(result.plugin.id);
      },
      onError: () => shell.toast("安装失败，请重试"),
    });
  };

  const trustDialog = trustInstall ? (
    <TrustDialog
      name={trustInstall.entry.name}
      action="install"
      capabilities={trustInstall.capabilities}
      busy={install.isPending}
      onCancel={() => setTrustInstall(null)}
      onConfirm={() => confirmInstall(!!selectedId)}
    />
  ) : null;

  if (selectedId) {
    const m = list.find((x) => x.id === selectedId);
    if (m) {
      return (
        <>
          <MarketDetail
            m={toMarketModel(m)}
            installed={!!m.installed}
            onBack={() => onSelect("")}
            onInstall={() => requestInstall(m)}
          />
          {trustDialog}
        </>
      );
    }
  }

  const kind = KIND_FILTERS.find((k) => KIND_LABELS[k] === kindLabel) ?? "";
  // The grid's "installed" section is fed from installed plugins directly.
  const marketTodo = marketModels.filter((m) => !list.find((x) => x.id === m.id)?.installed);
  return (
    <>
      <MarketGrid
      sources={(sources?.items ?? []).map((s) => s.url ?? s.repo)}
      sourceOpen={sourcesOpen}
      onToggleSources={onToggleSources}
      onAddSource={onAddSource}
      addSourceOpen={addSourceOpen}
      onSubmitSource={onSubmitSource}
      onCancelAddSource={onCancelAddSource}
      kinds={KIND_FILTERS.map((k) => KIND_LABELS[k] ?? k)}
      kind={kindLabel}
      onKind={(label) => onKind(label)}
      query={query}
      market={kind ? marketTodo.filter((m) => m.kind === kindLabel) : marketTodo}
      installed={(installed.data?.items ?? []).map(toListModel).filter((p) => !p.builtin)}
      onOpen={onSelect}
      onOpenInstalled={onInstalled}
      onInstall={(id) => {
        const entry = list.find((x) => x.id === id);
        if (entry) requestInstall(entry);
      }}
      />
      {trustDialog}
    </>
  );
}

/* --------------------------------- mapping --------------------------------- */

function installedCapabilities(p: PluginDetail, settings?: PluginSettings): PluginCapability[] {
  const declared = p.sections?.find((section) => section.title === "清单声明");
  if (declared) {
    return declared.rows.map((row) => ({ what: row.label, detail: row.value ?? undefined }));
  }
  const brings = (p as PluginDetail & { brings?: Record<string, string[]> }).brings ?? {};
  const out: PluginCapability[] = Object.entries(brings)
    .filter(([, names]) => Array.isArray(names) && names.length)
    .map(([kind, names]) => ({
      what: BRING_LABELS[kind] ?? kind,
      detail: names.map((name) => name.split(":").at(-1) ?? name).join("、"),
    }));
  const fields = settings?.fields ?? [];
  const secrets = settings?.secret_fields ?? [];
  if (fields.length) {
    out.push({
      what: "设置",
      detail: fields.map((f) => String(f.title ?? f.label ?? f.key ?? "")).filter(Boolean).join("、"),
    });
  }
  if (secrets.length) {
    out.push({
      what: "Secret",
      detail: secrets.map((f) => String(f.title ?? f.label ?? f.key ?? "")).filter(Boolean).join("、"),
    });
  }
  return out;
}

function toListModel(p: PluginDetail | import("../api/types").Plugin): PluginModel {
  return {
    id: p.id,
    kind: KIND_LABELS[p.kind] ?? p.kind,
    icon: p.icon ?? "dot",
    name: p.name,
    sub: p.sub ?? undefined,
    desc: p.desc ?? undefined,
    bundled: p.bundled ?? undefined,
    builtin: p.builtin ?? undefined,
    enabled: p.enabled,
    error: p.error ?? undefined,
    update: p.update?.version ?? undefined,
    updateNote: p.update?.note ?? undefined,
    version: p.version ?? undefined,
    source: p.source ?? undefined,
    commit: p.source_commit ?? undefined,
    restartRequired: p.restart_required ?? undefined,
    needsConfiguration: p.needs_configuration ?? undefined,
    channel: p.channel ?? undefined,
  };
}

function toDetailModel(p: PluginDetail, workerActor?: ActorRef, settings?: PluginSettings): PluginModel {
  const base = toListModel(p);
  const effort = p.worker?.default_effort;
  // What the plugin declared to bring (清单声明 / brings) moves to the side
  // card; the other server sections stay in the main column. A "设置" section
  // duplicates the generated settings form under its own heading.
  const sectionRows = (title: string) =>
    (p.sections ?? [])
      .filter((sec) => sec.title === title)
      .flatMap((sec) => sec.rows.map((r) => ({ label: r.label, value: r.value ?? undefined })));
  const declared = sectionRows("清单声明");
  const capabilities: PluginCapability[] = declared.length
    ? declared.map((r) => ({ what: r.label, detail: r.value }))
    : installedCapabilities(p, settings).filter((c) => c.what !== "设置" && c.what !== "Secret");
  return {
    ...base,
    engine: p.worker ? workerActor : undefined,
    engineModel: p.worker?.default_model ?? undefined,
    engineEffort: effort ? (EFFORT_LABEL[effort] ?? effort) : undefined,
    capabilities,
    // Row actions and switches have no server action behind them yet: rows
    // show their state, credentials change in the settings form below.
    sections: p.sections
      ?.filter((s) => s.title !== "清单声明" && s.title !== "设置")
      .map((s) => ({
        title: s.title,
        rows: s.rows.map((r) => ({
          label: r.label,
          value: r.value ?? undefined,
          status: r.toggle ? (r.toggle_value ? "已开启" : "已关闭") : (r.status?.text ?? undefined),
          ok: r.toggle ? !!r.toggle_value : (r.status?.ok ?? undefined),
          error: r.error ?? undefined,
        })),
      })),
  };
}

const INSTALL_STATE: Record<string, string> = {
  installed: "已安装",
  available: "可安装",
  installing: "安装中",
  missing: "未安装",
  error: "检查失败",
};

/**
 * 装在哪: the worker's version and readiness on each machine, with a real
 * install/upgrade action that asks the machine daemon to run the plugin's
 * declared official command.
 */
function WorkerInstalls({ installs, machineName }: { installs: WorkerInstall[]; machineName: (id: string) => string }) {
  return (
    <Group title="安装位置">
      {installs.map((i) => (
        <WorkerInstallRow key={`${i.machine_id}:${i.worker_id}`} install={i} machineLabel={machineName(i.machine_id)} />
      ))}
      <div className="note d">点击「安装到此机器」，由该机器的 Daemon 运行官方安装命令；完成后这里显示版本和登录状态。</div>
    </Group>
  );
}

function WorkerInstallRow({ install: i, machineLabel }: { install: WorkerInstall; machineLabel: string }) {
  const shell = useShell();
  const install = useInstallWorker();
  const offline = i.state === "error" && /offline/i.test(i.status_text ?? "");
  const status =
    i.state === "installed"
      ? i.logged_in === false
        ? { text: "未登录", ok: false }
        : { text: "可用", ok: true }
      : { text: offline ? "机器未连接" : (INSTALL_STATE[i.state] ?? i.state), error: i.state === "error" && !offline };
  const run = (upgrade: boolean) => {
    install.mutate(
      { machineId: i.machine_id, workerId: i.worker_id, upgrade },
      {
        onSuccess: (view) => {
          const code = (view as { install_code?: number | null }).install_code;
          shell.toast(code === 0 || code === undefined || code === null ? "安装命令已完成" : "安装命令失败，请查看输出");
        },
        onError: () => shell.toast("无法运行安装命令，机器可能未连接"),
      },
    );
  };
  return (
    <SettingsRow
      kv
      label={machineLabel}
      value={i.version ? <span className="mono">{i.version}</span> : <span className="d">{INSTALL_STATE[i.state] ?? ""}</span>}
      status={status}
    >
      {i.latest_version && i.latest_version !== i.version ? (
        <span className="d">
          有新版本 <span className="mono">{i.latest_version}</span>
        </span>
      ) : null}
      {offline ? null : i.state === "installed" ? (
        <Button variant="quiet" disabled={install.isPending} onClick={() => run(true)}>
          升级
        </Button>
      ) : (
        <Button variant="quiet" disabled={install.isPending} onClick={() => run(false)}>
          {install.isPending ? "安装中…" : "安装到此机器"}
        </Button>
      )}
    </SettingsRow>
  );
}

function toMarketModel(m: MarketEntry): PluginModel {
  return {
    id: m.id,
    kind: KIND_LABELS[m.kind] ?? m.kind,
    icon: m.icon ?? "dot",
    name: m.name,
    desc: m.desc ?? undefined,
    version: m.version,
    source: m.source,
    commit: m.source_commit ?? undefined,
    enabled: false,
    sections: [
      { title: "提供的能力", rows: (m.gives ?? []).map((g) => ({ label: g.what, value: g.detail })) },
      ...(m.needs_after_install?.length ? [{ title: "安装后需配置", rows: m.needs_after_install.map((n) => ({ label: n.label, value: n.state })) }] : []),
    ],
  };
}
