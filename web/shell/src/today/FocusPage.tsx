import { useState } from "react";
import { useAgents, useOpenAsks, useSendMessage, useSessionEntries } from "../api/queries";
import { useFollowedTasks } from "../api/tasks";
import type { Ask } from "../api/types";
import { AskCard } from "../asks/AskCard";
import { useAnswer } from "../asks/useAnswer";
import { Composer } from "../conversation/Composer";
import { Page } from "../frame/Page";
import { go, path } from "../frame/route";
import { Icon } from "../icons";
import { WorkerRows } from "../tasks/WorkerRows";
import { Button } from "../ui/controls";
import { Markdown } from "../ui/Markdown";
import { BotMark } from "../ui/marks";
import { Card } from "../ui/rows";

/** One question on the screen at a time, with what is needed to answer it. */
export function FocusPage() {
  const asks = useOpenAsks().data?.items;
  const [skipped, setSkipped] = useState<string[]>([]);
  if (!asks) return <Page>{null}</Page>;
  // Skipped ones come round again after the others.
  const line = [...asks].sort((a, b) => skipped.indexOf(a.id) - skipped.indexOf(b.id));
  const ask = line[0];
  if (!ask) {
    return (
      <Page>
        <div className="page center">
          <span className="bigtick">
            <Icon name="tick" />
          </span>
          <h1>暂无待确认</h1>
          <div className="tries">
            <Button kind="pri" onClick={() => go("")}>
              返回今天
            </Button>
          </div>
        </div>
      </Page>
    );
  }
  return (
    <Page scroll={false}>
      <div className="fc" key={ask.id}>
        <div className="fbar">
          <span className="hint">剩余 {asks.length} 项</span>
          <span className="sp" />
          {asks.length > 1 ? (
            <Button kind="quiet" onClick={() => setSkipped((ids) => [...ids.filter((id) => id !== ask.id), ask.id])}>
              跳过
            </Button>
          ) : null}
          <Button kind="quiet" onClick={() => go(path("c", ask.session_id))}>
            打开对话
          </Button>
        </div>
        <Asked ask={ask} />
      </div>
    </Page>
  );
}

const LAST = 2;

function Asked({ ask }: { ask: Ask }) {
  const task = useFollowedTasks().data?.items.find((t) => t.id === ask.thing_id);
  const bots = useAgents().data?.items;
  const said = useSessionEntries(ask.session_id).data;
  const send = useSendMessage().mutateAsync;
  const { give } = useAnswer();
  const bot = bots?.find((b) => b.id === (task?.bot_id ?? ask.chain?.find((a) => a.kind === "agent")?.id));
  const last = (said ?? []).filter((e) => e.kind === "message" && e.text && e.speaker.kind !== "owner").slice(-LAST);
  return (
    <div className="fcol">
      <div className="fh">
        <BotMark bot={bot} size="l" />
        <div className="x">
          <h1>{task?.title ?? ask.title ?? bot?.name}</h1>
          {task?.goal && task.goal !== task.title ? <small>{task.goal}</small> : null}
        </div>
      </div>
      {task?.workers.length ? (
        <Card>
          <WorkerRows workers={task.workers} onOpen={(w) => go(`${path("t", task.id)}?open=${encodeURIComponent(`w:${w.id}`)}`)} />
        </Card>
      ) : last.length ? (
        <div className="last">
          {last.map((e) => (
            <Markdown key={e.id} text={e.text!} />
          ))}
        </div>
      ) : null}
      <AskCard ask={ask} />
      <Composer
        draft={`ask:${ask.id}`}
        picturesFor={ask.session_id}
        label="输入回复"
        onSend={(text) => (ask.allow_text ? give(ask, { text }) : send({ sessionId: ask.session_id, text }))}
      />
    </div>
  );
}
