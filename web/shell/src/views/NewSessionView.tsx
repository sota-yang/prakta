import { useEffect, useRef, useState } from "react";
import {
  useAgents,
  useCreateSession,
  useGeneralSettings,
  useProjectBranches,
  useTree,
  useWorkers,
} from "../api/queries";
import type { ActorRef, Project, Worker } from "../api/types";
import { Aic } from "../components/Avatar";
import type { MenuItem } from "../components/Menu";
import { EFFORT_LABEL, NewView, type Effort, type NewSelection } from "../components/NewView";
import { Icon } from "../icons";
import { agentRef, useMachinesInfo } from "../app/lookups";
import { useShell } from "../app/shellContext";
import { useDraft } from "../app/drafts";

const EFFORTS: Effort[] = ["low", "medium", "high"];

function defaultSel(p: URLSearchParams): NewSelection {
  return {
    who: p.get("who") ?? "",
    project: p.get("project"),
    branch: p.get("branch"),
    newBranch: "",
    model: p.get("model"),
    effort: (p.get("effort") as Effort | null) ?? null,
    readOnly: p.get("readonly") === "1",
  };
}

/** The model a worker starts with unless another is picked: its default when the engine lists it. */
export function workerModel(worker: Worker | undefined, picked: string | null): string | null {
  const choices = worker?.model_choices ?? [];
  if (picked && choices.includes(picked)) return picked;
  if (worker?.default_model && choices.includes(worker.default_model)) return worker.default_model;
  return choices[0] ?? null;
}

/** 新的: start an agent conversation or a worker on a project branch. */
export function NewSessionView() {
  const shell = useShell();
  const agents = useAgents();
  const workers = useWorkers();
  const tree = useTree();
  const general = useGeneralSettings();
  const machines = useMachinesInfo();
  const create = useCreateSession();
  const p = shell.params;
  const whereRef = useRef<HTMLButtonElement>(null);
  const [newText, setNewText] = useDraft(shell.drafts, "new:text");
  const [sel, setSel] = useState<NewSelection>(() => {
    // Restore a draft the owner started before switching tabs; URL params
    // (tree "+" deep links) take precedence on a fresh deep link.
    if (!p.get("who") && !p.get("project")) {
      try {
        const saved = JSON.parse(shell.drafts.get("new:sel") || "null") as NewSelection | null;
        if (saved && typeof saved === "object") return { ...defaultSel(p), ...saved };
      } catch {
        /* ignore malformed draft */
      }
    }
    return defaultSel(p);
  });
  useEffect(() => {
    shell.drafts.set("new:sel", JSON.stringify(sel));
  }, [sel, shell.drafts]);

  const link = p.toString();
  const [handledLink, setHandledLink] = useState(link);
  if (link !== handledLink) {
    setHandledLink(link);
    if (p.get("who") || p.get("project")) setSel(defaultSel(p));
  }

  const agentList = agents.data?.items ?? [];
  const workerList = workers.data?.items ?? [];
  const assistant = agentList.find((a) => a.is_owner_assistant) ?? agentList[0];
  // A project picked first (tree "+", idle branch) means a worker: the owner's default coder.
  const coder = workerList.find((w) => w.id === general.data?.default_coder) ?? workerList[0];
  const whoId = sel.who || (sel.project ? coder?.id : assistant?.id) || "";
  const agent = agentList.find((a) => a.id === whoId);
  const worker = workerList.find((w) => w.id === whoId);
  const who: ActorRef | undefined = worker
    ? { kind: "worker", id: worker.id, name: worker.name, icon: worker.icon ?? worker.id }
    : agent
      ? agentRef(agent)
      : undefined;

  const projects: Project[] = [
    ...(tree.data?.projects ?? []).map((x) => x.project),
    ...(tree.data?.quiet_projects ?? []),
  ].filter((x, i, all) => all.findIndex((y) => y.id === x.id) === i);
  const project = projects.find((x) => x.id === sel.project);
  const branches = useProjectBranches(worker ? sel.project : null).data?.items ?? [];
  const model = workerModel(worker, sel.model);

  const whereMenu = (el: HTMLElement) => {
    const items: MenuItem[] = [];
    const byMachine = new Map<string, Project[]>();
    for (const pr of projects) {
      const k = pr.machine_id ?? "";
      byMachine.set(k, [...(byMachine.get(k) ?? []), pr]);
    }
    const order = [...byMachine.keys()].sort((a, b) => (a === machines.mainId ? -1 : b === machines.mainId ? 1 : 0));
    for (const m of order) {
      items.push({ group: `${machines.name(m) ?? m} 上的项目` });
      for (const pr of byMachine.get(m) ?? []) {
        items.push({
          icon: <Icon name="folder" />,
          label: pr.id,
          checked: sel.project === pr.id,
          onPick: () => setSel((s) => ({ ...s, project: pr.id, branch: null })),
        });
      }
    }
    items.push({ group: " " }, {
      icon: <Icon name="plus" />,
      label: "添加项目…",
      onPick: () => shell.go("new", new URLSearchParams({ mode: "project" })),
    });
    shell.menu(el, items);
  };

  const branchMenu = (el: HTMLElement) => {
    shell.menu(el, [
      {
        icon: <Icon name="plus" />,
        label: "新建分支",
        checked: !sel.branch,
        onPick: () => setSel((s) => ({ ...s, branch: null })),
      },
      ...(branches.length ? [{ group: "已有的分支" }] : []),
      ...branches.map((b) => ({
        icon: <Icon name="branch" />,
        label: b.name,
        mono: true,
        right: b.listed_as === "live" ? "运行中" : undefined,
        checked: sel.branch === b.name,
        onPick: () => setSel((s) => ({ ...s, branch: b.name })),
      })),
    ]);
  };

  const whoMenu = (el: HTMLElement) => {
    const items: MenuItem[] = [
      { group: "Bot" },
      ...agentList.map((a) => ({
        icon: <Aic actor={agentRef(a)} size="sm" />,
        label: a.name,
        checked: whoId === a.id,
        onPick: () => setSel((s) => ({ ...s, who: a.id, project: null, branch: null, model: null, effort: null })),
      })),
      { group: "编码 Agent" },
      ...workerList.map((w) => ({
        icon: <Aic actor={{ kind: "worker", id: w.id, name: w.name, icon: w.icon ?? w.id }} size="sm" />,
        label: w.name,
        right: workerModel(w, null) ?? undefined,
        checked: whoId === w.id,
        onPick: () => {
          setSel((s) => ({ ...s, who: w.id, model: null, effort: null }));
          // Straight on to the project: a worker always works in one.
          if (!sel.project) {
            requestAnimationFrame(() => {
              if (whereRef.current) whereMenu(whereRef.current);
            });
          }
        },
      })),
    ];
    shell.menu(el, items);
  };

  const modelMenu = (el: HTMLElement) => {
    if (!worker) return;
    shell.menu(
      el,
      (worker.model_choices ?? []).map((m) => ({
        label: m,
        mono: true,
        checked: m === model,
        onPick: () => setSel((s) => ({ ...s, model: m })),
      })),
    );
  };

  const effortMenu = (el: HTMLElement) => {
    if (!worker) return;
    const current = sel.effort ?? (worker.default_effort as Effort | null) ?? "high";
    shell.menu(
      el,
      EFFORTS.filter((e) => (worker.effort_choices ?? EFFORTS).includes(e)).map((e) => ({
        label: EFFORT_LABEL[e],
        checked: current === e,
        onPick: () => setSel((s) => ({ ...s, effort: e })),
      })),
    );
  };

  const submit = async (text: string): Promise<boolean> => {
    if (agent) {
      // New always opens a fresh task with its own context; the permanent DM
      // (shared with the channels) is the agent row in the sidebar.
      try {
        const s = await create.mutateAsync({
          kind: "conversation",
          agent_id: agent.id,
          prompt: text,
          task: true,
          read_only: false,
        });
        shell.closeTab("new");
        shell.openSession(s.id);
        return true;
      } catch {
        shell.toast("启动失败，草稿已保留");
        return false;
      }
    }
    if (!worker) return false;
    if (!sel.project) {
      shell.toast("请先选择项目");
      if (whereRef.current) whereMenu(whereRef.current);
      return false;
    }
    try {
      const s = await create.mutateAsync({
        kind: "worker",
        worker: worker.id,
        prompt: text,
        task: false,
        project_id: sel.project,
        branch: sel.branch ? { mode: "existing", name: sel.branch } : { mode: "new", name: sel.newBranch.trim() || null },
        model,
        effort: sel.effort ?? null,
        read_only: sel.readOnly,
        machine_id: project?.machine_id ?? null,
      });
      shell.closeTab("new");
      shell.openSession(s.id);
      return true;
    } catch {
      shell.toast("启动失败，草稿已保留");
      return false;
    }
  };

  return (
    <div className="body" data-sk="new">
      <NewView
        selection={sel}
        who={who}
        model={model}
        defaultEffort={(worker?.default_effort as Effort | null) ?? null}
        hasEffort={!!worker && (worker.effort_choices ?? []).length > 0}
        machineTag={project && project.machine_id && project.machine_id !== machines.mainId ? (project.machine_name ?? undefined) : undefined}
        whereRef={whereRef}
        onPickWho={whoMenu}
        onPickWhere={whereMenu}
        onPickBranch={branchMenu}
        onNewBranch={(name) => setSel((s) => ({ ...s, newBranch: name }))}
        onPickModel={(worker?.model_choices ?? []).length ? modelMenu : undefined}
        onPickEffort={effortMenu}
        onToggleReadOnly={() => setSel((s) => ({ ...s, readOnly: !s.readOnly }))}
        text={newText}
        onTextChange={setNewText}
        onSubmit={submit}
      />
    </div>
  );
}
