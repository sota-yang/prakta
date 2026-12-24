import { useState } from "react";
import { useCreateMachine, useMachines, useUpdateMachine } from "../api/queries";
import { cjkSpace, type Machine } from "../api/types";
import { useShell } from "../frame/shell";
import { Button, IconButton } from "../ui/controls";
import { Card, Row, Section } from "../ui/rows";
import { shortWhen } from "../ui/when";
import { INSTALL_DAEMON, installCommand, serverOrigin } from "./machineCommand";

/** The machines code lies on and Workers run on. */
export function MachinesPart() {
  const machines = useMachines().data?.items;
  const [joining, setJoining] = useState(false);
  return (
    <>
      <Card empty={machines ? "暂无机器" : ""}>
        {machines?.map((m) => (
          <MachineRow key={m.id} machine={m} />
        ))}
      </Card>
      {joining ? <JoinMachine onClose={() => setJoining(false)} /> : null}
      {joining ? null : (
        <div className="acts mt">
          <Button icon="plus" onClick={() => setJoining(true)}>
            添加机器
          </Button>
        </div>
      )}
    </>
  );
}

function MachineRow({ machine: m }: { machine: Machine }) {
  const shell = useShell();
  const update = useUpdateMachine().mutateAsync;
  const engines = (m.workers ?? []).filter((w) => w.state === "installed");
  const online = m.status === "online";
  const change = async () => {
    await shell.ask({
      title: m.name,
      fields: [
        { key: "name", title: "名称", type: "string", required: true },
        { key: "projects_root", title: "项目目录", description: "新项目的存放位置", type: "string", required: true },
      ],
      values: { name: m.name, projects_root: m.projects_root ?? "" },
      confirm: "保存",
      failed: "保存失败，请重试",
      submit: ({ name, projects_root }) =>
        update({ machineId: m.id, body: { name: String(name).trim(), projects_root: String(projects_root).trim() } }),
    });
  };
  return (
    <Row
      title={m.name}
      about={[
        engines.map((w) => w.name ?? w.worker_id).join("、") || "未安装编码 Agent",
        m.project_count ? `${m.project_count} 个项目` : null,
        m.is_main ? "主机器" : null,
      ]
        .filter(Boolean)
        .join("，")}
    >
      <span className={online ? "v ok" : "v"}>
        {online ? "在线" : m.status === "connecting" ? "连接中" : m.heartbeat_at ? `离线，上次在线 ${shortWhen(m.heartbeat_at)}` : "离线"}
      </span>
      <IconButton small icon="edit" label={cjkSpace(`编辑${m.name}`)} onClick={() => void change()} />
    </Row>
  );
}

/** The command that joins a machine; it waits here until the machine shows up. */
function JoinMachine({ onClose }: { onClose: () => void }) {
  const shell = useShell();
  const machines = useMachines().data?.items;
  const [address, setAddress] = useState(window.location.origin);
  const create = useCreateMachine();
  const origin = serverOrigin(address);
  const token = create.data?.join_token;
  const command = token && origin ? installCommand(origin, token) : "";
  const here = machines?.find((m) => m.id === create.data?.id);
  const make = () =>
    create.mutate({ server_url: origin ?? undefined }, { onError: (error) => shell.failed(error, "生成命令失败，请重试") });
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(`${INSTALL_DAEMON}\n${command}`);
      shell.toast("已复制");
    } catch {
      shell.toast("复制失败，请手动选择");
    }
  };
  return (
    <>
      <Section title="添加机器" right={<IconButton small icon="close" label="收起" onClick={onClose} />} />
      <Card>
        <Row
          title="Prakta 地址"
          about={origin ? "该机器需能访问此地址" : <span className="bad">格式为 http://主机:端口，不含路径，不能是 127.0.0.1</span>}
        >
          <input className="in wide mono" aria-label="Prakta 地址" spellCheck={false} value={address} onChange={(e) => setAddress(e.target.value)} />
        </Row>
        {command ? (
          <div className="row tall">
            <span className="x">
              在该机器上运行以下命令
              <small>第一行在 Prakta 代码目录中运行，已安装可跳过</small>
            </span>
            <pre className="code">{`${INSTALL_DAEMON}\n${command}`}</pre>
            <div className="acts">
              <Button icon="copy" onClick={() => void copy()}>
                复制
              </Button>
              <span className="mut inl">
                {here?.status === "online" ? (
                  "已连接"
                ) : (
                  <>
                    <span className="spin" />
                    等待连接
                  </>
                )}
              </span>
            </div>
          </div>
        ) : (
          <Row title="安装命令" about="包含一次性密钥，仅可使用一次">
            <Button kind="pri" disabled={!origin} busy={create.isPending} onClick={make}>
              生成命令
            </Button>
          </Row>
        )}
      </Card>
    </>
  );
}
