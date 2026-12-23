import type { components } from "../api/schema.gen";
import type {
  MarketEntry,
  MarketSource,
  Plugin,
  PluginDetail,
  PluginSettings,
  WorkerInstall,
} from "../api/types";
import type { MockDb } from "./db";
import { example, exampleKeys } from "./examples";

type InstallResult = components["schemas"]["InstallResult"];
type Declared = Pick<PluginSettings, "fields" | "secret_fields">;

const items = <T>(operation: string): T[] => example<{ items: T[] }>(operation)?.items ?? [];

/** Installed plugins, their settings and the market of one mock world. */
export class MockPlugins {
  readonly market = items<MarketEntry>("listMarketEntries");
  readonly sources = items<MarketSource>("listMarketSources");
  private readonly plugins = items<Plugin>("listPlugins");
  private readonly declared = new Map<string, Declared>(Object.entries(DECLARED));
  private readonly values = new Map<string, Record<string, unknown>>([
    ["news", { ...example<PluginSettings>("getPluginSettings")?.values, focus: "noeta、relaydesk" }],
  ]);
  private readonly secrets = new Map<string, Set<string>>([
    ["tg", new Set(["BOT_TOKEN"])],
    ["fs", new Set(["APP_SECRET"])],
  ]);
  private readonly installs: WorkerInstall[] = exampleKeys("getPlugin").flatMap((id) => {
    const p = example<PluginDetail>("getPlugin", id);
    return (p?.installs ?? []).filter((i) => i.worker_id === p?.worker?.id);
  });

  constructor(private readonly db: MockDb) {}

  list(): Plugin[] {
    return this.plugins;
  }

  detail(id: string): PluginDetail | undefined {
    const plugin = this.plugins.find((p) => p.id === id);
    if (!plugin) return undefined;
    const base = exampleKeys("getPlugin").includes(id) ? example<PluginDetail>("getPlugin", id) : undefined;
    const worker = this.db.workers.find((w) => w.plugin_id === id) ?? null;
    return {
      sections: [],
      ...base,
      ...plugin,
      worker,
      installs: worker ? this.installs.filter((i) => i.worker_id === worker.id) : [],
    };
  }

  change(id: string, patch: Partial<Plugin>): Plugin | undefined {
    const plugin = this.plugins.find((p) => p.id === id);
    return plugin && Object.assign(plugin, patch);
  }

  update(id: string): Plugin | undefined {
    const update = this.plugins.find((p) => p.id === id)?.update;
    return this.change(id, { update: null, ...(update ? { version: update.version } : {}) });
  }

  uninstall(id: string): boolean {
    const i = this.plugins.findIndex((p) => p.id === id && !p.bundled);
    if (i < 0) return false;
    this.plugins.splice(i, 1);
    const entry = this.market.find((m) => pluginId(m) === id);
    if (entry) entry.installed = false;
    return true;
  }

  /** The server's InstallResult: the installed plugin, named apart from the entry. */
  install(entryId: string): InstallResult | undefined {
    const entry = this.market.find((m) => m.id === entryId);
    if (!entry) return undefined;
    entry.installed = true;
    const id = pluginId(entry);
    const needs = entry.needs_after_install ?? [];
    const field = (n: { label: string; kind?: string }, i: number) => ({ key: `field_${i}`, title: n.label, type: "string", required: true });
    const secret = (n: { label: string; kind?: string }) => (n.kind ? n.kind === "secret" : /token|key/i.test(n.label));
    this.declared.set(id, {
      fields: needs.filter((n) => !secret(n)).map(field),
      secret_fields: needs.filter(secret).map(field),
    });
    const { kind, icon, name, desc, version, source, source_commit, service, examples, abilities, limits } = entry;
    const plugin: Plugin = {
      id,
      ...{ kind, icon, name, desc, version, source, source_commit, service, examples, abilities, limits },
      enabled: true,
      has_settings: needs.length > 0,
      needs_configuration: needs.length > 0,
    };
    this.plugins.push(plugin);
    return { plugin, needs_configuration: needs.length > 0, card_added: false, message: null };
  }

  settings(id: string): PluginSettings | undefined {
    if (!this.plugins.some((p) => p.id === id)) return undefined;
    return {
      fields: [],
      secret_fields: [],
      ...this.declared.get(id),
      values: this.values.get(id) ?? {},
      secrets_configured: [...(this.secrets.get(id) ?? [])],
    };
  }

  saveSettings(id: string, body: Record<string, unknown>): PluginSettings | undefined {
    const declared = this.declared.get(id);
    const isSecret = (key: string) => (declared?.secret_fields ?? []).some((f) => f.key === key);
    const secrets = this.secrets.get(id) ?? new Set<string>();
    const values = { ...this.values.get(id) };
    for (const [key, value] of Object.entries(body)) {
      if (!isSecret(key)) values[key] = value;
      else if (value) secrets.add(key);
      else secrets.delete(key);
    }
    this.secrets.set(id, secrets);
    this.values.set(id, values);
    const lacking =
      (declared?.fields ?? []).some((f) => f.required && !values[String(f.key)]) ||
      (declared?.secret_fields ?? []).some((f) => f.required && !secrets.has(String(f.key)));
    this.change(id, { needs_configuration: lacking, error: false, sub: undefined });
    return this.settings(id);
  }

  installWorker(machineId: string, workerId: string): WorkerInstall | undefined {
    const install = this.installs.find((i) => i.machine_id === machineId && i.worker_id === workerId);
    const known = this.installs.find((i) => i.worker_id === workerId && i.version);
    return (
      install &&
      Object.assign(install, {
        state: "installed",
        version: install.latest_version ?? known?.version ?? "1.0.0",
        latest_version: null,
        logged_in: true,
        install_code: 0,
      })
    );
  }
}

/** A market install is named by its plugin, not by the entry. */
const pluginId = (entry: MarketEntry) => entry.id.replace(/^m-/, "");

/** What the demo plugins' manifests declare. */
const DECLARED: Record<string, Declared> = {
  news: {
    fields: [
      { key: "morning_brief", type: "boolean", title: "早报", default: true },
      { key: "brief_time", type: "choice", title: "推送时间", default: "09:00", options: [{ value: "09:00", label: "09:00" }, { value: "12:00", label: "12:00" }] },
      { key: "focus", type: "text", title: "挑的标准", description: "写你关心的话题，一行一个。" },
    ],
    secret_fields: [{ key: "NEWS_API_KEY", title: "资讯源 key" }],
  },
  tg: {
    fields: [{ key: "allow_groups", type: "boolean", title: "接收群消息", default: true }],
    secret_fields: [{ key: "BOT_TOKEN", title: "Bot token", description: "找 @BotFather 要。", required: true }],
  },
  "tg-own": {
    secret_fields: [{ key: "API_HASH", title: "api_hash", description: "在 my.telegram.org 里拿。" }],
  },
  fs: {
    secret_fields: [{ key: "APP_SECRET", title: "应用密钥", description: "在开发者后台这个应用的凭证页里。", required: true }],
  },
  fsdoc: {
    secret_fields: [{ key: "USER_TOKEN", title: "登录凭证", description: "用 lark-cli auth login 重新拿一个。", required: true }],
  },
  search: { secret_fields: [{ key: "SEARCH_API_KEY", title: "搜索 API key" }] },
  acp: {
    fields: [{ key: "command", type: "string", title: "启动命令", description: "以 ACP 方式启动这个命令行助手。", default: "gemini --acp" }],
  },
};
