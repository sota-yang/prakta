import { useState } from "react";
import { useChatPeople, useChats } from "../api/chats";
import {
  useAgents,
  useChannels,
  useCreateBinding,
  useDeleteBinding,
  usePlugins,
  useUnboundChats,
  useUpdateBinding,
} from "../api/queries";
import { cjkSpace, type Agent, type Binding, type ChatPerson, type ChatsOverview, type WakeMode } from "../api/types";
import { go } from "../frame/route";
import { useShell } from "../frame/shell";
import { useSettled } from "../hooks/useSettled";
import { Icon } from "../icons";
import { useOutputBeside } from "../outputs/useOutputBeside";
import { Button, IconButton, Pick, SearchBox } from "../ui/controls";
import { BotMark, PluginMark } from "../ui/marks";
import type { MenuAnchor } from "../ui/Menu";
import { Card, Hero, Section } from "../ui/rows";
import { shortWhen } from "../ui/when";
import { BotFrame, botPath } from "./BotFrame";
import { TalkPane, useTalkAnew } from "./TalkPane";

const WAKE: ReadonlyArray<readonly [WakeMode, string]> = [
  ["mention", "仅回复 @ 消息"],
  ["every_message", "回复所有消息"],
];

/** Where other people reach this Bot, and which of their conversations need a look. */
export function BotTalk({ bot, sessionId }: { bot: Agent; sessionId?: string }) {
  const shell = useShell();
  const chats = useChats(bot.id).data;
  const [typed, setTyped] = useState("");
  const q = useSettled(typed.trim(), 250);
  const [topic, setTopic] = useState<string>();
  const [asked, setListed] = useState(false);
  // With nobody today, whoever asked before is all there is to list.
  const quiet = chats?.people === 0;
  const everyone = useChatPeople(bot.id, {}, quiet).data?.pages[0]?.items.length;
  const listed = asked || quiet;
  const people = useChatPeople(bot.id, { q, topic }, listed || !!q || !!topic);
  const found = people.data?.pages.flatMap((p) => p.items) ?? [];
  const open = (id: string) => {
    go(botPath(bot.id, "talk", id));
    shell.pane.set(true);
  };
  const beside = useOutputBeside();
  // Here and not in the pane, which goes away for a look at an output.
  useTalkAnew(sessionId);
  const add = useAddChat(bot);

  return (
    <BotFrame
      bot={bot}
      tab="talk"
      pane={
        beside.pane ??
        (sessionId
          ? {
              id: sessionId,
              body: (
                <TalkPane
                  key={sessionId}
                  sessionId={sessionId}
                  onOutput={beside.show}
                  missed={chats?.look.find((l) => l.kind === "missed" && l.session_id === sessionId)}
                  back={() => go(botPath(bot.id, "talk"))}
                />
              ),
            }
          : null)
      }
    >
      <Hero title={chats?.people ? `今日 ${chats.people} 人提问` : "渠道"} about={summary(chats)}>
        {chats?.people || everyone ? <SearchBox value={typed} label="搜索" onChange={setTyped} /> : null}
      </Hero>
      {!q && chats?.look.length ? (
        <>
          <Section title="需要处理" />
          <Card>
            {chats.look.map((l) => (
              <button
                key={`${l.kind}-${l.id}`}
                type="button"
                className="line tr"
                aria-current={l.session_id === sessionId || undefined}
                onClick={() => open(l.session_id)}
              >
                <span className={l.kind === "ask" ? "dot wait" : "dot odd"} />
                <span className="x">
                  <span className="el">{l.question}</span>
                  <small className="el">
                    {l.who}，{l.kind === "ask" ? "待确认" : l.why || "回答存疑"}
                  </small>
                </span>
                <span className="mut d">{shortWhen(l.at)}</span>
              </button>
            ))}
          </Card>
        </>
      ) : null}
      {q ? null : (
        <>
          <Section
            title="群聊与私聊"
            right={
              <Button kind="quiet" icon="plus" aria-haspopup="menu" onClick={(e) => add(e.currentTarget)}>
                添加
              </Button>
            }
          />
          <Card empty={chats ? "暂无会话。连接渠道插件，在群里 @ 机器人或向它发送私聊，然后在此添加。" : ""}>
            {(chats?.places ?? []).map((p) => (
              <PlaceRow key={p.binding.id} bot={bot} binding={p.binding} today={p.today} />
            ))}
          </Card>
        </>
      )}
      {chats && (chats.people || everyone) ? (
        <>
          <Section
            title={q || topic ? "搜索结果" : quiet ? "历史提问" : "今日提问"}
            about={topic}
            right={
              topic ? (
                <Button kind="quiet" onClick={() => setTopic(undefined)}>
                  查看全部
                </Button>
              ) : null
            }
          />
          {!q && !topic && chats.topics.length ? (
            <div className="topq">
              {chats.topics.map((t) => (
                <button key={t.name} type="button" className="tag" onClick={() => setTopic(t.name)}>
                  {t.name} <span className="n">{t.count}</span>
                </button>
              ))}
            </div>
          ) : null}
          {listed || q || topic ? (
            <>
              <Card empty={people.data ? "无匹配结果" : ""}>
                {found.map((p) => (
                  <PersonRow key={`${p.session_id} ${p.person_id}`} person={p} current={p.session_id === sessionId} onOpen={() => open(p.session_id)} />
                ))}
              </Card>
              {people.hasNextPage ? (
                <button type="button" className="more" disabled={people.isFetchingNextPage} onClick={() => void people.fetchNextPage()}>
                  加载更多
                </button>
              ) : null}
            </>
          ) : (
            <button type="button" className="more" onClick={() => setListed(true)}>
              查看今日 {chats.people} 人
            </button>
          )}
        </>
      ) : null}
    </BotFrame>
  );
}

function summary(chats: ChatsOverview | undefined): string {
  if (!chats?.people) return "";
  const asks = chats.look.filter((l) => l.kind === "ask").length;
  const missed = chats.look.length - asks;
  return [chats.answering ? `${chats.answering} 个回复中` : "", asks ? `${asks} 个待确认` : "", missed ? `${missed} 个回答存疑` : ""].filter(Boolean).join("，");
}

function PersonRow({ person: p, current, onOpen }: { person: ChatPerson; current: boolean; onOpen: () => void }) {
  return (
    <button type="button" className="line tr" aria-current={current || undefined} onClick={onOpen}>
      {p.state === "waiting" ? (
        <span className="dot wait" title="待确认" />
      ) : p.state === "missed" ? (
        <span className="dot odd" title="回答存疑" />
      ) : p.state === "answering" ? (
        <span className="spin" />
      ) : (
        <span className="okt">
          <Icon name="tick" />
        </span>
      )}
      <span className="x">
        <span className="el">{p.question}</span>
        <small className="el">{[p.who, p.chat_kind === "group" ? p.chat : "", p.topic].filter(Boolean).join("，")}</small>
      </span>
      <span className="mut d">{shortWhen(p.at)}</span>
    </button>
  );
}

/** The plugin a channel comes from, for its icon and name. */
function useChannelFace() {
  const channels = useChannels().data?.items;
  const plugins = usePlugins().data?.items;
  return (channel: string) => {
    const c = channels?.find((x) => x.id === channel);
    const plugin = plugins?.find((p) => p.id === (c?.plugin_id ?? channel));
    return { id: c?.plugin_id ?? channel, icon: plugin?.icon, label: c?.label ?? channel };
  };
}

/** One chat this Bot answers in: when it answers there, and who else could. */
function PlaceRow({ bot, binding: b, today }: { bot: Agent; binding: Binding; today: number }) {
  const shell = useShell();
  const face = useChannelFace()(b.channel);
  const bots = useAgents().data?.items ?? [];
  const update = useUpdateBinding().mutateAsync;
  const remove = useDeleteBinding().mutateAsync;
  const own = b.match_type === "owner_dm";
  const change = async (body: Record<string, unknown>, told?: string) => {
    try {
      await update({ bindingId: b.id, body });
      if (told) shell.toast(told);
    } catch (error) {
      shell.failed(error);
    }
  };
  const note = async () => {
    await shell.ask({
      title: `「${b.match}」的会话指令`,
      note: "仅在该会话中生效。",
      fields: [{ key: "note", title: "指令", type: "text", placeholder: "例如：面向客户，不讨论内部事项" }],
      values: { note: b.group_note ?? "" },
      confirm: "保存",
      failed: "保存失败，请重试",
      submit: ({ note }) => update({ bindingId: b.id, body: { group_note: String(note) } }),
    });
  };
  const leave = async () => {
    const sure = await shell.ask({
      title: `移除「${b.match || b.chat_title || b.chat_id}」？`,
      note: "Bot 不再回复该会话，会话指令一并删除。",
      confirm: "移除",
      danger: true,
      submit: () => remove(b.id),
    });
    if (sure) shell.toast("已移除");
  };
  const wake = WAKE.find(([id]) => id === (b.wake_mode ?? "every_message"))!;
  const others = (at: MenuAnchor) =>
    shell.menu(
      at,
      bots
        .filter((x) => x.id !== bot.id)
        .map((x) => ({ label: x.name, icon: <BotMark bot={x} />, run: () => void change({ agent_id: x.id }, `已转交「${x.name}」`) })),
    );
  return (
    <div className="row">
      <PluginMark icon={face.icon} id={face.id} size="l" />
      <span className="x">
        <span>{own ? "本人私聊" : b.match || b.chat_title || b.chat_id}</span>
        <small>
          {own
            ? "与「对话」页为同一对话"
            : b.enabled === false
              ? "已停用"
              : [face.label, today ? `今日 ${today} 条消息` : "今日无消息", b.group_note ? "有会话指令" : ""].filter(Boolean).join("，")}
        </small>
      </span>
      {own ? null : (
        <>
          {b.match_type === "group" && b.enabled !== false ? (
            <Pick
              label="回复方式"
              onOpen={(at) =>
                shell.menu(at, WAKE.map(([id, label]) => ({ label, on: id === wake[0], run: () => void change({ wake_mode: id }) })))
              }
            >
              {wake[1]}
            </Pick>
          ) : null}
          <IconButton
            small
            icon="more"
            label={`「${b.match}」的更多操作`}
            aria-haspopup="menu"
            onClick={(e) => {
              const at = e.currentTarget;
              shell.menu(at, [
                { label: "会话指令", icon: <Icon name="edit" />, run: () => void note() },
                bots.length > 1 && { label: "更换 Bot", icon: <Icon name="assistants" />, more: true, run: () => others(at) },
                {
                  label: b.enabled === false ? "启用" : "停用",
                  icon: <Icon name="stop" />,
                  run: () => void change({ enabled: b.enabled === false }),
                },
                "-",
                {
                  label: "移除",
                  icon: <Icon name="close" />,
                  bad: true,
                  run: () => void leave(),
                },
              ]);
            }}
          />
        </>
      )}
    </div>
  );
}

/** Chats that wrote but have no Bot yet, to give to this one. */
function useAddChat(bot: Agent) {
  const shell = useShell();
  const unbound = useUnboundChats().data?.items ?? [];
  const face = useChannelFace();
  const create = useCreateBinding().mutateAsync;
  return (at: MenuAnchor) => {
    if (!unbound.length) {
      shell.menu(at, [{ label: "连接渠道插件", icon: <Icon name="plug" />, run: () => go("plugins") }], {
        heading: "暂无可添加的会话。在群里 @ 机器人或向它发送私聊后显示在这里",
      });
      return;
    }
    shell.menu(
      at,
      unbound.map((c) => {
        const group = c.chat_kind === "group";
        const name = c.chat_title || (group ? c.chat_id : c.last_sender_name || c.chat_id);
        const from = face(c.channel);
        return {
          label: group ? name : cjkSpace(`与${name}的私聊`),
          detail: `${from.label}，${shortWhen(c.last_seen_at)}`,
          icon: <PluginMark icon={from.icon} id={from.id} />,
          run: () =>
            void create({
              channel: c.channel,
              chat_id: c.chat_id,
              chat_title: c.chat_title,
              match: group ? name : cjkSpace(`与${name}的私聊`),
              match_type: "group",
              agent_id: bot.id,
              wake_mode: group ? "mention" : null,
            }).then(
              () => shell.toast("已添加"),
              (error: unknown) => shell.failed(error),
            ),
        };
      }),
      { heading: "未分配 Bot 的会话" },
    );
  };
}
