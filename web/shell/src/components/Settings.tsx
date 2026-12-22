import { useState } from "react";
import { Icon, type IconName } from "../icons";
import type { ActorRef, ProviderCreate } from "../api/types";
import { Aic } from "./Avatar";
import { Button, Picker, Segmented, Toggle } from "./controls";

export type SettingsPageId = "gen" | "mach" | "model" | "skill" | "look" | "about";

export const SETTINGS_NAV: Array<[SettingsPageId, IconName, string]> = [
  ["gen", "sliders", "通用"],
  ["mach", "server", "机器"],
  ["model", "model", "模型"],
  ["skill", "skill", "技能"],
  ["look", "sun", "外观"],
  ["about", "dot", "关于"],
];

/** Settings layout shell (`.setv` + nav + page). Mobile paging via `paged`. */
export function SettingsLayout({
  page,
  paged,
  onPage,
  onBack,
  children,
  wide,
  backLabel = "设置",
}: {
  page: SettingsPageId;
  paged: boolean;
  onPage: (p: SettingsPageId) => void;
  onBack: () => void;
  children: React.ReactNode;
  wide?: boolean;
  backLabel?: string;
}) {
  return (
    <div className={`setv${paged ? " paged" : ""}`}>
      <div className="setnav">
        {SETTINGS_NAV.map(([id, icon, label]) => (
          <button
            key={id}
            type="button"
            className={`row${page === id ? " on" : ""}`}
            onClick={() => onPage(id)}
          >
            <Icon name={icon} />
            <span className="nm">{label}</span>
          </button>
        ))}
      </div>
      <div className={`setpg${wide ? " wide" : ""}`}>
        <button type="button" className="gbtn setback" onClick={onBack}>
          <Icon name="back" />
          {backLabel}
        </button>
        {children}
      </div>
    </div>
  );
}

export function PageHeader({ title, right }: { title: string; right?: React.ReactNode }) {
  return (
    <div className="sh">
      <h1>{title}</h1>
      <span className="sp" />
      {right}
    </div>
  );
}

/** Generic settings row (`.srow`). */
export function SettingsRow({
  label,
  value,
  children,
  kv,
  status,
}: {
  label: React.ReactNode;
  value?: React.ReactNode;
  children?: React.ReactNode;
  kv?: boolean;
  status?: { text: string; ok?: boolean; error?: boolean };
}) {
  return (
    <div className={`srow${kv ? " kv" : ""}`}>
      <span>{label}</span>
      {value !== undefined ? <span className={`v${status?.error ? " errt" : ""}`}>{value}</span> : null}
      <span className="sp" />
      {status ? <span className={status.ok ? "okt" : status.error ? "errt" : "d"}>{status.text}</span> : null}
      {children}
    </div>
  );
}

export function Group({ title, children, action }: { title: React.ReactNode; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="grp">
      <h4>
        {title}
        {action}
      </h4>
      {children}
    </div>
  );
}

export function GeneralPage({
  fallback,
  fallbackImplicit,
  coder,
  coderImplicit,
  notify,
  notifyLabel,
  notifyNote,
  backupDir,
  timezone,
  selfUpgrade,
  rollbackVerified,
  browserNotify,
  onPickFallback,
  onPickCoder,
  onPickNotify,
  onSaveBackup,
  onPickTimezone,
  onToggleSelfUpgrade,
  onToggleBrowserNotify,
}: {
  fallback?: ActorRef;
  /** The fallback shown is the built-in one, not a stored choice. */
  fallbackImplicit?: boolean;
  /** The worker a project is coded with by default. */
  coder?: ActorRef;
  /** The coder shown is the first installed worker, not a stored choice. */
  coderImplicit?: boolean;
  notify: string;
  notifyLabel: string;
  /** Why the chosen channel cannot be notified yet, beside the picker. */
  notifyNote?: string;
  backupDir: string;
  /** Shown only when the server keeps one. */
  timezone?: string;
  selfUpgrade?: boolean;
  rollbackVerified?: boolean;
  /** This browser's notifications; `note` says why they cannot be turned on. */
  browserNotify?: { on: boolean; disabled?: boolean; note?: string };
  onPickFallback?: (el: HTMLElement) => void;
  onPickCoder?: (el: HTMLElement) => void;
  onPickNotify?: (el: HTMLElement) => void;
  /** Resolves to an error message, or null once saved. */
  onSaveBackup?: (dir: string) => Promise<string | null>;
  onPickTimezone?: (el: HTMLElement) => void;
  onToggleSelfUpgrade?: (on: boolean) => void;
  onToggleBrowserNotify?: (on: boolean) => void;
}) {
  // A picker with nothing to pick (no handler) shows its value only.
  const actorPick = (
    a: ActorRef | undefined,
    onClick?: (el: HTMLElement) => void,
    empty = "选择",
    implicit = false,
  ) => (
    <Picker selected={!!a} disabled={!onClick} onClick={(e) => onClick?.(e.currentTarget)}>
      {a ? <Aic actor={a} size="sm" /> : null}
      {a ? (implicit ? `${a.name}（默认）` : a.name) : empty}
    </Picker>
  );
  return (
    <div className="pg">
      <PageHeader title="通用" />
      <SettingsRow label="未分配消息的默认 Bot">
        {actorPick(fallback, onPickFallback, "未指定 · 点选 Bot", fallbackImplicit)}
      </SettingsRow>
      <SettingsRow label="默认编码 Agent">
        {actorPick(coder, onPickCoder, "未指定 · 点选 Agent", coderImplicit)}
      </SettingsRow>
      <SettingsRow label="待处理通知渠道">
        <Picker selected onClick={(e) => onPickNotify?.(e.currentTarget)}>
          <Icon name={notify as IconName} />
          {notifyLabel}
        </Picker>
        {notifyNote ? <span className="d">{notifyNote}</span> : null}
      </SettingsRow>
      {browserNotify ? (
        <SettingsRow label="浏览器通知">
          <Toggle
            on={browserNotify.on}
            onChange={(on) => onToggleBrowserNotify?.(on)}
            label="页面在后台时，有待处理事项或 Agent 完成时弹出通知"
            disabled={browserNotify.disabled}
          />
          {browserNotify.note ? <span className="d">{browserNotify.note}</span> : null}
        </SettingsRow>
      ) : null}
      <SettingsRow label="每天备份到">
        <InlineEdit value={backupDir} label="备份目录" onSave={onSaveBackup} />
      </SettingsRow>
      {timezone ? (
        <SettingsRow label="时区">
          <Picker selected onClick={(e) => onPickTimezone?.(e.currentTarget)}>
            <span className="mono">{timezone}</span>
          </Picker>
        </SettingsRow>
      ) : null}
      <SettingsRow label="自动升级">
        <Toggle
          on={!!selfUpgrade}
          onChange={(on) => onToggleSelfUpgrade?.(on)}
          label="允许 Prakta 自动合并并升级"
          disabled={!selfUpgrade && !rollbackVerified}
        />
        {!rollbackVerified ? (
          <span className="d">
            请先运行 <span className="mono">prakta ops verify-rollback</span> 验证回滚，之后才能开启
          </span>
        ) : null}
      </SettingsRow>
    </div>
  );
}

/** A value shown as a picker that turns into an input with 存下 / 取消 when clicked. */
export function InlineEdit({
  value,
  label,
  onSave,
}: {
  value: string;
  label: string;
  onSave?: (v: string) => Promise<string | null>;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!editing) {
    return (
      <Picker
        selected
        aria-label={`修改${label}`}
        onClick={() => {
          setDraft(value);
          setError(null);
          setEditing(true);
        }}
      >
        <span className="mono">{value}</span>
      </Picker>
    );
  }
  return (
    <form
      className="iedit"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!draft.trim() || !onSave) return;
        setBusy(true);
        const failed = await onSave(draft.trim());
        setBusy(false);
        if (failed) setError(failed);
        else setEditing(false);
      }}
    >
      <input
        className="pinput mono"
        aria-label={label}
        value={draft}
        autoFocus
        spellCheck={false}
        onChange={(e) => setDraft(e.target.value)}
      />
      <Button type="submit" size="sm" disabled={busy || !draft.trim()}>
        保存
      </Button>
      <Button type="button" size="sm" variant="quiet" onClick={() => setEditing(false)}>
        取消
      </Button>
      {error ? <span className="errt">{error}</span> : null}
    </form>
  );
}

export interface MachineRow {
  id: string;
  name: string;
  main?: boolean;
  root: string;
  projectCount: number;
  version: string;
  online?: boolean;
  status: string;
}

function RootEditor({ root, onSave }: { root: string; onSave: (root: string) => void }) {
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState(root);
  if (!editing) {
    return (
      <span
        className="d rootedit"
        title="新项目的存放目录，点击修改"
        onClick={() => {
          setValue(root);
          setEditing(true);
        }}
      >
        新项目放 <span className="mono">{root}</span>
      </span>
    );
  }
  const commit = () => {
    const next = value.trim();
    setEditing(false);
    if (next && next !== root) onSave(next);
  };
  return (
    <span className="rootedit-form">
      <input
        className="pinput mono"
        aria-label="新项目目录"
        value={value}
        autoFocus
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") commit();
          if (e.key === "Escape") setEditing(false);
        }}
      />
      <Button variant="quiet" onClick={commit}>
        存
      </Button>
    </span>
  );
}

function quoteShell(value: string): string {
  return /^[A-Za-z0-9_@%+=:,./-]+$/.test(value) ? value : `'${value.replaceAll("'", "'\"'\"'")}'`;
}

export function machineInstallCommand(serverUrl: string, token: string): string {
  return `prakta-machine install --server ${quoteShell(serverUrl)} --token ${quoteShell(token)}`;
}

export function machineJoinCommand(serverUrl: string, token: string): string {
  return `prakta-machine join ${quoteShell(serverUrl)} ${quoteShell(token)}`;
}

/** The external origin a daemon should dial; local/path-only values are not usable. */
export function externalServerOrigin(value: string): string | null {
  try {
    const url = new URL(value.trim());
    if ((url.protocol !== "http:" && url.protocol !== "https:") || !url.hostname) return null;
    if (url.pathname !== "/" || url.search || url.hash) return null;
    return url.origin;
  } catch {
    return null;
  }
}

export function MachinesPage({
  machines,
  joinCommand,
  joinToken,
  legacyJoinCommand,
  defaultServerUrl,
  joining,
  joinError,
  onCopy,
  onAskInstall,
  onAdd,
  onSaveRoot,
}: {
  machines: MachineRow[];
  /** Server-provided command, used until the token lets the URL be edited locally. */
  joinCommand: string;
  joinToken?: string;
  /** Older servers only offered the one-line installer; keep it as an alternative. */
  legacyJoinCommand?: string;
  defaultServerUrl?: string;
  joining?: boolean;
  joinError?: string;
  onCopy?: (command: string) => void;
  onAskInstall?: (command: string) => void;
  onAdd?: (serverUrl: string) => void;
  onSaveRoot?: (machineId: string, root: string) => void;
}) {
  const [joinOpen, setJoinOpen] = useState(false);
  const [serverUrl, setServerUrl] = useState(defaultServerUrl ?? "");
  const origin = externalServerOrigin(serverUrl);
  const command = joinToken ? (origin ? machineInstallCommand(origin, joinToken) : "") : joinCommand;
  const plainCommand = joinToken && origin ? machineJoinCommand(origin, joinToken) : "";
  const legacyCurl = legacyJoinCommand?.startsWith("curl ") ? legacyJoinCommand : "";
  const openJoin = () => {
    setJoinOpen(true);
    onAdd?.(origin ?? serverUrl.trim());
  };
  return (
    <div className="pg">
      <PageHeader
        title="机器"
        right={
          <Button icon="plus" onClick={() => (joinOpen ? setJoinOpen(false) : openJoin())}>
            添加机器
          </Button>
        }
      />
      {joinOpen && joinError ? <div className="join errt">{joinError}</div> : null}
      {joinOpen ? (
        <div className="join">
          <SettingsRow label="服务器地址">
            <input
              className="pinput mono"
              aria-label="服务器地址"
              value={serverUrl}
              spellCheck={false}
              onChange={(e) => setServerUrl(e.target.value)}
            />
          </SettingsRow>
          <span className="d">请填写其他机器可访问的地址；127.0.0.1 在目标机器上只指向它自己。</span>
          {!origin ? <div className="errt">填 http(s)://主机:端口，不要带路径。</div> : null}
          {command ? (
            <>
              <span>在目标机器上运行（安装并启动用户服务）：</span>
              <pre className="mono">{command}</pre>
              <div className="acts">
                <Button onClick={() => onCopy?.(command)}>复制</Button>
                <Button variant="quiet" onClick={() => onAskInstall?.(command)}>
                  交给助理通过 SSH 安装
                </Button>
              </div>
              {plainCommand ? (
                <details>
                  <summary>只加入凭据，前台运行</summary>
                  <pre className="mono">{plainCommand}</pre>
                </details>
              ) : null}
              {legacyCurl ? (
                <details>
                  <summary>服务器提供的一键安装脚本</summary>
                  <pre className="mono">{legacyCurl}</pre>
                </details>
              ) : null}
            </>
          ) : joining ? (
            <span className="d">正在生成加入命令…</span>
          ) : null}
        </div>
      ) : null}
      {machines.map((m) => (
        <div key={m.id} className="srow machrow">
          <span className={m.online ? "okdot" : "okdot off"} />
          <b>{m.name}</b>
          {m.main ? <span className="tagp">主机器</span> : null}
          <span className="sp" />
          <RootEditor root={m.root} onSave={(root) => onSaveRoot?.(m.id, root)} />
          <span className="d">{m.projectCount} 个项目</span>
          <span className="mono d">{m.version}</span>
          <span className={m.online ? "okt" : "d"}>{m.status}</span>
        </div>
      ))}
    </div>
  );
}

export interface ProviderRow {
  label: string;
  value?: string;
  status?: string;
  ok?: boolean;
  error?: boolean;
}
export interface ProviderGroup {
  name: string;
  rows: ProviderRow[];
}

const PROVIDER_KINDS: Array<{ value: ProviderCreate["kind"]; label: string }> = [
  { value: "openai_compat", label: "OpenAI 兼容" },
  { value: "anthropic", label: "Anthropic" },
  { value: "openai_responses", label: "OpenAI Responses" },
];

/** 加一个 on the models page: a provider's wire, address, key and models. */
function ProviderForm({ onCreate, onDone }: { onCreate: (body: ProviderCreate) => Promise<string | null>; onDone: () => void }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ProviderCreate["kind"]>("openai_compat");
  const [endpoint, setEndpoint] = useState("");
  const [key, setKey] = useState("");
  const [models, setModels] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <form
      className="grp provform"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!name.trim()) return;
        setBusy(true);
        const failed = await onCreate({
          name: name.trim(),
          kind,
          ...(endpoint.trim() ? { endpoint: endpoint.trim() } : {}),
          ...(key.trim() ? { api_key: key.trim() } : {}),
          models: models.split(/[\s,，]+/).filter(Boolean),
        });
        setBusy(false);
        if (failed) setError(failed);
        else onDone();
      }}
    >
      <h4>添加模型服务</h4>
      <SettingsRow label="名称">
        <input className="pinput" aria-label="名字" value={name} onChange={(e) => setName(e.target.value)} autoFocus />
      </SettingsRow>
      <SettingsRow label="接口">
        <select className="pselect" aria-label="接口" value={kind} onChange={(e) => setKind(e.target.value as ProviderCreate["kind"])}>
          {PROVIDER_KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </select>
      </SettingsRow>
      <SettingsRow label="地址">
        <input className="pinput mono" aria-label="地址" placeholder="https://…/v1" value={endpoint} onChange={(e) => setEndpoint(e.target.value)} />
      </SettingsRow>
      <SettingsRow label="密钥">
        <input className="pinput mono" type="password" aria-label="密钥" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />
      </SettingsRow>
      <SettingsRow label="模型">
        <input className="pinput mono" aria-label="模型" placeholder="几个模型名，用逗号或空格隔开" value={models} onChange={(e) => setModels(e.target.value)} />
      </SettingsRow>
      <div className="acts">
        <Button type="submit" variant="pri" disabled={busy || !name.trim()}>
          {busy ? "添加中…" : "确认添加"}
        </Button>
        <Button type="button" variant="quiet" onClick={onDone}>
          取消
        </Button>
        {error ? <span className="errt">{error}</span> : null}
      </div>
    </form>
  );
}

export function ModelsPage({
  defaultModel,
  providers,
  onCreate,
  onDefault,
}: {
  defaultModel: string;
  providers: ProviderGroup[];
  /** Resolves to an error message, or null once the provider is added. */
  onCreate?: (body: ProviderCreate) => Promise<string | null>;
  /** Absent while no model can be picked. */
  onDefault?: (el: HTMLElement) => void;
}) {
  const [adding, setAdding] = useState(false);
  return (
    <div className="pg">
      <PageHeader
        title="模型"
        right={
          onCreate ? (
            <Button icon="plus" className={adding ? "on" : ""} onClick={() => setAdding((v) => !v)}>
              添加
            </Button>
          ) : null
        }
      />
      {adding && onCreate ? <ProviderForm onCreate={onCreate} onDone={() => setAdding(false)} /> : null}
      <SettingsRow label="默认模型">
        <Picker
          selected
          disabled={!onDefault}
          title={onDefault ? undefined : "请先添加模型服务"}
          onClick={(e) => onDefault?.(e.currentTarget)}
        >
          <span className="mono">{defaultModel}</span>
        </Picker>
      </SettingsRow>
      {providers.map((g) => (
        <Group key={g.name} title={g.name}>
          {g.rows.map((r, i) => (
            <SettingsRow
              key={i}
              kv
              label={r.label}
              value={r.value}
              status={r.status ? { text: r.status, ok: r.ok, error: r.error } : undefined}
            />
          ))}
        </Group>
      ))}
    </div>
  );
}

export function AppearancePage({
  theme,
  onChange,
}: {
  theme: "auto" | "light" | "dark";
  onChange: (t: "auto" | "light" | "dark") => void;
}) {
  return (
    <div className="pg">
      <PageHeader title="外观" />
      <SettingsRow label="深浅">
        <Segmented
          value={theme}
          onChange={onChange}
          options={[
            { value: "auto", label: "跟随系统" },
            { value: "light", label: "浅色" },
            { value: "dark", label: "深色" },
          ]}
        />
      </SettingsRow>
    </div>
  );
}

export function AboutPage({ rows }: { rows: Array<[string, string, string?]> }) {
  const good = new Set(["已连接", "已启用", "运行中", "正常", "成功", "在线", "是"]);
  const bad = new Set(["未连接", "失败", "异常", "已断开"]);
  return (
    <div className="pg">
      <PageHeader title="关于" />
      {rows.map(([k, v, status]) => (
        <SettingsRow
          key={k}
          kv
          label={k}
          value={<span className="mono">{v}</span>}
          status={status ? { text: status, ok: good.has(status), error: bad.has(status) } : undefined}
        />
      ))}
    </div>
  );
}

/** Skills browser (`.skpg > .skv`): the skill tree and, beside it, the open file. */
export function SkillsPage({
  tree,
  onSelectFile,
  onToggleDir,
  openDirs,
  children,
}: {
  tree: SkillTreeEntry[];
  onSelectFile: (id: string, path: string) => void;
  onToggleDir: (id: string) => void;
  openDirs: Set<string>;
  /** The selected file's editor. */
  children?: React.ReactNode;
}) {
  return (
    <div className="skpg">
      <PageHeader title="技能" />
      <div className="skv">
        <div className="ftree">
          {tree.map((n) => (
            <SkillTreeNode key={n.key} node={n} openDirs={openDirs} onToggleDir={onToggleDir} onSelectFile={onSelectFile} />
          ))}
        </div>
        <div className="skf">{children}</div>
      </div>
    </div>
  );
}

export interface SkillTreeEntry {
  key: string;
  kind: "scope" | "skill" | "file";
  name: string;
  depth: number;
  owner?: string;
  skillId?: string;
  path?: string;
  files?: Array<{ path: string; name: string; depth: number }>;
}

function SkillTreeNode({
  node,
  openDirs,
  onToggleDir,
  onSelectFile,
}: {
  node: SkillTreeEntry;
  openDirs: Set<string>;
  onToggleDir: (id: string) => void;
  onSelectFile: (id: string, path: string) => void;
}) {
  if (node.kind === "scope") {
    return (
      <div className="n dir" style={{ paddingLeft: 10 + node.depth * 16 }}>
        <Icon name="folder" />
        <span className="fn">{node.name}</span>
        <em>{node.owner}</em>
      </div>
    );
  }
  if (node.kind === "skill") {
    const open = openDirs.has(node.key);
    return (
      <>
        <div
          className="n"
          role="button"
          tabIndex={0}
          style={{ paddingLeft: 10 + node.depth * 16 }}
          onClick={() => onToggleDir(node.key)}
          onKeyDown={(e) => e.key === "Enter" && onToggleDir(node.key)}
        >
          <span className={`cv${open ? " open" : ""}`}>
            <Icon name="chev" />
          </span>
          <Icon name="folder" />
          <span className="fn">{node.name}</span>
        </div>
        {open
          ? node.files?.map((f) => (
              <div
                key={f.path}
                className="n"
                role="button"
                tabIndex={0}
                style={{ paddingLeft: 10 + f.depth * 16 }}
                onClick={() => onSelectFile(node.skillId!, f.path)}
              >
                <Icon name="doc" />
                <span className="fn">{f.name}</span>
              </div>
            ))
          : null}
      </>
    );
  }
  return null;
}
