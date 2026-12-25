import { useMemo, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useAgents, useSession } from "../api/queries";
import { isSendingSetup, useFollowSetup, useSendingSetup, useSendSetup, useSetup, type Subject } from "../api/setup";
import { cjkSpace, type Agent, type SetupKind } from "../api/types";
import { Composer, type Shown } from "../conversation/Composer";
import { Conversation } from "../conversation/Conversation";
import { PaneHead, type PaneSpec } from "../frame/Page";
import { go, path } from "../frame/route";
import { useShell } from "../frame/shell";
import { OutputPane } from "../outputs/OutputPane";
import { BotModel, SessionModel } from "../models/SessionModel";
import { BotMark } from "../ui/marks";
import { ChangeCard } from "./ChangeCard";

const EXAMPLES: Record<SetupKind, string[]> = {
  bot: ["回复更简短，先说结论", "每个工作日 9:00 汇总前一天的进展", "检查指令，补上缺少的部分"],
  plugin: ["检查连接，修复异常", "说明所需的账号和权限"],
  skill: ["精简步骤", "补充失败时的处理方法", "写明适用场景"],
};

/** Where words for it wait, also before there is a conversation. */
export const setupDraft = (kind: SetupKind, id: string) => `setup:${kind}:${id}`;

export const setupPane = (kind: SetupKind, id: string): PaneSpec => ({ id: `setup:${kind}:${id}`, body: <SetupPane kind={kind} id={id} /> });

/** Who gets what is typed, where it is not the Bot of the page. */
export const SpokenTo = ({ bot }: { bot: Agent }) => (
  <span className="spoken">
    <BotMark bot={bot} />
    <span className="el">{bot.name}</span>
  </span>
);

/** The main Bot's conversation about one Bot, plugin or skill, with what it changed there. */
export function SetupPane({ kind, id }: Subject) {
  const shell = useShell();
  const { data: setup, isError } = useSetup({ kind, id });
  const qc = useQueryClient();
  const send = useSendSetup().mutateAsync;
  const starting = useSendingSetup({ kind, id });
  const main = useAgents().data?.items.find((b) => b.is_owner_assistant);
  const sessionId = setup?.session_id;
  const session = useSession(sessionId).data;
  useFollowSetup(sessionId);
  // The box is another one once there is a conversation: what is typed goes on in it.
  const [typing, setTyping] = useState(false);
  const [output, setOutput] = useState<string | null>(null);
  const [full, setFull] = useState(false);
  const changes = setup?.changes;
  const placed = useMemo(() => changes?.toReversed().map((c) => ({ id: c.id, at: c.at, body: <ChangeCard change={c} /> })), [changes]);

  const say = (text: string, shown: Shown = { text }) => send({ kind, id, text, shown });
  const label = "输入配置要求";
  const who = main ? <SpokenTo bot={main} /> : null;
  const sayExample = (text: string) => {
    if (!isSendingSetup(qc, { kind, id })) say(text).catch((error: unknown) => shell.failed(error, "发送失败，请重试"));
  };
  const examples = starting ? (
    <div className="work live" role="status">
      <span className="shim">{kind === "plugin" ? "检查中" : "思考中"}</span>
    </div>
  ) : (
    <div className="tries v">
      {EXAMPLES[kind].map((text) => (
        <button key={text} type="button" onClick={() => sayExample(text)}>
          {text}
        </button>
      ))}
    </div>
  );
  // Not on the conversation's own page: what is said there reaches the Bot without how the thing is now.
  if (output) return <OutputPane outputId={output} back={() => setOutput(null)} full={full} onFull={setFull} />;
  return (
    <div className="same" onFocus={(e) => setTyping(e.target.matches(".comp > textarea"))} onBlur={() => setTyping(false)}>
      <PaneHead title={main ? cjkSpace(`由${main.name}配置`) : ""} />
      {sessionId ? (
        <Conversation
          key={sessionId}
          sessionId={sessionId}
          beside
          open={{ output: setOutput, worker: (worker) => go(path("c", worker)) }}
          label={label}
          draft={setupDraft(kind, id)}
          autoFocus={typing}
          left={who}
          model={session ? <SessionModel session={session} /> : null}
          empty={examples}
          placed={placed}
          onSend={say}
        />
      ) : (
        <>
          <div className="pb">{isError ? <p className="none">加载失败</p> : setup ? examples : null}</div>
          <div className="pdock">
            <Composer draft={setupDraft(kind, id)} label={label} onSend={say} left={who} model={main ? <BotModel bot={main} /> : null} botId={main?.id} />
          </div>
        </>
      )}
    </div>
  );
}
