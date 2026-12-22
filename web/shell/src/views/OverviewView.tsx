import { useEffect, useMemo, useState } from "react";
import { useLiveTopics } from "../api/LiveProvider";
import { useCards, useOverview, usePlugins, useSessions, useTree } from "../api/queries";
import { clock, minutesLabel, plainSummary, type ActorRef, type Ask, type Card as CardData, type OverviewRunningRow } from "../api/types";
import { Aic } from "../components/Avatar";
import {
  AddCardButton,
  AllClear,
  AskItem,
  Card,
  Chain,
  Crow,
  GoneRow,
  ListRow,
  MoreButton,
  MRow,
  SectionHeader,
  StatTiles,
} from "../components/Overview";
import { GhostButton } from "../components/controls";
import { useShell, type PaneTabId } from "../app/shellContext";
import { useSessionLookup } from "../app/lookups";
import { workspaceDiffKey } from "../app/router";

export interface GoneAnswer {
  id: string;
  title: string;
  answer: string;
}

/**
 * 总览: five figures, the waiting / running / done columns (asks answered in
 * place) and the card column from `GET /api/cards`.
 */
export function OverviewView({ gone }: { gone: GoneAnswer[] }) {
  const shell = useShell();
  useLiveTopics(["overview", "asks"]);
  const { data: ov } = useOverview();
  const { data: cards } = useCards();
  const { data: sessions } = useSessions();
  const tree = useTree();
  const plugins = usePlugins();
  const pluginName = (id: string) => plugins.data?.items.find((p) => p.id === id)?.name ?? id;
  const lookup = useSessionLookup();
  const [focus, setFocus] = useState(() => Number(shell.params.get("focus") ?? 0) || 0);
  const [doneMore, setDoneMore] = useState(shell.params.get("done") === "more");

  const open = useMemo(() => ov?.open_asks.filter((a) => a.state === "open") ?? [], [ov]);
  const focusIdx = Math.min(focus, Math.max(0, open.length - 1));

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable)) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "j" || e.key === "ArrowDown") {
        setFocus((f) => Math.min(f + 1, open.length - 1));
        e.preventDefault();
      } else if (e.key === "k" || e.key === "ArrowUp") {
        setFocus((f) => Math.max(f - 1, 0));
        e.preventDefault();
      } else if (/^[1-9]$/.test(e.key)) {
        const a = open[focusIdx];
        const i = Number(e.key) - 1;
        if (a && i < a.options.length) shell.answer(a.id, i);
      } else if (e.key === "Enter") {
        const a = open[focusIdx];
        if (a) shell.openSession(a.session_id);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, focusIdx, shell]);

  if (!ov) {
    return (
      <div className="body" data-sk="home">
        <div className="empty" role="status">
          正在加载…
        </div>
      </div>
    );
  }

  const fig = (k: string) => ov.figures.find((f) => f.key === k)?.value ?? 0;
  const usageCard = cards?.items.find((c) => c.descriptor.id === "usage");
  const pluginCards = (cards?.items ?? []).filter((c) => c.descriptor.kind === "plugin");
  const convTotal = ov.conversations_today.reduce((n, x) => n + x.count, 0);
  const stopped = (sessions?.items ?? [])
    .filter((s) => ["failed", "cancelled", "interrupted"].includes(s.status))
    .slice(0, 8);
  const stoppedLabel = { failed: "失败", cancelled: "已停止", interrupted: "已中断" } as const;

  const chainFor = (a: Ask) => {
    // The server traces every participant of the ask's thing, including
    // workers that reviewed the branch; fall back to the session tree for
    // asks without a thing.
    if (a.chain && a.chain.length) {
      return <Chain actors={a.chain.map((actor) => ({ actor, label: actor.name }))} />;
    }
    const s = lookup(a.session_id);
    const chain: Array<{ actor?: ActorRef; label: string }> = [];
    if (s?.started_by && s.started_by.kind !== "owner") chain.push({ label: s.started_by.name });
    if (s) chain.push({ actor: s.actor, label: s.actor.name });
    for (const c of sessions?.items ?? []) {
      if (c.parent_session_id === a.session_id && c.actor.kind === "worker") chain.push({ actor: c.actor, label: c.actor.name });
    }
    chain.push({ label: "你" });
    return <Chain actors={chain} />;
  };

  const jump = (id: string) => document.getElementById(`ov-${id}`)?.scrollIntoView({ behavior: "smooth" });
  const extra = (ask: Ask, i: number) => {
    const x = ask.extra_actions?.[i];
    if (x?.open_pane?.session_id) shell.openWorkerPane(x.open_pane.session_id, (x.open_pane.tab as PaneTabId) ?? "diff");
    else if (x?.open_doc) shell.go(`doc:${x.open_doc.agent_id}:${x.open_doc.file_id}`);
  };
  const openHref = (href: string | null | undefined) => {
    if (!href) return undefined;
    const [kind, id, tab] = href.split(":");
    if (kind === "session" && id) return () => shell.openSession(id);
    if (kind === "pane" && id) return () => shell.openWorkerPane(id, (tab as PaneTabId) ?? "diff");
    return undefined;
  };
  const agentSession = (actor: ActorRef) => {
    if (actor.kind !== "agent") return undefined;
    const a = tree.data?.agents.find((x) => x.agent.id === actor.id);
    return a?.agent.dm_session_id ?? undefined;
  };

  return (
    <div className="body" data-sk="home">
      <div className="ov">
        <StatTiles
          waiting={fig("wait")}
          running={fig("run")}
          doneToday={fig("done")}
          conversations={fig("conv")}
          tokensWan={fig("tokens")}
          onJump={(id) => jump(id === "conv" ? "conv" : id)}
          onUsage={() => shell.go("usage")}
        />
        <div className="ovg">
          <div className="ovl">
            <SectionHeader id="ov-wait" title="待处理" count={open.length || undefined} />
            {open.map((a, i) => (
              <AskItem
                key={a.id}
                ask={a}
                index={i}
                focused={i === focusIdx}
                keys={!shell.mobile}
                chain={chainFor(a)}
                onFocus={() => setFocus(i)}
                onOpen={() => shell.openSession(a.session_id)}
                onAnswer={shell.answer}
                onDraft={shell.saveAskDraft}
                onExtra={extra}
              />
            ))}
            {gone.map((g) => (
              <GoneRow key={g.id} title={g.title} answer={g.answer} />
            ))}
            {open.length === 0 && gone.length === 0 ? <AllClear>暂无</AllClear> : null}

            <SectionHeader id="ov-run" title="进行中" count={ov.running.length || undefined} />
            {ov.running.length ? (
              ov.running.map((r) => <RunningRow key={r.session.id} row={r} onOpen={() => shell.openSession(r.session.id)} />)
            ) : (
              <AllClear>暂无</AllClear>
            )}

            {stopped.length ? (
              <>
                <SectionHeader id="ov-stopped" title="异常 / 已停" count={stopped.length} />
                {stopped.map((s) => {
                  const row = (
                    <ListRow
                      key={s.id}
                      state={s.status}
                      title={s.title}
                      who={s.actor?.name}
                      where={
                        s.place.project_id && s.place.branch ? (
                          <span className="mono dim">
                            {s.place.project_id} / {s.place.branch}
                          </span>
                        ) : null
                      }
                      now={s.state_text ?? stoppedLabel[s.status as keyof typeof stoppedLabel]}
                      time={clock(s.updated_at)}
                      onClick={() => shell.openSession(s.id)}
                    />
                  );
                  const { project_id: projectId, branch } = s.place;
                  if (!projectId || !branch || s.workspace_gone) return row;
                  return (
                    <div key={s.id} className="lrow-act">
                      {row}
                      <GhostButton onClick={() => shell.go(workspaceDiffKey(projectId, branch))}>查看改动</GhostButton>
                    </div>
                  );
                })}
              </>
            ) : null}

            <SectionHeader id="ov-done" title="已完成" count={`今天 ${ov.done_today.length}`} />
            {ov.done_today.map((d) => (
              <ListRow
                key={d.id}
                state="done"
                done
                title={d.title}
                who={d.actor?.name}
                now={plainSummary(d.result)}
                time={clock(d.at)}
                onClick={d.session_id ? () => shell.openSession(d.session_id!) : undefined}
              />
            ))}
            {doneMore ? (
              <>
                <div className="dayl">昨天</div>
                {(ov.done_yesterday ?? []).map((d) => (
                  <ListRow
                    key={d.id}
                    state="done"
                    done
                    title={d.title}
                    who={d.actor?.name}
                    now={plainSummary(d.result)}
                    time={clock(d.at)}
                    onClick={d.session_id ? () => shell.openSession(d.session_id!) : undefined}
                  />
                ))}
              </>
            ) : (ov.done_yesterday ?? []).length ? (
              <MoreButton label="更早的" onClick={() => setDoneMore(true)} />
            ) : null}
          </div>

          <div className="ovr">
            {usageCard ? <UsageCard card={usageCard} total={fig("tokens")} onOpen={() => shell.go("usage")} /> : null}
            <Card id="ov-conv" title="对话" count={`今天 ${convTotal} 个`}>
              {ov.conversations_today.map((x) => {
                const dm = agentSession(x.actor);
                return (
                  <Crow
                    key={x.actor.id}
                    actor={x.actor}
                    title={x.actor.name}
                    sub={x.sub ?? undefined}
                    right={x.count}
                    onClick={dm ? () => shell.openSession(dm) : undefined}
                  />
                );
              })}
            </Card>
            {pluginCards.map((c) => (
              <PluginCard
                key={c.descriptor.id}
                card={c}
                pluginName={pluginName}
                openHref={openHref}
                onPlugin={(id) => shell.go("plug", new URLSearchParams({ view: "mine", id }))}
              />
            ))}
            <AddCardButton label="添加卡片" onClick={() => shell.go("plug", new URLSearchParams({ view: "market", kind: "card" }))} />
          </div>
        </div>
      </div>
    </div>
  );
}

function RunningRow({ row: r, onOpen }: { row: OverviewRunningRow; onOpen: () => void }) {
  const s = r.session;
  const branch = s.place.branch ? (
    <span className="mono dim">
      {s.place.project_id} / {s.place.branch}
    </span>
  ) : s.place.chat_title ? (
    <span className="dim">{s.place.chat_title}</span>
  ) : null;
  const who = s.own_terminal ? (
    "由你在终端中启动"
  ) : (
    <>
      <Aic actor={s.actor} size="xs" />
      {s.actor.name}
    </>
  );
  const time = s.elapsed_minutes != null ? minutesLabel(s.elapsed_minutes) : clock(s.started_at ?? s.created_at);
  return (
    <ListRow
      state={s.status}
      title={s.own_terminal ? <span className="mono">{`${s.place.project_id} / ${s.place.branch}`}</span> : r.title}
      who={s.own_terminal ? <span className="dim">{who}</span> : who}
      where={s.own_terminal ? null : branch}
      now={<span className="nw mono">{s.now ?? s.state_text ?? ""}</span>}
      time={time}
      onClick={onOpen}
    />
  );
}

type CardRow = { text: string; sub?: string | null; aside?: string | null; href?: string | null };

function rowsOf(card: CardData): CardRow[] {
  const d = card.data as { type?: string; rows?: CardRow[] } | null | undefined;
  return d && d.type === "rows" && Array.isArray(d.rows) ? d.rows : [];
}

function UsageCard({ card, total, onOpen }: { card: CardData; total: number; onOpen: () => void }) {
  const rows = rowsOf(card);
  const values = rows.map((r) => parseFloat((r.aside ?? "0").replace(/,/g, "")) || 0);
  const max = Math.max(1, ...values);
  return (
    <Card
      id="ov-usage"
      title={card.descriptor.title}
      count={`今天 ${total} 万`}
      more={
        <button type="button" className="gbtn" onClick={onOpen}>
          详情
        </button>
      }
    >
      {rows.map((r, i) => (
        <MRow key={r.text} name={<span className="mono">{r.text}</span>} sub={r.sub ?? undefined} value={values[i]!} max={max} onClick={onOpen} />
      ))}
    </Card>
  );
}

function PluginCard({
  card,
  pluginName,
  openHref,
  onPlugin,
}: {
  card: CardData;
  pluginName: (id: string) => string;
  openHref: (href: string | null | undefined) => (() => void) | undefined;
  onPlugin: (id: string) => void;
}) {
  const rows = rowsOf(card);
  const pluginId = card.descriptor.plugin_id;
  return (
    <Card
      title={card.descriptor.title}
      count={rows.length || undefined}
      by={pluginId ? pluginName(pluginId) : undefined}
      onBy={pluginId ? () => onPlugin(pluginId) : undefined}
    >
      {rows.length ? (
        rows.map((r, i) => <Crow key={i} title={r.text} sub={r.sub ?? undefined} right={r.aside ?? undefined} onClick={openHref(r.href)} />)
      ) : (
        <div className="none">暂无</div>
      )}
    </Card>
  );
}
