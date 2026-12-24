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
  ["mention", "@ 了才回"],
  ["every_message", "每条都回"],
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
  const outside = chats?.places.filter((p) => p.binding.match_type !== "owner_dm") ?? [];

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
      <Hero title={headline(chats, outside.length)} about={summary(chats, outside.length)}>
        {chats?.people || everyone ? <SearchBox value={typed} label="搜人或问题" onChange={setTyped} /> : null}
      </Hero>
      {!q && chats?.look.length ? (
        <>
          <Section title="要你看一眼" />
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
                    {l.who}，{l.kind === "ask" ? "等你定" : l.why || "可能没答好"}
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
            title="它在哪些聊天里"
            right={
              <Button kind="quiet" icon="plus" aria-haspopup="menu" onClick={(e) => add(e.currentTarget)}>
                添加聊天
              </Button>
            }
          />
          <Card empty={chats ? "还没有。先在插件里接上一个聊天软件，在群里 @ 它一下，再点「添加聊天」。" : ""}>
            {(chats?.places ?? []).map((p) => (
              <PlaceRow key={p.binding.id} bot={bot} binding={p.binding} today={p.today} />
            ))}
          </Card>
        </>
      )}
      {chats && (chats.people || everyone) ? (
        <>
          <Section
            title={q || topic ? "找到的" : quiet ? "以前问过的" : "大家在问什么"}
            about={topic}
            right={
              topic ? (
                <Button kind="quiet" onClick={() => setTopic(undefined)}>
                  看全部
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
              <Card empty={people.data ? "没有找到" : ""}>
                {found.map((p) => (
                  <PersonRow key={`${p.session_id} ${p.person_id}`} person={p} current={p.session_id === sessionId} onOpen={() => open(p.session_id)} />
                ))}
              </Card>
              {people.hasNextPage ? (
                <button type="button" className="more" disabled={people.isFetchingNextPage} onClick={() => void people.fetchNextPage()}>
                  再显示一些
                </button>
              ) : null}
            </>
          ) : (
            <button type="button" className="more" onClick={() => setListed(true)}>
              列出今天的 {chats.people} 个人
            </button>
          )}
        </>
      ) : null}
    </BotFrame>
  );
}

function headline(chats: ChatsOverview | undefined, places: number): string {
  if (!chats) return "";
  if (chats.people) return `今天 ${chats.people} 个人找过它`;
  return places ? `在 ${places} 个聊天里回话` : "别人还找不到它";
}

function summary(chats: ChatsOverview | undefined, places: number): string {
  if (!chats) return "";
  if (!chats.people) return places ? "今天还没人说话。" : "让它进一个群，或者替你回私聊，别人的话就会出现在这里。";
  const asks = chats.look.filter((l) => l.kind === "ask").length;
  const missed = chats.look.length - asks;
  const parts = [
    chats.answering ? `${chats.answering} 个正在回` : "",
    asks ? `${asks} 个等你定` : "",
    missed ? `${missed} 个可能没答好` : "",
  ].filter(Boolean);
  return parts.length ? `${parts.join("，")}，其余都答完了。` : "都答完了，不用管。";
}

function PersonRow({ person: p, current, onOpen }: { person: ChatPerson; current: boolean; onOpen: () => void }) {
  return (
    <button type="button" className="line tr" aria-current={current || undefined} onClick={onOpen}>
      {p.state === "waiting" ? (
        <span className="dot wait" title="等你定" />
      ) : p.state === "missed" ? (
        <span className="dot odd" title="可能没答好" />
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
      title: `在「${b.match}」里要注意什么`,
      note: "只在这个聊天里有效，它每次在这里开口前都会读。",
      fields: [{ key: "note", title: "注意什么", type: "text", placeholder: "比如：这里都是客户，不要提内部的事" }],
      values: { note: b.group_note ?? "" },
      confirm: "保存",
      failed: "没存上，请重试",
      submit: ({ note }) => update({ bindingId: b.id, body: { group_note: String(note) } }),
    });
  };
  const leave = async () => {
    const sure = await shell.ask({
      title: `离开「${b.match || b.chat_title || b.chat_id}」？`,
      note: "它不再在那里回话，单独的注意事项也会删掉。",
      confirm: "离开",
      danger: true,
      submit: () => remove(b.id),
    });
    if (sure) shell.toast("离开了");
  };
  const wake = WAKE.find(([id]) => id === (b.wake_mode ?? "every_message"))!;
  const others = (at: MenuAnchor) =>
    shell.menu(
      at,
      bots
        .filter((x) => x.id !== bot.id)
        .map((x) => ({ label: x.name, icon: <BotMark bot={x} />, run: () => void change({ agent_id: x.id }, `以后由「${x.name}」在这里回话`) })),
    );
  return (
    <div className="row">
      <PluginMark icon={face.icon} id={face.id} size="l" />
      <span className="x">
        <span>{own ? "你的私聊" : b.match || b.chat_title || b.chat_id}</span>
        <small>
          {own
            ? "只有你，和「聊天」是同一段对话"
            : b.enabled === false
              ? "停了，不回话"
              : [face.label, today ? `今天 ${today} 条` : "今天没人说话", b.group_note ? "有单独的注意事项" : ""].filter(Boolean).join("，")}
        </small>
      </span>
      {own ? null : (
        <>
          {b.match_type === "group" && b.enabled !== false ? (
            <Pick
              label="什么时候回"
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
                { label: "这里要注意什么", icon: <Icon name="edit" />, run: () => void note() },
                bots.length > 1 && { label: "交给别的 Bot", icon: <Icon name="assistants" />, more: true, run: () => others(at) },
                {
                  label: b.enabled === false ? "继续在这里回话" : "先不在这里回话",
                  icon: <Icon name="stop" />,
                  run: () => void change({ enabled: b.enabled === false }),
                },
                "-",
                {
                  label: "离开这个聊天",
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
      shell.menu(at, [{ label: "去接一个聊天软件", icon: <Icon name="plug" />, run: () => go("plugins") }], {
        heading: cjkSpace(`没有等着的聊天。在群里 @ 它或私聊它一句，这里就会列出来`),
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
          label: group ? name : `跟 ${name} 的私聊`,
          detail: `${from.label}，${shortWhen(c.last_seen_at)}`,
          icon: <PluginMark icon={from.icon} id={from.id} />,
          run: () =>
            void create({
              channel: c.channel,
              chat_id: c.chat_id,
              chat_title: c.chat_title,
              match: group ? name : `跟 ${name} 的私聊`,
              match_type: "group",
              agent_id: bot.id,
              wake_mode: group ? "mention" : null,
            }).then(
              () => shell.toast(`以后由「${bot.name}」在这里回话`),
              (error: unknown) => shell.failed(error),
            ),
        };
      }),
      { heading: "这些聊天还没有 Bot" },
    );
  };
}
