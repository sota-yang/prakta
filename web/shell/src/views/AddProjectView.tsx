import { useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import { useCreateProject, useMachines, useRepoScan, useTree } from "../api/queries";
import type { Project, ProjectCreate, RepoCandidate } from "../api/types";
import { Button, Picker } from "../components/controls";
import { Icon } from "../icons";
import { useShell } from "../app/shellContext";

type Target =
  | { kind: "path" | "clone" | "new"; name: string; body: Omit<ProjectCreate, "machine_id"> }
  | { kind: "bad"; why: string };

const URL_RE = /^(https?:\/\/|ssh:\/\/|git:\/\/|git@)|\.git\/?$/;
const PATH_RE = /^(\/|~|\.{1,2}\/)/;
const NAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;

const lastPart = (s: string) => s.replace(/\/+$/, "").split("/").pop() ?? "";

/** What the one input means: an existing checkout, a repository to clone, or a new name. */
export function parseTarget(raw: string): Target | null {
  const text = raw.trim();
  if (!text) return null;
  if (URL_RE.test(text)) {
    const name = (lastPart(text).split(":").pop() ?? "").replace(/\.git$/, "") || "project";
    return { kind: "clone", name, body: { id: name, remote_url: text } };
  }
  if (PATH_RE.test(text)) {
    const name = lastPart(text);
    if (!name || name === "~" || name === "." || name === "..") return { kind: "bad", why: "请填写仓库根目录" };
    return { kind: "path", name, body: { id: name, path: text } };
  }
  if (NAME_RE.test(text)) return { kind: "new", name: text, body: { id: text } };
  return { kind: "bad", why: "路径以 / 或 ~ 开头；新项目的名字只用字母、数字、点、横线、下划线" };
}

/** A refusal from `POST /api/projects` in words. */
export function projectError(e: unknown): { title: string; detail?: string } {
  if (!(e instanceof ApiError)) return { title: "添加失败，请重试" };
  const msg = e.message;
  if (e.code === "machine_offline" || e.status === 503) return { title: "该机器的 Daemon 未连接，连接后再添加" };
  if (e.code === "conflict") return { title: "该目录已存在或已添加过", detail: msg };
  if (/does not exist/.test(msg)) return { title: "这个目录不存在", detail: msg };
  if (/not a git repository/.test(msg)) return { title: "这个目录不是 git 仓库", detail: msg };
  if (/needs a name/.test(msg)) return { title: "请输入新项目名称" };
  if (e.code === "not_found") return { title: "找不到该机器", detail: msg };
  if (e.code === "git_failed") return { title: "git 执行失败", detail: msg };
  return { title: "添加失败", detail: msg };
}

function ago(at: string | null | undefined): string {
  if (!at) return "暂无提交";
  const days = Math.floor((Date.now() - Date.parse(at)) / 86_400_000);
  if (Number.isNaN(days)) return "";
  if (days <= 0) return "今天有提交";
  if (days < 30) return `${days} 天前有提交`;
  if (days < 365) return `${Math.floor(days / 30)} 个月前有提交`;
  return `${Math.floor(days / 365)} 年前有提交`;
}

/**
 * 加项目: one input that takes a path, a git URL or a new name, on a chosen
 * machine, plus the repositories found on that machine to tick.
 */
export function AddProjectView() {
  const shell = useShell();
  const { data: machinesData } = useMachines();
  const { data: tree } = useTree();
  const create = useCreateProject();
  const machines = machinesData?.items ?? [];
  const [machineId, setMachineId] = useState<string | null>(null);
  const machine = machines.find((m) => m.id === machineId) ?? machines.find((m) => m.is_main) ?? machines[0];
  const scan = useRepoScan(machine?.id);
  const [text, setText] = useState("");
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [error, setError] = useState<{ title: string; detail?: string } | null>(null);
  const [added, setAdded] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const target = parseTarget(text);
  const root = machine?.projects_root || "~/prakta-projects";
  const hint =
    !target
      ? "输入已有仓库的路径直接使用；输入 git 地址则克隆；只输入名称则新建空仓库"
      : target.kind === "bad"
        ? target.why
        : target.kind === "path"
          ? `添加 ${text.trim()}（原地使用）`
          : target.kind === "clone"
            ? `克隆到 ${root}/${target.name}`
            : `在 ${root}/${target.name} 新建一个空仓库`;

  const add = async (body: Omit<ProjectCreate, "machine_id">): Promise<Project | null> => {
    try {
      return await create.mutateAsync({ ...body, machine_id: machine?.id });
    } catch (e) {
      setError(projectError(e));
      return null;
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!target || target.kind === "bad" || busy) return;
    setBusy(true);
    setError(null);
    const p = await add(target.body);
    setBusy(false);
    if (!p) return;
    setText("");
    shell.showQuietProjects();
    shell.toast(`已添加「${p.id}」`);
    // Straight on to the first worker in it.
    shell.go("new", new URLSearchParams({ project: p.id }));
  };

  const addTicked = async () => {
    const picks = (scan.data?.items ?? []).filter((c) => ticked.has(c.path));
    if (!picks.length || busy) return;
    setBusy(true);
    setError(null);
    const done: string[] = [];
    for (const c of picks) {
      const p = await add({ id: c.name, path: c.path });
      if (!p) break;
      done.push(p.id);
    }
    setBusy(false);
    setTicked(new Set());
    if (done.length) {
      shell.showQuietProjects();
      setAdded((a) => [...a, ...done]);
    }
  };

  const askAssistant = () => {
    const main = tree?.agents.find((a) => a.agent.is_owner_assistant)?.agent.dm_session_id;
    if (!main) return;
    shell.drafts.set(`s:${main}:main`, "添加项目：");
    shell.openSession(main);
  };

  const pickMachine = (el: HTMLElement) =>
    shell.menu(
      el,
      machines.map((m) => ({
        icon: <Icon name="server" />,
        label: m.name,
        right: m.status === "online" ? undefined : "未连接",
        checked: m.id === machine?.id,
        onPick: () => {
          setMachineId(m.id);
          setTicked(new Set());
          setError(null);
        },
      })),
    );

  const candidates = scan.data?.items ?? [];
  const toggle = (c: RepoCandidate) =>
    setTicked((s) => {
      const next = new Set(s);
      if (next.has(c.path)) next.delete(c.path);
      else next.add(c.path);
      return next;
    });

  return (
    <div className="body" data-sk="new:project">
      <div className="newv addp">
        <h1>添加项目</h1>
        <form className="comp" onSubmit={(e) => void submit(e)}>
          <div className="box">
            <input
              className="addp-in mono"
              aria-label="项目的路径、git 地址或名字"
              placeholder="~/code/relaydesk、git@github.com:me/x.git 或 new-thing"
              autoFocus
              autoComplete="off"
              spellCheck={false}
              value={text}
              onChange={(e) => {
                setText(e.target.value);
                setError(null);
              }}
            />
            <div className="bar">
              {machines.length > 1 ? (
                <Picker selected onClick={(e) => pickMachine(e.currentTarget)} aria-label="机器">
                  <Icon name="server" />
                  {machine?.name}
                </Picker>
              ) : null}
              <span className={`addp-hint${target?.kind === "bad" ? " errt" : ""}`}>{hint}</span>
              <span className="sp" />
              <Button type="submit" size="sm" variant="pri" disabled={!target || target.kind === "bad" || busy}>
                {busy ? "添加中…" : "添加"}
              </Button>
            </div>
          </div>
        </form>
        {error ? (
          <div className="addp-err" role="alert">
            <span className="errt">{error.title}</span>
            {error.detail ? <span className="mono d">{error.detail}</span> : null}
          </div>
        ) : null}
        <div className="recent addp-found">
          <div className="addp-sh">
            <span>{machine ? `${machine.name} 上找到的仓库` : "找到的仓库"}</span>
            <span className="sp" />
            {ticked.size ? (
              <Button size="sm" onClick={() => void addTicked()} disabled={busy}>
                加上勾的 {ticked.size} 个
              </Button>
            ) : null}
          </div>
          {added.length ? <div className="okt addp-ok">已添加：{added.join("、")}</div> : null}
          {scan.isPending && machine ? <div className="d">查找中…</div> : null}
          {scan.isError ? <div className="d">{projectError(scan.error).title}</div> : null}
          {scan.data && !candidates.length ? <div className="d">主目录中没有未添加的 git 仓库</div> : null}
          {candidates.map((c) => (
            <label key={c.path} className="srow addp-row">
              <input type="checkbox" checked={ticked.has(c.path)} onChange={() => toggle(c)} />
              <b className="mono">{c.name}</b>
              <span className="mono d">{c.parent ?? c.path}</span>
              <span className="sp" />
              <span className="d">{ago(c.last_commit_at)}</span>
            </label>
          ))}
        </div>
        <div className="recent addp-alt">
          <button type="button" className="gbtn" onClick={askAssistant}>
            <Icon name="edit" />
            或交给我的助理
          </button>
        </div>
      </div>
    </div>
  );
}
