import { useState } from "react";
import { useForgetMemories, useKeepMemory, useMemories } from "../api/memories";
import type { Agent, MemoryList } from "../api/types";
import { cjkSpace } from "../api/types";
import { go } from "../frame/route";
import { useShell } from "../frame/shell";
import { useSettled } from "../hooks/useSettled";
import { Icon } from "../icons";
import { longAgo, MemoryPane } from "../memories/MemoryPane";
import { Button, SearchBox } from "../ui/controls";
import { Card, Hero, Tabs } from "../ui/rows";
import { shortWhen } from "../ui/when";
import { BotFrame, botPath } from "./BotFrame";

type Row = MemoryList["items"][number];
type Order = "folder" | "newest" | "unused";

const OTHERS = "没分类的";
/** Folders start open while everything still fits one look. */
const FEW = 12;
const SHOWN = 50;

/** What a Bot remembers, in folders; search looks into the texts too. */
export function BotMemory({ bot, file }: { bot: Agent; file?: string }) {
  const shell = useShell();
  const [typed, setTyped] = useState("");
  const q = useSettled(typed.trim(), 200);
  const [order, setOrder] = useState<Order>("folder");
  const [turned, setTurned] = useState<Record<string, boolean>>({});
  const [limit, setLimit] = useState(SHOWN);
  const all = useMemories(bot.id).data;
  const found = useMemories(bot.id, q).data;
  const forget = useForgetMemories();
  const open = (f: string) => {
    go(botPath(bot.id, "memory", f));
    shell.pane.set(true);
  };
  const items = all?.items ?? [];
  const unused = items.filter((m) => m.unused);
  const folders = [...new Set(items.map((m) => m.folder || OTHERS))].sort((a, b) =>
    a === OTHERS ? 1 : b === OTHERS ? -1 : a.localeCompare(b, "zh-CN"),
  );
  const row = (m: Row, right: string) => (
    <button key={m.file} type="button" className="line mm" aria-current={m.file === file || undefined} onClick={() => open(m.file)}>
      <span className="t el">{m.title}</span>
      <span className="dd el">{m.match || (m.about === m.title ? "" : m.about)}</span>
      <span className="mut">{right}</span>
    </button>
  );
  const forgetUnused = async () => {
    try {
      const { forgotten } = await forget.mutateAsync({ agentId: bot.id, files: unused.map((m) => m.file) });
      setOrder("folder");
      shell.toast(`忘掉了 ${forgotten} 条，在它的改动记录里能找回来`);
    } catch (error) {
      shell.failed(error);
    }
  };
  const newest = [...items].sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  const cut = <T,>(list: T[]) => list.slice(0, limit);
  const more = (count: number) =>
    count > limit ? (
      <button type="button" className="more" onClick={() => setLimit(limit + SHOWN)}>
        再显示一些，还有 {count - limit} 条
      </button>
    ) : null;

  return (
    <BotFrame
      bot={bot}
      tab="memory"
      pane={file ? { id: file, body: <MemoryPane agentId={bot.id} file={file} back={() => go(botPath(bot.id, "memory"))} /> } : null}
    >
      <Hero title={all?.total ? cjkSpace(`${bot.name}记得 ${all.total} 件事`) : all ? cjkSpace(`${bot.name}还没记下什么`) : ""}>
        {items.length ? <SearchBox value={typed} label="搜标题和正文" onChange={setTyped} /> : null}
      </Hero>
      {q ? null : <Clash botId={bot.id} items={items} />}
      {items.length ? (
        <Tabs
          label="怎么排"
          tabs={[
            { id: "folder", label: "按文件夹" },
            { id: "newest", label: "最近记的" },
            { id: "unused", label: "很久没用到", count: unused.length },
          ]}
          value={q ? ("" as Order) : order}
          onChange={(id) => {
            setTyped("");
            setLimit(SHOWN);
            setOrder(id);
          }}
        />
      ) : null}
      {!all ? null : !items.length ? (
        <p className="none pad">还没有。聊着聊着它会自己记，你也可以直接跟它说「记住……」。</p>
      ) : q ? (
        <Card empty="没有找到">{(found?.items ?? []).map((m) => row(m, m.folder || ""))}</Card>
      ) : order === "newest" ? (
        <>
          <Card>{cut(newest).map((m) => row(m, shortWhen(m.updated_at)))}</Card>
          {more(newest.length)}
        </>
      ) : order === "unused" ? (
        <>
          <Card empty="都还用得上">{cut(unused).map((m) => row(m, m.last_used_at ? longAgo(m.last_used_at) : "没用过"))}</Card>
          {more(unused.length)}
          {unused.length ? (
            <div className="acts mt">
              <Button busy={forget.isPending} onClick={() => void forgetUnused()}>
                忘掉这 {unused.length} 条
              </Button>
              <span className="hint">超过 {all.unused_after_days} 天没用到。忘掉的在改动记录里能找回来</span>
            </div>
          ) : null}
        </>
      ) : (
        <div className="card dirs">
          {folders.map((name) => {
            const list = items.filter((m) => (m.folder || OTHERS) === name);
            const shown = turned[name] ?? (items.length <= FEW || list.some((m) => m.file === file));
            return (
              <section key={name}>
                <button type="button" className="line dir" aria-expanded={shown} onClick={() => setTurned({ ...turned, [name]: !shown })}>
                  <Icon name="chev" />
                  <Icon name="folder" />
                  <span className="x">{name}</span>
                  <span className="mut">{list.length} 条</span>
                </button>
                {shown ? <div className="kids">{list.map((m) => row(m, shortWhen(m.updated_at)))}</div> : null}
              </section>
            );
          })}
        </div>
      )}
      {all?.path ? (
        <p className="path">
          <span>每天自动整理。文件在</span>
          <span className="mono">{all.path}</span>
          <Button
            kind="quiet"
            onClick={() =>
              // No clipboard outside a secure context (plain http on another host).
              void (navigator.clipboard?.writeText(all.path) ?? Promise.reject(new Error("no clipboard"))).then(
                () => shell.toast("已复制路径"),
                () => shell.toast("浏览器没让复制，选中左边的路径自己复制"),
              )
            }
          >
            复制路径
          </Button>
        </p>
      ) : null}
    </BotFrame>
  );
}

/** Two memories that say opposite things, to keep one of them. */
function Clash({ botId, items }: { botId: string; items: Row[] }) {
  const shell = useShell();
  const keep = useKeepMemory();
  const [one, other] = clashIn(items) ?? [];
  if (!one || !other) return null;
  const [older, newer] = one.updated_at < other.updated_at ? [one, other] : [other, one];
  const choose = async (kept: Row) => {
    try {
      await keep.mutateAsync({ agentId: botId, file: kept.file });
      shell.toast("留下了这一条，另一条忘掉了");
    } catch (error) {
      shell.failed(error);
    }
  };
  return (
    <article className="need slim">
      <div className="q">
        <b>有两条说法对不上</b>
        <p>
          「{older.title}」：{older.about}
          <br />「{newer.title}」：{newer.about}
        </p>
      </div>
      <div className="acts">
        <Button kind="pri" disabled={keep.isPending} onClick={() => void choose(newer)}>
          留新的
        </Button>
        <Button disabled={keep.isPending} onClick={() => void choose(older)}>
          留旧的
        </Button>
      </div>
    </article>
  );
}

function clashIn(items: Row[]): [Row, Row] | null {
  for (const one of items) {
    const other = items.find((m) => one.contradicts.includes(m.file));
    if (other) return [one, other];
  }
  return null;
}
