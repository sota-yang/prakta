import { useState } from "react";
import { useForgetMemories, useKeepMemory, useMemories } from "../api/memories";
import type { Agent, MemoryList } from "../api/types";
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

const OTHERS = "未分类";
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
      shell.toast(`已删除 ${forgotten} 条，可在变更记录中恢复`);
    } catch (error) {
      shell.failed(error);
    }
  };
  const newest = [...items].sort((a, b) => b.updated_at.localeCompare(a.updated_at));
  const cut = <T,>(list: T[]) => list.slice(0, limit);
  const more = (count: number) =>
    count > limit ? (
      <button type="button" className="more" onClick={() => setLimit(limit + SHOWN)}>
        加载更多（{count - limit}）
      </button>
    ) : null;

  return (
    <BotFrame
      bot={bot}
      tab="memory"
      pane={file ? { id: file, body: <MemoryPane agentId={bot.id} file={file} back={() => go(botPath(bot.id, "memory"))} /> } : null}
    >
      <Hero title={all?.total ? `${all.total} 条记忆` : "记忆"}>
        {items.length ? <SearchBox value={typed} label="搜索记忆" onChange={setTyped} /> : null}
      </Hero>
      {q ? null : <Clash botId={bot.id} items={items} />}
      {items.length ? (
        <Tabs
          label="排序"
          tabs={[
            { id: "folder", label: "按文件夹" },
            { id: "newest", label: "最近更新" },
            { id: "unused", label: "长期未使用", count: unused.length },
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
        <p className="none pad">暂无记忆</p>
      ) : q ? (
        <Card empty="无匹配结果">{(found?.items ?? []).map((m) => row(m, m.folder || ""))}</Card>
      ) : order === "newest" ? (
        <>
          <Card>{cut(newest).map((m) => row(m, shortWhen(m.updated_at)))}</Card>
          {more(newest.length)}
        </>
      ) : order === "unused" ? (
        <>
          <Card empty="暂无长期未使用的记忆">{cut(unused).map((m) => row(m, m.last_used_at ? longAgo(m.last_used_at) : "未使用"))}</Card>
          {more(unused.length)}
          {unused.length ? (
            <div className="acts mt">
              <Button busy={forget.isPending} onClick={() => void forgetUnused()}>
                删除这 {unused.length} 条
              </Button>
              <span className="hint">超过 {all.unused_after_days} 天未使用，删除后可在变更记录中恢复</span>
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
          <span>存储位置</span>
          <span className="mono">{all.path}</span>
          <Button
            kind="quiet"
            onClick={() =>
              // No clipboard outside a secure context (plain http on another host).
              void (navigator.clipboard?.writeText(all.path) ?? Promise.reject(new Error("no clipboard"))).then(
                () => shell.toast("已复制路径"),
                () => shell.toast("复制失败，请手动选择"),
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
      shell.toast("已保留所选记忆，另一条已删除");
    } catch (error) {
      shell.failed(error);
    }
  };
  return (
    <article className="need slim">
      <div className="q">
        <b>两条记忆相互矛盾</b>
        <p>
          「{older.title}」：{older.about}
          <br />「{newer.title}」：{newer.about}
        </p>
      </div>
      <div className="acts">
        <Button kind="pri" disabled={keep.isPending} onClick={() => void choose(newer)}>
          保留新的
        </Button>
        <Button disabled={keep.isPending} onClick={() => void choose(older)}>
          保留旧的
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
