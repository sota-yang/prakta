import { useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { ApiError } from "../api/client";
import {
  useInstallMarketEntry,
  usePlugin,
  usePluginSettings,
  useSavePluginSettings,
  useSetPluginEnabled,
  useUpdatePlugin,
} from "../api/queries";
import type { MarketEntry, Plugin, PluginDetail } from "../api/types";
import { LogoMark } from "../components/Avatar";
import { ModalDialog } from "../components/ModalDialog";
import { NEW_TEXT } from "../components/NewConversation";
import { PluginSettingsForm, requiredFields } from "../components/PluginSettingsForm";
import { Abilities, Declarations, Examples } from "../components/Plugins";
import { Button } from "../components/controls";
import { useShell } from "../app/shellContext";
import { BrandMark } from "../icons/brand";
import { pluginState } from "../plugins/catalog";

export type Declared = Array<{ what: string; detail?: string | null }>;

export type ConnectTarget =
  | { kind: "install"; entry: MarketEntry }
  /** One already here: turned off, not filled in yet, or broken. */
  | { kind: "connect"; plugin: Plugin }
  | { kind: "update"; plugin: Plugin; version: string; note?: string | null; gives: Declared };

const FORM = "connect-settings";

/** What an installed plugin's manifest declares, as the server lists it. */
export function declarationsOf(plugin: PluginDetail | undefined): Declared {
  const rows = plugin?.sections?.find((s) => s.title === "清单声明")?.rows ?? [];
  return rows.map((r) => ({ what: r.label, detail: r.value }));
}

function whyFailed(e: unknown): string {
  return e instanceof ApiError && e.message ? e.message : "请重试";
}

/**
 * Connects one plugin: what it does and, for third-party code, what that
 * means; then the settings it cannot work without; then what to say to it.
 * `onClose` gets the plugin once there is one to show.
 */
export function ConnectDialog({ target, onClose }: { target: ConnectTarget; onClose: (pluginId?: string) => void }) {
  const shell = useShell();
  const qc = useQueryClient();
  const [installed, setInstalled] = useState<Plugin | null>(null);
  const [step, setStep] = useState<"offer" | "settings" | "done">("offer");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const plugin = installed ?? (target.kind === "install" ? null : target.plugin);
  const about = plugin ?? (target as { entry: MarketEntry }).entry;
  const was = target.kind === "install" ? "off" : pluginState(target.plugin);
  const asks =
    target.kind !== "update" && !!plugin && (plugin.needs_configuration || (was === "broken" && plugin.has_settings));
  const detail = usePlugin(plugin?.id);
  const { data: settings } = usePluginSettings(asks ? plugin?.id : null);
  const install = useInstallMarketEntry();
  const enable = useSetPluginEnabled();
  const update = useUpdatePlugin();
  const save = useSavePluginSettings(plugin?.id ?? "");
  const wanted = settings ? requiredFields(settings) : null;
  const hasForm = asks && !!wanted && wanted.fields.length + wanted.secrets.length > 0;
  const thirdParty = target.kind === "install" || (!target.plugin.bundled && !target.plugin.builtin && was === "off");

  const run = async (failed: string, work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(`${failed}：${whyFailed(e)}`);
    }
    setBusy(false);
  };

  /** Ends on the last step only when the plugin really runs. */
  const settle = async () => {
    const { data: now } = await detail.refetch();
    void qc.invalidateQueries({ queryKey: ["plugins"] });
    if (now) setInstalled(now);
    if (now?.error) setError(`还没连上：${now.sub || "插件没能启动"}`);
    else if (now?.needs_configuration) setError("还有要填的没填");
    else setStep("done");
  };

  const start = () => {
    if (target.kind === "install") {
      return run("没能连接", async () => {
        const result = await install.mutateAsync(target.entry.id);
        setInstalled(result.plugin);
        setStep(result.needs_configuration && !result.plugin.error ? "settings" : "done");
      });
    }
    if (target.kind === "update") {
      return run("没能更新", async () => {
        const now = await update.mutateAsync(target.plugin.id);
        if (now?.error) {
          setError(`更新没有成功：${now.update?.note || now.sub || "插件没能启动"}`);
          return;
        }
        shell.toast(now?.restart_required ? "已更新，重启 Prakta 后生效" : "已更新");
        onClose(target.plugin.id);
      });
    }
    return run("没能连接", async () => {
      await enable.mutateAsync({ pluginId: target.plugin.id, enabled: true });
      await settle();
    });
  };

  const saveSettings = (body: Record<string, unknown>) =>
    run("没能保存", async () => {
      await save.mutateAsync(body);
      if (plugin && !plugin.enabled) await enable.mutateAsync({ pluginId: plugin.id, enabled: true });
      await settle();
    });

  const verb = target.kind === "update" ? "更新" : was === "broken" ? "重新连接" : "连接";
  const title =
    step === "done"
      ? plugin?.error
        ? `${about.name} 没能启动`
        : `${about.name} 已连接`
      : step === "settings"
        ? `还差一步，${about.name} 就能用了`
        : `${verb} ${about.name}`;
  const declared =
    target.kind === "update" ? target.gives : target.kind === "install" ? (target.entry.gives ?? []) : declarationsOf(detail.data);
  const later = target.kind === "install" ? (target.entry.needs_after_install ?? []).map((n) => n.label) : [];
  const examples = about.examples ?? [];

  let body: ReactNode;
  if (step === "done") {
    body = (
      <>
        <p>{plugin?.error ? plugin.sub : examples.length ? "现在就可以这样说" : "现在就能用了"}</p>
        {plugin?.restart_required ? <p className="note">重启 Prakta 后完全生效。</p> : null}
        {plugin?.error ? null : (
          <Examples
            examples={examples.slice(0, 2)}
            onTry={(text) => {
              shell.drafts.set(NEW_TEXT, text);
              shell.go("home");
            }}
          />
        )}
      </>
    );
  } else {
    body = (
      <>
        {step === "offer" ? <p>{was === "broken" ? about.desc : target.kind === "update" ? `更新到 ${target.version}` : about.desc}</p> : null}
        {target.kind === "update" && target.note ? <p className="note">{target.note}</p> : null}
        {step === "offer" && target.kind !== "update" && was !== "broken" && (about.abilities?.length || about.limits?.length) ? (
          <div className="connectbox">
            <Abilities abilities={about.abilities} limits={about.limits} />
          </div>
        ) : null}
        {step === "offer" && (thirdParty || target.kind === "update") ? (
          <div className="trustwarning">
            <p>
              这是第三方插件{about.source ? `，来自 ${about.source}` : ""}。它的代码在 Prakta
              服务里运行，能读写你的文件、使用你存的密钥、访问网络，没有隔离。
              {target.kind === "update" ? "更新会下载并运行新版本的代码。" : "上面的说明由作者填写。"}
            </p>
            {declared.length ? <Declarations rows={declared} /> : null}
            {later.length ? <Declarations rows={[{ what: "连接后要填", detail: later.join("、") }]} /> : null}
          </div>
        ) : null}
        {hasForm && settings ? (
          <PluginSettingsForm key={plugin!.id} id={FORM} settings={settings} only={wanted!} onSave={(b) => void saveSettings(b)} />
        ) : null}
        {error ? (
          <p className="errt" role="alert">
            {error}
          </p>
        ) : null}
      </>
    );
  }

  return (
    <ModalDialog
      label={title}
      step={`${step}${hasForm ? "-form" : ""}`}
      busy={busy}
      className="connect"
      onClose={() => onClose(step === "offer" ? undefined : plugin?.id)}
    >
      <div className="connectmarks">
        <LogoMark />
        <i />
        <BrandMark name={about.icon || about.id} size="xl" />
      </div>
      <h2>{title}</h2>
      {body}
      <div className="connectacts">
        {step === "done" ? (
          <Button variant="pri" onClick={() => onClose(plugin?.id)}>
            完成
          </Button>
        ) : (
          <>
            <Button disabled={busy} onClick={() => onClose(step === "offer" ? undefined : plugin?.id)}>
              {step === "settings" ? "以后再填" : "取消"}
            </Button>
            <Button
              variant="pri"
              className={busy ? "busy" : ""}
              // A form not loaded yet would connect without what it asks for.
              disabled={busy || (asks && !settings)}
              {...(hasForm ? { type: "submit" as const, form: FORM } : { type: "button" as const, onClick: () => void start() })}
            >
              {busy ? (target.kind === "update" ? "正在更新" : "正在连接") : step === "settings" ? "完成连接" : verb}
            </Button>
          </>
        )}
      </div>
    </ModalDialog>
  );
}
