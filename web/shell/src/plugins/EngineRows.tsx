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
  installed: "可用",
  available: "未安装",
  installing: "安装中",
  missing: "未安装",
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
    >
      {worker.models.length ? (
        <ModelPick
          engine={worker}
          value={{ model: worker.default_model }}
          onChange={({ model, effort }) =>
            void update({
              workerId: worker.id,
              body: { ...(model === undefined ? {} : { default_model: model ?? "" }), ...(effort === undefined ? {} : { default_effort: effort }) },
            }).catch((error: unknown) => shell.failed(error, "切换失败，请重试"))
          }
        />
      ) : (
        <span className="v">{worker.default_model || "暂无模型"}</span>
      )}
    </Row>
  );
}

/** On which machines a coding agent can run. */
export function EngineMachines({ plugin }: { plugin: PluginDetail }) {
  const installs = (plugin.installs ?? []).filter((i) => i.worker_id === plugin.worker?.id);
  return (
    <Section title="机器">
      <Card>
        {installs.map((i) => (
          <InstallRow key={i.machine_id} install={i} pluginId={plugin.id} />
        ))}
        {installs.length ? null : (
          <Row title="暂无机器">
            <Button onClick={() => go("set/machine")}>添加机器</Button>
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
      shell.toast(failed ? "安装失败，请查看该机器上的输出" : here ? "已升级" : "已安装");
    } catch (error) {
      shell.failed(error, "安装失败，机器可能离线");
    }
    void qc.invalidateQueries({ queryKey: qk.plugin(pluginId) });
  };
  const loggedOut = here && i.logged_in === false;
  return (
    <Row title={machine?.name ?? i.machine_id} about={i.version ? (newer ? `${i.version}，新版本 ${newer}` : i.version) : null}>
      <span className={here && !loggedOut ? "v ok" : offline || !here ? "v" : "v bad"}>
        {offline ? "离线" : loggedOut ? "未登录，请在该机器上登录" : STATES[i.state]}
      </span>
      {!offline && i.state !== "installing" && (!here || newer) ? (
        <Button busy={install.isPending} onClick={() => void run()}>
          {here ? "升级" : "安装"}
        </Button>
      ) : null}
    </Row>
  );
}
