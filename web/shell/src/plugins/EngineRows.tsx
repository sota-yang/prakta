import { useQueryClient } from "@tanstack/react-query";
import { qk } from "../api/liveCache";
import { useInstallWorker, useMachines, useUpdateWorker } from "../api/queries";
import type { PluginDetail, Worker, WorkerInstall } from "../api/types";
import { go } from "../frame/route";
import { useShell } from "../frame/shell";
import { ModelPick } from "../models/ModelPick";
import { Button } from "../ui/controls";
import { PluginMark } from "../ui/marks";
import { Card, Row, Section } from "../ui/rows";

const STATES: Record<WorkerInstall["state"], string> = {
  installed: "能用",
  available: "没安装",
  installing: "正在安装",
  missing: "没安装",
  error: "检查失败",
};

/** The model a coding agent uses when a task does not say; `named` where several stand together. */
export function EngineModel({ worker, named }: { worker: Worker; named?: boolean }) {
  const shell = useShell();
  const update = useUpdateWorker().mutateAsync;
  return (
    <Row
      icon={named ? <PluginMark icon={worker.icon} id={worker.id} size="l" /> : undefined}
      title={named ? worker.name : "默认模型"}
      about={named ? undefined : "开任务时可以另外选"}
    >
      {worker.models.length ? (
        <ModelPick
          engine={worker}
          value={{}}
          onChange={(v) =>
            void update({
              workerId: worker.id,
              body: { ...(v.model ? { default_model: v.model } : {}), ...(v.effort ? { default_effort: v.effort } : {}) },
            }).catch((error: unknown) => shell.failed(error))
          }
        />
      ) : (
        <span className="v">{worker.default_model || "还没读到有哪些模型"}</span>
      )}
    </Row>
  );
}

/** On which machines a coding agent can run. */
export function EngineMachines({ plugin }: { plugin: PluginDetail }) {
  const installs = (plugin.installs ?? []).filter((i) => i.worker_id === plugin.worker?.id);
  return (
    <Section title="在哪台机器上">
      <Card>
        {installs.map((i) => (
          <InstallRow key={i.machine_id} install={i} pluginId={plugin.id} />
        ))}
        {installs.length ? null : (
          <Row title="还没有机器" about="接入一台放着代码的机器，才能在上面写代码">
            <Button onClick={() => go("set/machine")}>去接入</Button>
          </Row>
        )}
      </Card>
    </Section>
  );
}

function InstallRow({ install: i, pluginId }: { install: WorkerInstall; pluginId: string }) {
  const shell = useShell();
  const qc = useQueryClient();
  const machine = useMachines().data?.items.find((m) => m.id === i.machine_id);
  const install = useInstallWorker();
  const offline = i.state === "error" && /offline/i.test(i.status_text ?? "");
  const here = i.state === "installed";
  const newer = here && i.latest_version && i.latest_version !== i.version ? i.latest_version : null;
  const run = async () => {
    try {
      const now = await install.mutateAsync({ machineId: i.machine_id, workerId: i.worker_id, upgrade: here });
      const failed = !!(now as WorkerInstall).install_code;
      shell.toast(failed ? "安装命令出错了，看看那台机器上的输出" : here ? "已升级" : "装好了");
    } catch (error) {
      shell.failed(error, "没能运行安装命令，那台机器可能没连上");
    }
    void qc.invalidateQueries({ queryKey: qk.plugin(pluginId) });
  };
  const loggedOut = here && i.logged_in === false;
  return (
    <Row title={machine?.name ?? i.machine_id} about={i.version ? (newer ? `${i.version}，可以升级到 ${newer}` : i.version) : null}>
      <span className={here && !loggedOut ? "v ok" : offline || !here ? "v" : "v bad"}>
        {offline ? "没连上" : loggedOut ? "没登录，在那台机器上登录" : STATES[i.state]}
      </span>
      {!offline && i.state !== "installing" && (!here || newer) ? (
        <Button busy={install.isPending} onClick={() => void run()}>
          {here ? "升级" : "安装"}
        </Button>
      ) : null}
    </Row>
  );
}
