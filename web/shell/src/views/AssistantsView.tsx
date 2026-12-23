import type { ReactNode } from "react";
import { useAgents, useBindings, useMachines, usePlugins, useSessions, useWorkers } from "../api/queries";
import type { Agent, Worker } from "../api/types";
import { agentRef } from "../app/lookups";
import { modelLabel, workerDefault, workerSources } from "../app/modelChoice";
import { useShell } from "../app/shellContext";
import { Aic } from "../components/Avatar";
import type { MenuItem } from "../components/Menu";
import { Button, IconButton } from "../components/controls";
import { Icon } from "../icons";
import { BrandMark } from "../icons/brand";
import { useChannelIcon } from "../plugins/useChannelIcon";

/** `#/bots`: everyone who can be asked. A card starts a conversation with that assistant. */
export function AssistantsView() {
  const shell = useShell();
  const { data: agents } = useAgents();
  const { data: workers } = useWorkers();
  const coders = (workers?.items ?? []).filter((w) => w.enabled !== false);
  return (
    <div className="body" data-sk="bots">
      <div className="page">
        <div className="pagehead">
          <h1>助手</h1>
          <span className="sp" />
          <Button icon="plus" onClick={() => shell.go("newbot")}>
            新建助手
          </Button>
        </div>
        <h2 className="sect">日常</h2>
        <div className="assistants">
          {[...(agents?.items ?? [])]
            .sort((a, b) => a.order - b.order)
            .map((a) => (
              <BotCard key={a.id} agent={a} />
            ))}
        </div>
        <h2 className="sect">写代码</h2>
        {coders.length ? (
          <div className="assistants">
            {coders.map((w) => (
              <CoderCard key={w.id} worker={w} />
            ))}
          </div>
        ) : workers ? (
          <p className="rowsnote">
            还没有写代码的助手。
            <Button size="sm" onClick={() => shell.go("plug", new URLSearchParams({ kind: "worker" }))}>
              去连接一个
            </Button>
          </p>
        ) : null}
      </div>
    </div>
  );
}

/** How many of an assistant's conversations are at work, and how many wait for the owner. */
function useWorkload(actorId: string) {
  const { data } = useSessions();
  const mine = (data?.items ?? []).filter((s) => s.actor.id === actorId);
  return {
    running: mine.filter((s) => s.status === "running").length,
    waiting: mine.filter((s) => s.status === "waiting").length,
  };
}

function AssistantCard({
  id,
  mark,
  name,
  where,
  about,
  foot,
  menu,
}: {
  id: string;
  mark: ReactNode;
  name: string;
  where?: ReactNode;
  about?: string | null;
  foot?: ReactNode;
  menu: MenuItem[];
}) {
  const shell = useShell();
  const { running, waiting } = useWorkload(id);
  return (
    <div className="assistant">
      <div className="who">
        {mark}
        <span className="x">
          <button type="button" className="opens" onClick={() => shell.go("home", new URLSearchParams({ who: id }))}>
            {name}
          </button>
          <small>{where}</small>
        </span>
        {menu.length ? (
          <IconButton icon="more" label={`${name}的更多操作`} aria-haspopup="menu" onClick={(e) => shell.menu(e.currentTarget, menu)} />
        ) : null}
      </div>
      <p>{about}</p>
      <div className="foot">
        {foot}
        <span className="sp" />
        {waiting || running ? <span className={`st ${waiting ? "wait" : "run"}`} aria-hidden="true" /> : null}
        {waiting ? "等你答复" : running ? "正在做事" : "空闲"}
      </div>
    </div>
  );
}

function BotCard({ agent }: { agent: Agent }) {
  const shell = useShell();
  const { data: bindings } = useBindings();
  const iconOf = useChannelIcon();
  const chats = (bindings?.items ?? []).filter((b) => b.agent_id === agent.id && b.enabled !== false);
  const icons = [...new Set(chats.map((b) => iconOf(b.channel).replace(/-own$/, "")))];
  return (
    <AssistantCard
      id={agent.id}
      mark={<Aic actor={agentRef(agent)} size="xl" />}
      name={agent.name}
      where={shell.pro ? <span className="mono">{agent.model}</span> : chats.length ? `管着 ${chats.length} 处聊天` : "在这里用"}
      about={agent.description}
      foot={icons.map((name) => (
        <BrandMark key={name} name={name} />
      ))}
      menu={[
        { icon: <Icon name="edit" />, label: "编辑", onPick: () => shell.go(`editbot:${agent.id}`) },
        { icon: <Icon name="clock" />, label: "定时任务", onPick: () => shell.go(`newsched:${agent.id}`) },
        { icon: <Icon name="doc" />, label: "文件", onPick: () => shell.openAgentPane(agent.id) },
      ]}
    />
  );
}

function CoderCard({ worker }: { worker: Worker }) {
  const shell = useShell();
  const { data: machines } = useMachines();
  const { data: plugins } = usePlugins();
  const plugin = plugins?.items.find((p) => p.id === worker.plugin_id);
  // A machine lists the engines it was asked about; until then nothing is known.
  const known = (machines?.items ?? []).flatMap((m) => (m.workers ?? []).filter((i) => i.worker_id === worker.id).map((i) => ({ machine: m.name, on: i.state === "installed" })));
  const on = known.filter((k) => k.on).map((k) => k.machine);
  return (
    <AssistantCard
      id={worker.id}
      mark={<BrandMark name={worker.icon ?? worker.id} size="xl" />}
      name={worker.name}
      where={on.length ? on.join("、") : known.length ? "还没安装" : null}
      about={plugin?.desc}
      foot={modelLabel(workerSources([worker]), workerDefault(worker))}
      menu={
        plugin
          ? [{ icon: <Icon name="sliders" />, label: "默认模型和设置", onPick: () => shell.go("plug", new URLSearchParams({ id: plugin.id })) }]
          : []
      }
    />
  );
}
