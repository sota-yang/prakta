import { useState } from "react";
import { useCreateMachine, useMachines, useUpdateMachine } from "../api/queries";
import type { Machine } from "../api/types";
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
      <p className="lead">代码放在哪台机器上，写代码的就在哪台机器上跑。</p>
      <Card empty={machines ? "还没有机器。接入一台，才能在上面写代码。" : ""}>
        {machines?.map((m) => (
          <MachineRow key={m.id} machine={m} />
        ))}
      </Card>
      {joining ? <JoinMachine onClose={() => setJoining(false)} /> : null}
      {joining ? null : (
        <div className="acts mt">
          <Button icon="plus" onClick={() => setJoining(true)}>
            接入一台机器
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
    const filled = await shell.ask({
      title: m.name,
      fields: [
        { key: "name", title: "名字", type: "string", required: true },
        { key: "projects_root", title: "新项目放在哪", description: "这台机器上的目录", type: "string", required: true },
      ],
      values: { name: m.name, projects_root: m.projects_root ?? "" },
      confirm: "存好",
    });
    if (!filled) return;
    await update({ machineId: m.id, body: { name: String(filled.name).trim(), projects_root: String(filled.projects_root).trim() } }).catch(
      (error: unknown) => shell.failed(error, "没存上，请重试"),
    );
  };
  return (
    <Row
      title={m.name}
      about={[
        engines.map((w) => w.name ?? w.worker_id).join("、") || "还没装写代码的工具",
        m.project_count ? `${m.project_count} 个项目` : null,
        m.is_main ? "Prakta 在这台上" : null,
      ]
        .filter(Boolean)
        .join("，")}
    >
      <span className={online ? "v ok" : "v"}>
        {online ? "在线" : m.status === "connecting" ? "正在连接" : m.heartbeat_at ? `没连上，上次 ${shortWhen(m.heartbeat_at)}` : "没连上"}
      </span>
      <IconButton small icon="edit" label={`改${m.name}`} onClick={() => void change()} />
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
    create.mutate({ server_url: origin ?? undefined }, { onError: (error) => shell.failed(error, "没能生成命令，请重试") });
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(`${INSTALL_DAEMON}\n${command}`);
      shell.toast("复制好了");
    } catch {
      shell.toast("没能复制，选中命令自己复制");
    }
  };
  return (
    <>
      <Section title="接入一台机器" right={<IconButton small icon="close" label="收起" onClick={onClose} />} />
      <Card>
        <Row
          title="那台机器怎么找到这里"
          about={origin ? "Prakta 的地址，那台机器要能打开它" : <span className="bad">写成 http://主机:端口，后面不带路径，不能是 127.0.0.1</span>}
        >
          <input className="in wide mono" aria-label="Prakta 的地址" spellCheck={false} value={address} onChange={(e) => setAddress(e.target.value)} />
        </Row>
        {command ? (
          <div className="row tall">
            <span className="x">
              在那台机器上运行这两行
              <small>第一行在 Prakta 的代码目录里运行，装过就跳过。运行完会一直在后台连着，重启也会自己连上</small>
            </span>
            <pre className="code">{`${INSTALL_DAEMON}\n${command}`}</pre>
            <div className="acts">
              <Button icon="copy" onClick={() => void copy()}>
                复制
              </Button>
              <span className="mut inl">
                {here?.status === "online" ? (
                  "连上了"
                ) : (
                  <>
                    <span className="spin" />
                    在等它连上
                  </>
                )}
              </span>
            </div>
          </div>
        ) : (
          <Row title="在那台机器上运行一条命令" about="里面有一次性的密钥，只能用一次">
            <Button kind="pri" disabled={!origin} busy={create.isPending} onClick={make}>
              生成命令
            </Button>
          </Row>
        )}
      </Card>
    </>
  );
}
