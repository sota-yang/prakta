import { useCallback, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, must } from "../api/client";
import { qk } from "../api/liveCache";
import { useInstallMarketEntry, useSetPluginEnabled } from "../api/queries";
import type { MarketEntry, Plugin, PluginSettings } from "../api/types";
import { useShell } from "../frame/shell";
import type { Field } from "../ui/fields";
import { isForeign, problemOf, stateOf } from "./state";

/** What a plugin cannot work without and does not have yet. */
export function missingSettings(settings: PluginSettings): Field[] {
  const values = settings.values as Record<string, unknown>;
  const fields = (settings.fields ?? []) as unknown as Field[];
  const secrets = (settings.secret_fields ?? []) as unknown as Array<Omit<Field, "type">>;
  const blank = (v: unknown) => v == null || v === "" || (Array.isArray(v) && !v.length);
  return [
    ...fields.filter((f) => f.required && blank(values[f.key])),
    ...secrets.filter((s) => s.required && !settings.secrets_configured?.includes(s.key)).map((s) => ({ ...s, type: "secret" as const })),
  ];
}

/** What running someone else's code means, and what it says it adds. */
export function TrustNote({ source, gives, note }: { source?: string | null; gives?: MarketEntry["gives"]; note?: string | null }) {
  return (
    <div className="trust">
      <p>
        {source ? `它来自 ${source}，不是 Prakta 自带的。` : "它不是 Prakta 自带的。"}
        它的代码在 Prakta 里直接运行，能读写你的文件、用你存的密钥、上网。只连接你信得过的。
      </p>
      {note ? <p>{note}</p> : null}
      {gives?.length ? (
        <ul>
          {gives.map((g, i) => (
            <li key={i}>
              {g.what}
              {g.detail ? `：${g.detail}` : ""}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/**
 * Turns a plugin on, or installs one from the market: says what foreign code
 * can do, asks only for what is missing, and tells how it ended.
 */
export function useConnect() {
  const shell = useShell();
  const qc = useQueryClient();
  const enable = useSetPluginEnabled().mutateAsync;
  const install = useInstallMarketEntry().mutateAsync;
  const [busy, setBusy] = useState(false);

  /** Asks for the missing settings and saves them. False when the owner put it off. */
  const fill = useCallback(
    async (plugin: Pick<Plugin, "id" | "name">): Promise<boolean> => {
      const at = { params: { path: { pluginId: plugin.id } } };
      const wanted = missingSettings(must(await api.GET("/api/plugins/{pluginId}/settings", at)));
      if (!wanted.length) return true;
      const filled = await shell.ask({
        title: `连接 ${plugin.name}`,
        note: "填好这些就能用。",
        fields: wanted,
        confirm: "连接",
        failed: "没存上，请重试",
        submit: async (body) => must(await api.PUT("/api/plugins/{pluginId}/settings", { ...at, body })),
      });
      if (!filled) return false;
      void qc.invalidateQueries({ queryKey: qk.pluginSettings(plugin.id) });
      return true;
    },
    [qc, shell],
  );

  const run = useCallback(
    async (work: () => Promise<Plugin | null>) => {
      setBusy(true);
      try {
        const now = await work();
        if (now) shell.toast(stateOf(now) === "on" ? `已连接 ${now.name}` : `${now.name}：${problemOf(now)}`);
        return now;
      } catch (error) {
        shell.failed(error, "没能连接，请重试");
        return null;
      } finally {
        setBusy(false);
      }
    },
    [shell],
  );

  const connect = useCallback(
    async (plugin: Plugin) => {
      if (isForeign(plugin) && !plugin.enabled) {
        const agreed = await shell.ask({ title: `连接 ${plugin.name}？`, note: <TrustNote source={plugin.source === "market" ? "市场" : null} />, confirm: "连接" });
        if (!agreed) return null;
      }
      return run(async () => ((await fill(plugin)) ? await enable({ pluginId: plugin.id, enabled: true }) : null));
    },
    [enable, fill, run, shell],
  );

  const add = useCallback(
    async (entry: MarketEntry) => {
      const agreed = await shell.ask({ title: `连接 ${entry.name}？`, note: <TrustNote source={entry.source} gives={entry.gives} />, confirm: "连接" });
      if (!agreed) return null;
      return run(async () => {
        const { plugin } = await install(entry.id);
        await fill(plugin);
        return must(await api.GET("/api/plugins/{pluginId}", { params: { path: { pluginId: plugin.id } } }));
      });
    },
    [fill, install, run, shell],
  );

  return { busy, connect, add };
}
