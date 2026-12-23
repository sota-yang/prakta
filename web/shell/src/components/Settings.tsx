import { useState } from "react";
import type { ProviderCreate } from "../api/types";
import { Icon } from "../icons";
import { Row, State } from "./Rows";
import { Button, Picker } from "./controls";

/** A value shown as a picker that turns into an input with 保存 / 取消 when clicked. */
export function InlineEdit({
  value,
  label,
  onSave,
}: {
  value: string;
  label: string;
  /** Resolves to an error message, or null once saved. */
  onSave: (v: string) => Promise<string | null>;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (!editing) {
    return (
      <Picker
        aria-label={`修改${label}`}
        onClick={() => {
          setDraft(value);
          setError(null);
          setEditing(true);
        }}
      >
        <span className="mono el">{value}</span>
      </Picker>
    );
  }
  return (
    <form
      className="inlineedit"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!draft.trim()) return;
        setBusy(true);
        const failed = await onSave(draft.trim());
        setBusy(false);
        if (failed) setError(failed);
        else setEditing(false);
      }}
      onKeyDown={(e) => e.key === "Escape" && setEditing(false)}
    >
      <input
        className="input mono"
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

/** The commands that join another machine, for an address the owner can correct. */
export function MachineJoin({
  joinCommand,
  joinToken,
  legacyJoinCommand,
  defaultServerUrl,
  joining,
  error,
  onCopy,
  onAskInstall,
}: {
  /** Server-provided command, used until the token lets the URL be edited locally. */
  joinCommand: string;
  joinToken?: string;
  /** Older servers only offered the one-line installer; keep it as an alternative. */
  legacyJoinCommand?: string;
  defaultServerUrl: string;
  joining?: boolean;
  error?: string;
  onCopy: (command: string) => void;
  /** Hands the command to an assistant; absent while there is none to ask. */
  onAskInstall?: (command: string) => void;
}) {
  const [serverUrl, setServerUrl] = useState(defaultServerUrl);
  const origin = externalServerOrigin(serverUrl);
  const command = joinToken ? (origin ? machineInstallCommand(origin, joinToken) : "") : joinCommand;
  const plainCommand = joinToken && origin ? machineJoinCommand(origin, joinToken) : "";
  const legacyCurl = legacyJoinCommand?.startsWith("curl ") ? legacyJoinCommand : "";
  if (error) return <p className="rowsnote errt">{error}</p>;
  return (
    <div className="rows joinmachine">
      <Row label="这台服务器的地址" about="那台机器要能打开它，127.0.0.1 不行">
        <input
          className="input mono"
          aria-label="服务器地址"
          value={serverUrl}
          spellCheck={false}
          onChange={(e) => setServerUrl(e.target.value)}
        />
      </Row>
      <div className="joincommand">
        {origin ? null : <p className="errt">填 http(s)://主机:端口，不要带路径。</p>}
        {command ? (
          <>
            <p>在那台机器上运行，会装好并一直在后台连着：</p>
            <pre className="mono">{command}</pre>
            <div className="fieldacts">
              <Button size="sm" onClick={() => onCopy(command)}>
                复制
              </Button>
              {onAskInstall ? (
                <Button size="sm" variant="quiet" onClick={() => onAskInstall(command)}>
                  让助手通过 SSH 去装
                </Button>
              ) : null}
            </div>
            {plainCommand ? (
              <details>
                <summary>只登记，在前台运行</summary>
                <pre className="mono">{plainCommand}</pre>
              </details>
            ) : null}
            {legacyCurl ? (
              <details>
                <summary>一键安装脚本</summary>
                <pre className="mono">{legacyCurl}</pre>
              </details>
            ) : null}
          </>
        ) : joining ? (
          <p className="dim">正在生成命令</p>
        ) : null}
      </div>
    </div>
  );
}

const PROVIDER_KINDS: Array<{ value: ProviderCreate["kind"]; label: string }> = [
  { value: "openai_compat", label: "OpenAI 兼容" },
  { value: "anthropic", label: "Anthropic" },
  { value: "openai_responses", label: "OpenAI Responses" },
];

/** Adds a model provider: its wire, address, key and models. */
export function ProviderForm({
  onCreate,
  onDone,
}: {
  /** Resolves to an error message, or null once the provider is added. */
  onCreate: (body: ProviderCreate) => Promise<string | null>;
  onDone: () => void;
}) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ProviderCreate["kind"]>("openai_compat");
  const [endpoint, setEndpoint] = useState("");
  const [key, setKey] = useState("");
  const [models, setModels] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  return (
    <form
      className="rows providerform"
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
      <Row label="名字">
        <input className="input" aria-label="名字" value={name} onChange={(e) => setName(e.target.value)} autoFocus />
      </Row>
      <Row label="接口">
        <select className="input" aria-label="接口" value={kind} onChange={(e) => setKind(e.target.value as ProviderCreate["kind"])}>
          {PROVIDER_KINDS.map((k) => (
            <option key={k.value} value={k.value}>
              {k.label}
            </option>
          ))}
        </select>
      </Row>
      <Row label="地址">
        <input className="input mono" aria-label="地址" placeholder="https://…/v1" value={endpoint} onChange={(e) => setEndpoint(e.target.value)} />
      </Row>
      <Row label="密钥">
        <input className="input mono" type="password" aria-label="密钥" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />
      </Row>
      <Row label="模型" about="几个模型名，用逗号或空格隔开">
        <input className="input mono" aria-label="模型" value={models} onChange={(e) => setModels(e.target.value)} />
      </Row>
      <div className="fieldacts">
        <Button type="submit" size="sm" variant="pri" disabled={busy || !name.trim()}>
          {busy ? "正在添加" : "添加"}
        </Button>
        <Button type="button" size="sm" variant="quiet" onClick={onDone}>
          取消
        </Button>
        {error ? <span className="errt">{error}</span> : null}
      </div>
    </form>
  );
}

const GOOD = new Set(["已连接", "已启用", "运行中", "正常", "成功", "在线", "是"]);
const BAD = new Set(["未连接", "失败", "异常", "已断开"]);

export function AboutRows({ rows }: { rows: Array<[string, string, string?]> }) {
  return (
    <div className="rows">
      {rows.filter(([, v, status]) => status || (v && v !== "—")).map(([k, v, status]) => (
        <Row key={k} label={k}>
          <span className="v mono">{v}</span>
          {status ? <State text={status} ok={GOOD.has(status)} bad={BAD.has(status)} /> : null}
        </Row>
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
