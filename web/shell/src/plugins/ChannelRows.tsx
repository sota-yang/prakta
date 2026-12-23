import { useAgents, useBindings, useUnboundChats, useUpdateBinding } from "../api/queries";
import { useShell } from "../frame/shell";
import { go } from "../frame/route";
import { botPath } from "../bots/BotFrame";
import { Pick } from "../ui/controls";
import { BotMark } from "../ui/marks";
import { Card, Row, Section } from "../ui/rows";

/** Which Bot answers in each chat of one chat service. */
export function ChannelRows({ channel }: { channel: string }) {
  const shell = useShell();
  const bots = useAgents().data?.items ?? [];
  const rows = useBindings().data?.items.filter((b) => b.channel === channel && b.enabled !== false);
  const waiting = useUnboundChats().data?.items.filter((c) => c.channel === channel).length ?? 0;
  const update = useUpdateBinding().mutateAsync;
  return (
    <Section title="哪个聊天由谁回" about={waiting ? `还有 ${waiting} 个聊天没有 Bot，在 Bot 的「群和私聊」里添加` : undefined}>
      <Card empty={rows ? "还没有聊天。在群里 @ 它一下，或私聊它一句，再到某个 Bot 的「群和私聊」里添加。" : ""}>
        {(rows ?? []).map((b) => {
          const bot = bots.find((x) => x.id === b.agent_id);
          const own = b.match_type === "owner_dm";
          return (
            <Row
              key={b.id}
              title={own ? "你的私聊" : b.match || b.chat_title || b.chat_id}
              about={b.match_type === "group" && b.wake_mode === "mention" ? "@ 了才回" : "每条都回"}
            >
              <Pick
                label={`${own ? "你的私聊" : b.match}由谁回`}
                onOpen={(at) =>
                  shell.menu(at, [
                    ...bots.map((x) => ({
                      label: x.name,
                      icon: <BotMark bot={x} />,
                      on: x.id === b.agent_id,
                      run: () => void update({ bindingId: b.id, body: { agent_id: x.id } }).catch((e: unknown) => shell.failed(e)),
                    })),
                    "-",
                    { label: "看它在哪些聊天里", run: () => go(botPath(b.agent_id, "talk")) },
                  ])
                }
              >
                <BotMark bot={bot} />
                <span className="el">{bot?.name ?? "选一个"}</span>
              </Pick>
            </Row>
          );
        })}
      </Card>
    </Section>
  );
}
