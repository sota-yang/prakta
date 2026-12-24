import { useState } from "react";
import { useCreateProject, useMachines, useRepoScan } from "../api/queries";
import type { ProjectCreate } from "../api/types";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { Icon } from "../icons";
import { Button, Pick } from "../ui/controls";
import { Dialog } from "../ui/Dialog";
import { useStillHere } from "../ui/useStillHere";
import { Card, Row } from "../ui/rows";
import { parseTarget, projectError, targetHint } from "./addTarget";

/** One input for a path, a git address or a new name, and the repositories found on that machine. */
export function AddProjectDialog({ onClose }: { onClose: () => void }) {
  const shell = useShell();
  const machines = useMachines().data?.items ?? [];
  const create = useCreateProject();
  const [machineId, setMachineId] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const machine = machines.find((m) => m.id === machineId) ?? machines.find((m) => m.is_main) ?? machines[0];
  const scan = useRepoScan(machine?.id);
  const target = parseTarget(text);
  const found = (scan.data?.items ?? []).filter((c) => !text.trim() || c.path.includes(text.trim()));

  // Fetching a repository can take minutes: the box may be closed meanwhile.
  const here = useStillHere();
  const add = async (body: Omit<ProjectCreate, "machine_id">) => {
    if (create.isPending) return;
    setError("");
    try {
      const project = await create.mutateAsync({ ...body, machine_id: machine?.id });
      if (!here()) return shell.toast(`「${project.id}」加上了`);
      onClose();
      go(path("r", project.id));
    } catch (e) {
      if (!here()) return shell.toast(projectError(e));
      setError(projectError(e));
    }
  };

  return (
    <Dialog label="添加项目" filled={!!text.trim()} onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (target && target.kind !== "bad") void add(target.body);
        }}
      >
        <h2>添加项目</h2>
        {machines.length > 1 ? (
          <Row title="在哪台机器上">
            <Pick
              label="机器"
              onOpen={(at) =>
                shell.menu(
                  at,
                  machines.map((m) => ({
                    label: m.name,
                    detail: m.status === "online" ? undefined : "没连上",
                    icon: <Icon name="server" />,
                    on: m.id === machine?.id,
                    run: () => setMachineId(m.id),
                  })),
                )
              }
            >
              <span className="el">{machine?.name}</span>
            </Pick>
          </Row>
        ) : null}
        <input
          className="in full"
          aria-label="项目的路径、git 地址或名字"
          placeholder="~/code/my-app"
          autoComplete="off"
          spellCheck={false}
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            setError("");
          }}
        />
        <p className={error || target?.kind === "bad" ? "bad" : undefined} role={error ? "alert" : undefined}>
          {error || targetHint(target, text, machine?.projects_root || "~/prakta-projects")}
        </p>
        {found.length ? (
          <Card className="mt found">
            {found.map((c) => (
              <button key={c.path} type="button" className="line" disabled={create.isPending} onClick={() => void add({ id: c.name, path: c.path })}>
                <Icon name="folder" />
                <span className="x">
                  <span className="el">{c.name}</span>
                  <small className="el mono">{c.path}</small>
                </span>
                <span className="mut">添加</span>
              </button>
            ))}
          </Card>
        ) : null}
        <div className="acts r">
          <Button size="md" onClick={onClose}>
            {create.isPending ? "先关上" : "取消"}
          </Button>
          <Button size="md" kind="pri" submit busy={create.isPending} disabled={!target || target.kind === "bad"}>
            添加
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
