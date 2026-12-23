import {
  useAgents,
  useBindings,
  useChannels,
  useCreateBinding,
  useGeneralSettings,
  useUnboundChats,
  useUpdateBinding,
} from "../api/queries";
import { clock, type ActorRef, type UnboundChat } from "../api/types";
import { Aic } from "../components/Avatar";
import type { MenuItem } from "../components/Menu";
import { Row } from "../components/Rows";
import { Picker } from "../components/controls";
import { agentRef } from "../app/lookups";
import { useShell } from "../app/shellContext";
import { useState } from "react";

type Wake = "every_message" | "mention";
const WAKE: Record<Wake, string> = { every_message: "每条都回", mention: "@ 了才回" };

function chatName(c: UnboundChat): string {
  return c.chat_kind === "group"
    ? `群「${c.chat_title || c.chat_id}」`
    : `跟 ${c.chat_title || c.last_sender_name || c.chat_id} 的私聊`;
}

/**
 * 谁来回复: which assistant answers each chat of a channel and, in groups,
 * when; chats that wrote but have nobody yet; and who takes the rest.
 */
export function ChannelReplies({ channel }: { channel: string }) {
  const shell = useShell();
  const { data: bindingsData } = useBindings();
  const { data: unboundData } = useUnboundChats();
  const { data: general } = useGeneralSettings();
  const { data: channels } = useChannels();
  const { data: agentsData } = useAgents();
  const update = useUpdateBinding();
  const create = useCreateBinding();
  const [wakes, setWakes] = useState<Record<string, Wake>>({});
  const agents = (agentsData?.items ?? []).map(agentRef);
  const bindings = (bindingsData?.items ?? []).filter((b) => b.channel === channel);
  const unbound = (unboundData?.items ?? []).filter((c) => c.channel === channel);
  const agentOf = (id: string): ActorRef => agents.find((a) => a.id === id) ?? { kind: "agent", id, name: id };
  // An own-account channel answers only what is listed.
  const takesRest = channels?.items.find((c) => c.id === channel)?.fallback_agent_applies !== false;
  const rest = takesRest && general?.fallback_agent ? agentOf(general.fallback_agent) : undefined;

  const change = (bindingId: string, body: Record<string, unknown>, done?: string) =>
    update.mutate(
      { bindingId, body },
      { onSuccess: () => done && shell.toast(done), onError: () => shell.toast("没改成，请重试") },
    );
  const agentItems = (current: string | undefined, pick: (a: ActorRef) => void): MenuItem[] =>
    agents.map((a) => ({
      icon: <Aic actor={a} size="sm" />,
      label: a.name,
      checked: a.id === current,
      onPick: () => pick(a),
    }));
  const wakePicker = (current: Wake, pick: (w: Wake) => void) => (
    <Picker
      aria-label={`什么时候回：${WAKE[current]}`}
      onClick={(e) =>
        shell.menu(
          e.currentTarget,
          (Object.keys(WAKE) as Wake[]).map((w) => ({ label: WAKE[w], checked: w === current, onPick: () => pick(w) })),
        )
      }
    >
      {WAKE[current]}
    </Picker>
  );

  if (!bindings.length && !unbound.length && !rest) {
    return <p className="rowsnote">还没有聊天。在那边给它发一条消息，这里就会列出来，再选谁来回复。</p>;
  }
  return (
    <div className="rows">
      {unbound.map((c) => {
        const key = `${c.channel}:${c.chat_id}`;
        const group = c.chat_kind === "group";
        const wake = wakes[key] ?? "mention";
        const name = chatName(c);
        return (
          <Row
            key={key}
            label={name}
            about={`${c.last_sender_is_owner ? "你" : c.last_sender_name} ${clock(c.last_seen_at)} 发过消息，还没选助手`}
          >
            {group ? wakePicker(wake, (w) => setWakes((m) => ({ ...m, [key]: w }))) : null}
            <Picker
              className="needed"
              aria-label={`${name}由谁回复`}
              disabled={create.isPending}
              onClick={(e) =>
                shell.menu(
                  e.currentTarget,
                  agentItems(undefined, (a) =>
                    create.mutate(
                      {
                        channel: c.channel,
                        chat_id: c.chat_id,
                        chat_title: c.chat_title,
                        match: name,
                        match_type: "group",
                        agent_id: a.id,
                        wake_mode: group ? wake : null,
                      },
                      {
                        onSuccess: () => shell.toast(`${name}交给「${a.name}」了`),
                        onError: () => shell.toast("没改成，请重试"),
                      },
                    ),
                  ),
                )
              }
            >
              选助手
            </Picker>
          </Row>
        );
      })}
      {bindings.map((b) => {
        const off = b.enabled === false;
        const agent = agentOf(b.agent_id);
        return (
          <Row key={b.id} label={b.match} off={off}>
            {b.match_type === "group" && !off
              ? wakePicker((b.wake_mode as Wake) ?? "every_message", (w) => change(b.id, { wake_mode: w }))
              : null}
            <Picker
              aria-label={`${b.match}由谁回复`}
              onClick={(e) =>
                shell.menu(e.currentTarget, [
                  ...agentItems(off ? undefined : b.agent_id, (a) =>
                    change(b.id, { agent_id: a.id, ...(off ? { enabled: true } : {}) }, `以后由「${a.name}」回复`),
                  ),
                  { divider: true },
                  { label: "不回复", checked: off, onPick: () => change(b.id, { enabled: false }, "以后不回复这里") },
                ])
              }
            >
              {off ? (
                "不回复"
              ) : (
                <>
                  <Aic actor={agent} size="sm" />
                  {agent.name}
                </>
              )}
            </Picker>
          </Row>
        );
      })}
      {rest ? (
        <Row label="其他聊天" about="群里 @ 了才回，私聊都回">
          <span className="pick static">
            <Aic actor={rest} size="sm" />
            {rest.name}
          </span>
        </Row>
      ) : null}
    </div>
  );
}
