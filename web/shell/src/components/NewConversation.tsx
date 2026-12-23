import { useRef, useState, type Ref } from "react";
import {
  useAgents,
  useCreateSession,
  useFetchSessionTarget,
  useGeneralSettings,
  useProjectBranches,
  useSessionTarget,
  useTree,
  useWorkers,
} from "../api/queries";
import type { Agent, Project, SessionTarget, Worker } from "../api/types";
import { useDraft } from "../app/drafts";
import { workspaceLabel } from "../app/conversationList";
import { agentRef, useMachinesInfo } from "../app/lookups";
import { workerDefault, workerSources, type ModelValue } from "../app/modelChoice";
import { BASE_WORKSPACE } from "../app/router";
import { useShell } from "../app/shellContext";
import { useSettled } from "../hooks/useSettled";
import { Icon } from "../icons";
import { AssistantModel } from "./AssistantModel";
import { Aic } from "./Avatar";
import { Composer, type ComposerHandle } from "./Composer";
import { ComposerAdds } from "./ComposerAdds";
import { ChevronDown } from "./controls";
import type { MenuItem } from "./Menu";
import { ModelButton } from "./ModelPicker";

export const NEW_TEXT = "new:text";
const NEW_CHOICE = "new:sel";
const AUTO = "auto";

/** What the owner has settled about the conversation to start; the rest is worked out. */
interface Choice {
  who: string;
  project: string | null;
  /** An existing branch; none starts a new one. */
  branch: string | null;
  /** What a new branch forks from, when not the project's default. */
  from: string | null;
  branchName: string;
  model: ModelValue | null;
  readOnly: boolean;
}

const UNDECIDED: Choice = { who: AUTO, project: null, branch: null, from: null, branchName: "", model: null, readOnly: false };

function linkedChoice(p: URLSearchParams): Choice | null {
  if (!["who", "project"].some((k) => p.get(k))) return null;
  return {
    ...UNDECIDED,
    who: p.get("who") ?? AUTO,
    project: p.get("project"),
    branch: p.get("branch"),
    from: p.get("from"),
    // The local checkout is read-only by itself; a branch picked instead is not.
    readOnly: p.get("readonly") === "1" && p.get("branch") !== BASE_WORKSPACE,
  };
}

function savedChoice(raw: string): Choice {
  try {
    return raw ? { ...UNDECIDED, ...(JSON.parse(raw) as Partial<Choice>) } : UNDECIDED;
  } catch {
    return UNDECIDED;
  }
}

const workerRef = (w: Worker) => ({ kind: "worker" as const, id: w.id, name: w.name, icon: w.icon ?? w.id });

/**
 * Says what to do and starts it. Who takes it is picked from the text unless
 * the owner picks; a coding agent also needs a project, and in pro mode its
 * branch and read-only can be set.
 */
export function NewConversation({ params, composerRef }: { params: URLSearchParams; composerRef: Ref<ComposerHandle> }) {
  const shell = useShell();
  const { data: agentData } = useAgents();
  const { data: workerData } = useWorkers();
  const { data: tree } = useTree();
  const { data: general } = useGeneralSettings();
  const machines = useMachinesInfo();
  const create = useCreateSession();
  const fetchTarget = useFetchSessionTarget();
  const [starting, setStarting] = useState(false);
  const projectRef = useRef<HTMLButtonElement>(null);
  const [text, setText] = useDraft(shell.drafts, NEW_TEXT);
  const [choice, setChoiceState] = useState(() => linkedChoice(params) ?? savedChoice(shell.drafts.get(NEW_CHOICE)));
  const choose = (next: Partial<Choice>) => {
    const all = { ...choice, ...next };
    setChoiceState(all);
    shell.drafts.set(NEW_CHOICE, JSON.stringify(all));
  };

  const agents = agentData?.items ?? [];
  const workers = (workerData?.items ?? []).filter((w) => w.enabled !== false);
  const assistant = agents.find((a) => a.is_owner_assistant) ?? agents[0];
  const coder = workers.find((w) => w.id === general?.default_coder) ?? workers[0];
  const auto = choice.who === AUTO;

  /** Who takes it: the owner's pick, else a project means coding, else what the text suggests. */
  const resolve = (suggested: SessionTarget | undefined): { agent?: Agent; worker?: Worker; project: string | null } => {
    if (!auto) {
      return {
        agent: agents.find((a) => a.id === choice.who),
        worker: workers.find((w) => w.id === choice.who),
        project: choice.project,
      };
    }
    const coding = (id: string | undefined) =>
      workers.find((w) => w.id === choice.model?.source) ?? workers.find((w) => w.id === id) ?? coder;
    if (choice.project) return { worker: coding(undefined), project: choice.project };
    if (suggested?.kind === "worker") return { worker: coding(suggested.id), project: suggested.project_id };
    return { agent: suggested ? agents.find((a) => a.id === suggested.id) : undefined, project: null };
  };
  const settled = useSettled(text.trim(), 800);
  const suggestion = useSessionTarget(auto && !choice.project ? settled : "");
  const { agent, worker, project: projectId } = resolve(text.trim() ? suggestion.data : undefined);

  const projects = [...(tree?.projects ?? []).map((x) => x.project), ...(tree?.quiet_projects ?? [])].filter(
    (x, i, all) => all.findIndex((y) => y.id === x.id) === i,
  );
  const project = projects.find((x) => x.id === projectId);
  const branches = useProjectBranches(worker ? projectId : null).data?.items ?? [];
  const rows = (tree?.projects.find((p) => p.project.id === projectId)?.branches ?? []).filter((b) => !b.workspace_gone && !b.main_checkout);
  const row = rows.find((b) => b.name === choice.branch);
  const inPlace = choice.branch === BASE_WORKSPACE;
  const readOnly = choice.readOnly || inPlace;

  const whoMenu = (el: HTMLElement) =>
    shell.menu(el, [
      { icon: <Icon name="auto" />, label: "自动", detail: "看你说的事，选一个合适的", checked: auto, onPick: () => choose({ who: AUTO }) },
      { group: "写代码" },
      ...workers.map((w) => ({
        icon: <Aic actor={workerRef(w)} />,
        label: w.name,
        checked: choice.who === w.id,
        onPick: () => choose({ who: w.id, model: choice.model?.source === w.id ? choice.model : null }),
      })),
      { group: "日常" },
      ...agents.map((a) => ({
        icon: <Aic actor={agentRef(a)} />,
        label: a.name,
        checked: choice.who === a.id,
        onPick: () => choose({ ...UNDECIDED, who: a.id }),
      })),
    ]);

  const projectMenu = (el: HTMLElement) => {
    const items: MenuItem[] = [];
    const byMachine = new Map<string, Project[]>();
    for (const p of projects) byMachine.set(p.machine_id ?? "", [...(byMachine.get(p.machine_id ?? "") ?? []), p]);
    const order = [...byMachine.keys()].sort((a, b) => Number(b === machines.mainId) - Number(a === machines.mainId));
    for (const m of order) {
      if (order.length > 1) items.push({ group: machines.name(m) ?? m });
      for (const p of byMachine.get(m)!) {
        items.push({
          icon: <Icon name="folder" />,
          label: p.id,
          checked: p.id === projectId,
          onPick: () => choose({ project: p.id, ...(p.id === choice.project ? {} : { branch: null, from: null, branchName: "" }) }),
        });
      }
    }
    if (choice.project && auto) items.push({ divider: true }, { label: "不指定项目", onPick: () => choose({ project: null, branch: null, from: null }) });
    items.push(
      { divider: true },
      { icon: <Icon name="plus" />, label: "添加项目", onPick: () => shell.go("new", new URLSearchParams({ mode: "project" })) },
    );
    shell.menu(el, items);
  };

  // Simple mode offers the work the sidebar lists, by its title; pro mode every branch, by name.
  const existing = shell.pro
    ? branches.filter((b) => b.name !== BASE_WORKSPACE).map((b) => ({ name: b.name, label: b.name }))
    : rows.filter((b) => b.sessions?.length || b.session).map((b) => ({ name: b.name, label: workspaceLabel(b) }));
  const branchMenu = (el: HTMLElement) => {
    const named = () => {
      const name = window.prompt("新分支的名字", choice.branchName)?.trim();
      if (name != null) choose({ branch: null, branchName: name });
    };
    shell.menu(el, [
      {
        icon: <Icon name="plus" />,
        label: "新分支",
        detail: choice.from ? `从 ${choice.from} 分出去` : undefined,
        checked: !choice.branch && !choice.branchName,
        onPick: () => choose({ branch: null, branchName: "" }),
      },
      { icon: <Icon name="edit" />, label: "新分支，自己起名", checked: !choice.branch && !!choice.branchName, onPick: named },
      { icon: <Icon name="folder" />, label: "本地代码", detail: "只读，不建分支", checked: inPlace, onPick: () => choose({ branch: BASE_WORKSPACE }) },
      ...(existing.length ? [{ group: shell.pro ? "接着已有的分支做" : "接着做" }] : []),
      ...existing.map((b) => ({
        icon: <Icon name="branch" />,
        label: b.label,
        mono: shell.pro,
        checked: choice.branch === b.name,
        onPick: () => choose({ branch: b.name }),
      })),
    ]);
  };
  const branchLabel = inPlace
    ? "本地代码"
    : choice.branch
      ? shell.pro
        ? choice.branch
        : `接着做「${row ? workspaceLabel(row) : choice.branch}」`
      : choice.branchName || (choice.from ? `新分支，从 ${choice.from} 分出` : "新分支");

  const askProject = () => {
    shell.toast("先选在哪个项目里做");
    requestAnimationFrame(() => projectRef.current && projectMenu(projectRef.current));
  };

  const start = async (prompt: string): Promise<boolean> => {
    let to = resolve(undefined);
    if (auto && !choice.project) {
      // The suggestion on screen may be for an earlier text; no answer means the owner's assistant takes it.
      to = resolve(await fetchTarget(prompt).catch(() => undefined));
      if (!to.worker && !to.agent) to = { agent: assistant, project: null };
    }
    if (to.agent) {
      const s = await create.mutateAsync({ kind: "conversation", agent_id: to.agent.id, prompt, task: true, read_only: false });
      shell.openSession(s.id);
      return true;
    }
    if (!to.worker) {
      shell.toast("还没有能写代码的助手，先到插件页连接一个");
      return false;
    }
    if (!to.project) {
      choose({ who: to.worker.id });
      askProject();
      return false;
    }
    const busy = inPlace ? [] : (row?.sessions ?? []).filter((s) => s.status === "running" || s.status === "waiting");
    if (busy.length && !window.confirm(`这个分支上还有 ${busy.length} 个对话在进行，同时改文件可能互相覆盖。仍要开始吗？`)) return false;
    const model = choice.model?.source === to.worker.id ? choice.model : workerDefault(to.worker);
    const s = await create.mutateAsync({
      kind: "worker",
      worker: to.worker.id,
      prompt,
      task: false,
      project_id: to.project,
      branch: choice.branch ? { mode: "existing", name: choice.branch } : { mode: "new", name: choice.branchName || null },
      base: choice.branch ? undefined : (choice.from ?? undefined),
      model: model?.model ?? null,
      effort: model?.effort ?? null,
      read_only: readOnly,
      in_place: inPlace,
      machine_id: projects.find((p) => p.id === to.project)?.machine_id ?? null,
    });
    shell.openSession(s.id);
    return true;
  };
  const submit = async (prompt: string) => {
    setStarting(true);
    try {
      const started = await start(prompt);
      if (started) shell.drafts.delete(NEW_CHOICE);
      return started;
    } catch {
      shell.toast("没能开始，写的内容还在");
      return false;
    } finally {
      setStarting(false);
    }
  };

  const sources = workerSources(workers);
  const who = worker ? workerRef(worker) : agent ? agentRef(agent) : undefined;
  return (
    <Composer
      big
      value={text}
      onChange={setText}
      onSend={submit}
      busy={starting}
      autoFocus={!shell.mobile}
      placeholder="说说要做什么"
      ariaLabel="开始"
      textareaRef={composerRef}
      left={
        <>
          <ComposerAdds
            files={worker && project ? { projectId: project.id, branch: choice.branch ?? BASE_WORKSPACE } : null}
            agentId={agent?.id}
            onInsert={(x) => setText(text && !/\s$/.test(text) ? `${text} ${x}` : `${text}${x}`)}
          />
          <button type="button" className="pick" aria-haspopup="menu" title="交给谁" onClick={(e) => whoMenu(e.currentTarget)}>
            {who ? <Aic actor={who} size="sm" /> : <Icon name="auto" />}
            <span className="el">{!who ? "自动选助手" : auto ? `自动 · ${who.name}` : who.name}</span>
            <ChevronDown />
          </button>
          {worker || choice.project ? (
            <button
              ref={projectRef}
              type="button"
              className={`pick${project ? "" : " unset"}`}
              aria-haspopup="menu"
              title="在哪个项目里做"
              onClick={(e) => projectMenu(e.currentTarget)}
            >
              <Icon name="folder" />
              <span className="el">{project?.id ?? "选择项目"}</span>
              <ChevronDown />
            </button>
          ) : null}
          {worker && project && (shell.pro || choice.branch || choice.from) ? (
            <button type="button" className="pick" aria-haspopup="menu" title="在哪个分支上做" onClick={(e) => branchMenu(e.currentTarget)}>
              <Icon name="branch" />
              <span className="el">{branchLabel}</span>
              <ChevronDown />
            </button>
          ) : null}
          {worker && (shell.pro || readOnly) ? (
            <button
              type="button"
              className={`pick${readOnly ? " on" : ""}`}
              aria-pressed={readOnly}
              disabled={inPlace}
              title="只看代码和给意见，不改文件"
              onClick={() => choose({ readOnly: !choice.readOnly })}
            >
              <Icon name="eye" />
              只读
            </button>
          ) : null}
        </>
      }
      bar={
        agent ? (
          <AssistantModel agent={agent} />
        ) : sources.length ? (
          <ModelButton
            sources={sources}
            value={choice.model && (!worker || choice.model.source === worker.id) ? choice.model : workerDefault(worker ?? coder)}
            tiers={general?.quick_tiers ?? []}
            note={worker ? undefined : "写代码时用它，日常的助手用各自的模型"}
            onChange={(model) => {
              const other = !auto && model.source !== choice.who ? workers.find((w) => w.id === model.source) : undefined;
              if (other) shell.toast(`改由 ${other.name} 来做`);
              choose({ model, ...(other ? { who: other.id } : {}) });
            }}
          />
        ) : null
      }
    />
  );
}
