import { useAgents, useBindings, useUnboundChats, useUpdateBinding } from "../api/queries";
import { cjkSpace } from "../api/types";
import { useShell } from "../frame/shell";
import { go } from "../frame/route";
import { botPath } from "../bots/BotFrame";
import { Pick } from "../ui/controls";
import { BotMark } from "../ui/marks";
import { Card, Row, Section } from "../ui/rows";

/** Which Bot answers in each chat of a chat service. */
export function ChannelRows({ channels }: { channels: readonly string[] }) {
  const shell = useShell();
  const bots = useAgents().data?.items ?? [];
  const rows = useBindings().data?.items.filter((b) => channels.includes(b.channel) && b.enabled !== false);
  const waiting = useUnboundChats().data?.items.filter((c) => channels.includes(c.channel)).length ?? 0;
  const update = useUpdateBinding().mutateAsync;
  return (
    <Section title="渠道" about={waiting ? `${waiting} 个会话未分配 Bot` : undefined}>
      <Card empty={rows ? "暂无会话。在群里 @ 机器人或向它发送私聊后，到 Bot 的「渠道」页添加。" : ""}>
        {(rows ?? []).map((b) => {
          const bot = bots.find((x) => x.id === b.agent_id);
          const own = b.match_type === "owner_dm";
          return (
            <Row
              key={b.id}
              title={own ? "本人私聊" : b.match || b.chat_title || b.chat_id}
              about={b.match_type === "group" && b.wake_mode === "mention" ? "仅回复 @ 消息" : "回复所有消息"}
            >
              <Pick
                label={cjkSpace(`${own ? "本人私聊" : b.match || b.chat_title}的 Bot`)}
                onOpen={(at) =>
                  shell.menu(at, [
                    ...bots.map((x) => ({
                      label: x.name,
                      icon: <BotMark bot={x} />,
                      on: x.id === b.agent_id,
                      run: () => void update({ bindingId: b.id, body: { agent_id: x.id } }).catch((e: unknown) => shell.failed(e)),
                    })),
                    "-",
                    { label: "查看渠道", run: () => go(botPath(b.agent_id, "talk")) },
                  ])
                }
              >
                <BotMark bot={bot} />
                <span className="el">{bot?.name ?? "未分配"}</span>
              </Pick>
            </Row>
          );
        })}
      </Card>
    </Section>
  );
}
