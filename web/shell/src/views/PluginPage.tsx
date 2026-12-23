import { useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { qk } from "../api/liveCache";
import {
  useCheckPluginUpdate,
  useInstallWorker,
  useMachines,
  usePlugin,
  usePluginSettings,
  useSavePluginSettings,
  useSchedules,
  useSetPluginEnabled,
  useUninstallPlugin,
  useUpdatePlugin,
  useUpdateWorker,
} from "../api/queries";
import type { MarketEntry, PluginDetail, Worker, WorkerInstall } from "../api/types";
import { workerDefault, workerSources } from "../app/modelChoice";
import { useShell } from "../app/shellContext";
import { ModelButton } from "../components/ModelPicker";
import { NEW_TEXT } from "../components/NewConversation";
import { PluginSettingsForm } from "../components/PluginSettingsForm";
import { Abilities, Declarations, Examples, PluginHeader } from "../components/Plugins";
import { Fold, Row, State } from "../components/Rows";
import { Button, ChevronDown, Segmented } from "../components/controls";
import { pluginState, variantName, type PluginService } from "../plugins/catalog";
import { ChannelReplies } from "./ChannelReplies";
import { declarationsOf, type ConnectTarget, type Declared } from "./ConnectDialog";

type UpdateCheck = ReturnType<typeof useCheckPluginUpdate>;

/** A market entry not connected yet. */
export function MarketEntryPage({ entry, onConnect }: { entry: MarketEntry; onConnect: (target: ConnectTarget) => void }) {
  const { pro } = useShell();
  return (
    <div className="page narrow">
      <PluginHeader icon={entry.icon || entry.id} name={entry.name} about={entry.desc}>
        {entry.installed ? (
          <span className="v">已连接</span>
        ) : (
          <Button variant="pri" className="lg" onClick={() => onConnect({ kind: "install", entry })}>
            连接
          </Button>
        )}
      </PluginHeader>
      <Tries examples={entry.examples} />
      <WhatItDoes abilities={entry.abilities} limits={entry.limits} />
      {entry.needs_after_install?.length ? (
        <p className="rowsnote">连接时要填：{entry.needs_after_install.map((n) => n.label).join("、")}</p>
      ) : null}
      {pro ? (
        <>
          <h2 className="sect">高级</h2>
          <div className="rows">
            {(entry.gives ?? []).map((g, i) => (
              <Row key={i} label={g.what}>
                <span className="v">{g.detail}</span>
              </Row>
            ))}
            <Origin version={entry.version} source={entry.source} commit={entry.source_commit} />
          </div>
        </>
      ) : null}
    </div>
  );
}

function Tries({ examples = [], onTry }: { examples?: string[]; onTry?: (text: string) => void }) {
  if (!examples.length) return null;
  return (
    <>
      <h2 className="sect">{onTry ? "可以这样说" : "连接后可以这样说"}</h2>
      <Examples examples={examples} onTry={onTry} />
    </>
  );
}

function WhatItDoes({ abilities = [], limits = [] }: Pick<MarketEntry, "abilities" | "limits">) {
  if (!abilities.length && !limits.length) return null;
  return (
    <>
      <h2 className="sect">它能做什么</h2>
      <Abilities abilities={abilities} limits={limits} />
    </>
  );
}

function Origin({ version, source, commit }: { version?: string | null; source?: string | null; commit?: string | null }) {
  return (
    <Row label="来源">
      <span className="v">{source}</span>
      {version ? <span className="v mono">{version}</span> : null}
      {commit ? <span className="v mono">{commit.slice(0, 7)}</span> : null}
    </Row>
  );
}

/** One plugin of a service, and everything to do with it; its siblings are a switch away. Keyed by plugin. */
export function PluginPage({
  service,
  pluginId,
  onPick,
  onConnect,
  onGone,
}: {
  service: PluginService;
  pluginId: string;
  onPick: (pluginId: string) => void;
  onConnect: (target: ConnectTarget) => void;
  /** The plugin was uninstalled. */
  onGone: () => void;
}) {
  const shell = useShell();
  const { data: plugin } = usePlugin(pluginId);
  const listed = service.plugins.find((p) => p.id === pluginId) ?? service.plugins[0]!;
  const p: PluginDetail = plugin ?? listed;
  const state = pluginState(p);
  const toggle = useSetPluginEnabled();
  const check = useCheckPluginUpdate(pluginId);
  const { data: schedulesData } = useSchedules();
  const schedules = (schedulesData?.items ?? []).filter((s) => s.plugin_id === p.id);
  const alone = service.plugins.length === 1;

  const connect = () => onConnect({ kind: "connect", plugin: p });
  const disconnect = () =>
    toggle.mutate(
      { pluginId: p.id, enabled: false },
      {
        onSuccess: (now) => shell.toast(now?.restart_required ? "已断开，重启 Prakta 后完全停下" : `已断开 ${p.name}`),
        onError: () => shell.toast("没能断开，请重试"),
      },
    );

  let action: ReactNode;
  if (state === "off" || state === "unconfigured" || state === "broken") {
    action = (
      <Button variant="pri" className="lg" onClick={connect}>
        {state === "off" ? "连接" : state === "broken" ? "重新连接" : "继续填写"}
      </Button>
    );
  } else if (p.builtin) {
    action = <span className="v">自带，一直开着</span>;
  } else {
    action = (
      <Button
        aria-haspopup="menu"
        disabled={toggle.isPending}
        onClick={(e) => shell.menu(e.currentTarget, [{ label: "断开连接", detail: "填过的设置会留着", onPick: disconnect }])}
      >
        已连接
        <ChevronDown />
      </Button>
    );
  }

  return (
    <div className="page narrow">
      <PluginHeader
        icon={service.icon}
        name={alone ? p.name : service.name}
        about={p.desc}
        problem={
          state === "broken" ? `${p.sub || "没能启动"}，重新连接后就能继续用` : state === "unconfigured" ? "还有要填的，填完就能用" : null
        }
      >
        {action}
      </PluginHeader>
      {alone ? null : (
        <div className="variants">
          <Segmented
            label="用哪一个"
            value={p.id}
            onChange={onPick}
            options={service.plugins.map((x) => ({
              value: x.id,
              label: `${variantName(service, x)}${pluginState(x) === "off" ? "，没连接" : ""}`,
            }))}
          />
        </div>
      )}
      {p.restart_required ? (
        <p className="notice" role="status">
          改动已保存，重启 Prakta 后完全生效。
        </p>
      ) : null}
      {p.enabled ? <UpdateNotice plugin={p} check={check} onConnect={onConnect} /> : null}

      <Tries
        examples={p.examples}
        onTry={
          state === "on"
            ? (text) => {
                shell.drafts.set(NEW_TEXT, text);
                shell.go("home");
              }
            : undefined
        }
      />
      {p.enabled && plugin?.worker ? <EngineSections worker={plugin.worker} plugin={plugin} /> : null}
      {p.enabled && p.channel ? (
        <>
          <h2 className="sect">谁来回复</h2>
          <ChannelReplies key={p.channel} channel={p.channel} />
        </>
      ) : null}
      <WhatItDoes abilities={p.abilities} limits={p.limits} />
      {p.enabled && schedules.length ? (
        <>
          <h2 className="sect">定时</h2>
          <div className="rows">
            {schedules.map((s) => (
              <Row key={s.id} label={s.title} off={!s.enabled}>
                <span className="v">{s.enabled ? s.when : `${s.when}，已停用`}</span>
              </Row>
            ))}
          </div>
        </>
      ) : null}
      {plugin?.has_settings ? <Settings plugin={plugin} /> : null}
      {shell.pro && plugin ? <Advanced plugin={plugin} check={check} onGone={onGone} /> : null}
    </div>
  );
}

/** A newer version, for everyone: what changed and the button. */
function UpdateNotice({
  plugin,
  check,
  onConnect,
}: {
  plugin: PluginDetail;
  check: UpdateCheck;
  onConnect: (target: ConnectTarget) => void;
}) {
  const shell = useShell();
  const update = useUpdatePlugin();
  const next = check.data?.update ?? plugin.update;
  if (!next) return null;
  const ask = (version: string, note: string | null | undefined, gives: Declared) =>
    onConnect({ kind: "update", plugin, version, note, gives });
  const start = () => {
    if (plugin.bundled || plugin.builtin) {
      update.mutate(plugin.id, { onSuccess: () => shell.toast("已更新"), onError: () => shell.toast("没能更新，请重试") });
    } else if (next.gives) {
      ask(next.version, next.note, next.gives);
    } else {
      // The prompt must list what the new version declares, not what is installed.
      check.mutate(undefined, {
        onSuccess: (r) => (r.update ? ask(r.update.version, r.update.note, r.update.gives ?? []) : shell.toast("已经是最新的")),
        onError: () => shell.toast("没能检查更新，请重试"),
      });
    }
  };
  return (
    <div className="notice updatenotice">
      <span className="x">
        有新版本 <span className="mono">{next.version}</span>
        {next.note ? <small>{next.note}</small> : null}
      </span>
      <Button size="sm" disabled={update.isPending || check.isPending} onClick={start}>
        更新
      </Button>
    </div>
  );
}

/** A coding agent's default model, and its machines when none of them can run it yet. */
function EngineSections({ worker, plugin }: { worker: Worker; plugin: PluginDetail }) {
  const shell = useShell();
  const update = useUpdateWorker();
  const sources = workerSources([{ ...worker, enabled: true }]);
  const installs = (plugin.installs ?? []).filter((i) => i.worker_id === worker.id);
  const ready = installs.some((i) => i.state === "installed" && i.logged_in !== false);
  return (
    <>
      <h2 className="sect">默认模型</h2>
      <div className="rows">
        <Row label="没有特别指定时用它" about="每个对话里都可以单独换">
          {sources.length ? (
            <ModelButton
              variant="button"
              sources={sources}
              value={workerDefault(worker)}
              onChange={(v) =>
                update.mutate(
                  { workerId: worker.id, body: { default_model: v.model, default_effort: v.effort } },
                  { onError: () => shell.toast("没改成，请重试") },
                )
              }
            />
          ) : (
            <span className="v">{worker.default_model ? <span className="mono">{worker.default_model}</span> : "还没读到可用的模型"}</span>
          )}
        </Row>
      </div>
      {!shell.pro && installs.length && !ready ? (
        <>
          <h2 className="sect">装在哪台机器</h2>
          <div className="rows">
            {installs.map((i) => (
              <InstallRow key={i.machine_id} install={i} pluginId={plugin.id} />
            ))}
          </div>
        </>
      ) : null}
    </>
  );
}

const INSTALL_STATE: Record<WorkerInstall["state"], string> = {
  installed: "可用",
  available: "没安装",
  installing: "正在安装",
  missing: "没安装",
  error: "检查失败",
};

/** A coding agent on one machine; installing runs the plugin's own official command there. */
function InstallRow({ install: i, pluginId }: { install: WorkerInstall; pluginId: string }) {
  const shell = useShell();
  const qc = useQueryClient();
  const { data: machines } = useMachines();
  const install = useInstallWorker();
  const offline = i.state === "error" && /offline/i.test(i.status_text ?? "");
  const here = i.state === "installed";
  const newer = here && i.latest_version && i.latest_version !== i.version ? i.latest_version : null;
  const run = () =>
    install.mutate(
      { machineId: i.machine_id, workerId: i.worker_id, upgrade: here },
      {
        onSuccess: (now) => {
          void qc.invalidateQueries({ queryKey: qk.plugin(pluginId) });
          const failed = !!(now as WorkerInstall).install_code;
          shell.toast(failed ? "安装命令出错了，看看那台机器上的输出" : here ? "已升级" : "装好了");
        },
        onError: () => shell.toast("没能运行安装命令，那台机器可能没连上"),
      },
    );
  return (
    <Row
      label={machines?.items.find((m) => m.id === i.machine_id)?.name ?? i.machine_id}
      about={i.version ? <span className="mono">{newer ? `${i.version}，可升级到 ${newer}` : i.version}</span> : null}
    >
      <State
        text={offline ? "机器没连上" : here && i.logged_in === false ? "没登录" : INSTALL_STATE[i.state]}
        ok={here && i.logged_in !== false}
        bad={(i.state === "error" && !offline) || (here && i.logged_in === false)}
      />
      {offline || i.state === "installing" ? null : (
        <Button
          size="sm"
          variant={newer || !here ? "default" : "quiet"}
          className={install.isPending ? "busy" : ""}
          disabled={install.isPending}
          onClick={run}
        >
          {here ? "升级" : "安装"}
        </Button>
      )}
    </Row>
  );
}

/** The manifest's settings: open for experts and while something is wrong, folded otherwise. */
function Settings({ plugin }: { plugin: PluginDetail }) {
  const shell = useShell();
  const { data: settings } = usePluginSettings(plugin.id);
  const save = useSavePluginSettings(plugin.id);
  const [toggled, setToggled] = useState<boolean | null>(null);
  const [revision, setRevision] = useState(0);
  if (!settings || !(settings.fields?.length || settings.secret_fields?.length)) return null;
  return (
    <Fold title="设置" open={toggled ?? shell.pro} onToggle={() => setToggled(!(toggled ?? shell.pro))}>
      <div className="rows">
        <PluginSettingsForm
          key={revision}
          settings={settings}
          saving={save.isPending}
          onSave={(body) =>
            save.mutate(body, {
              onSuccess: () => {
                setRevision((n) => n + 1);
                shell.toast("设置已保存");
              },
              onError: () => shell.toast("没能保存，请重试"),
            })
          }
        />
      </div>
    </Fold>
  );
}

/** Pro only: each machine, what the server reports, what it declares, where it came from, and removing it. */
function Advanced({ plugin, check, onGone }: { plugin: PluginDetail; check: UpdateCheck; onGone: () => void }) {
  const shell = useShell();
  const uninstall = useUninstallPlugin();
  const [sure, setSure] = useState(false);
  const worker = plugin.worker;
  const installs = worker ? (plugin.installs ?? []).filter((i) => i.worker_id === worker.id) : [];
  const declared = declarationsOf(plugin);
  const removable = !plugin.bundled && !plugin.builtin;
  const checked = check.data && !check.data.update ? "已经是最新的" : null;
  return (
    <>
      <h2 className="sect">高级</h2>
      <div className="rows">
        {installs.map((i) => (
          <InstallRow key={i.machine_id} install={i} pluginId={plugin.id} />
        ))}
        {(plugin.sections ?? [])
          // Installs and settings have rows and a form of their own.
          .filter((s) => !["清单声明", "设置", "装在哪"].includes(s.title))
          .flatMap((s) =>
            s.rows.map((r) => (
              <Row key={`${s.title}/${r.label}`} label={r.label} about={s.title}>
                {r.value ? <span className={`${r.error ? "errt" : "v"}${r.mono ? " mono" : ""}`}>{r.value}</span> : null}
                {r.toggle ? <State text={r.toggle_value ? "开着" : "关着"} /> : null}
                {r.status ? <State text={r.status.text ?? ""} ok={r.status.ok} bad={r.status.ok === false} /> : null}
              </Row>
            )),
          )}
        {declared.length ? (
          <div className="rowline">
            <Declarations rows={declared} />
          </div>
        ) : null}
        {plugin.bundled || plugin.builtin ? (
          <Origin source="Prakta 自带，随 Prakta 更新" />
        ) : (
          <Origin version={plugin.version} source={plugin.source} commit={plugin.source_commit} />
        )}
        <Row label="插件 ID">
          <span className="v mono">{plugin.id}</span>
        </Row>
        {removable ? (
          <Row label="更新和卸载" about={checked}>
            <Button
              size="sm"
              disabled={check.isPending}
              onClick={() => check.mutate(undefined, { onError: () => shell.toast("没能检查更新，请重试") })}
            >
              {check.isPending ? "正在检查" : "检查更新"}
            </Button>
            <Button
              size="sm"
              variant="quiet"
              className="danger"
              disabled={uninstall.isPending}
              onBlur={() => setSure(false)}
              onClick={() => {
                if (!sure) {
                  setSure(true);
                  return;
                }
                // This page is gone with the plugin before a mutate callback would run.
                uninstall.mutateAsync(plugin.id).then(
                  () => {
                    shell.toast(`已卸载 ${plugin.name}`);
                    onGone();
                  },
                  () => shell.toast("没能卸载，可能还在用"),
                );
              }}
            >
              {sure ? "确定卸载" : "卸载"}
            </Button>
          </Row>
        ) : null}
      </div>
    </>
  );
}
