import { useMemo, useRef } from "react";
import { useLiveTopics } from "../api/LiveProvider";
import { useCards, useOverview, usePlugins, useWorkers } from "../api/queries";
import { clock, type Ask, type Card, type Plugin, type Shape, type ShapeRows } from "../api/types";
import { useSessionLookup } from "../app/lookups";
import { useShell } from "../app/shellContext";
import { AskCard } from "../components/AskCard";
import { Aic } from "../components/Avatar";
import type { ComposerHandle } from "../components/Composer";
import { Button } from "../components/controls";
import { NEW_TEXT, NewConversation } from "../components/NewConversation";
import { RowsView } from "../components/panes";
import { RunRow } from "../components/RunRow";
import { nowText } from "../components/workSteps";
import { useDraft } from "../app/drafts";

/**
 * The first page: say what to do, answer what waits for you in place, see
 * what is under way, and what plugins put here.
 */
export function HomeView({ params }: { params: URLSearchParams }) {
  const shell = useShell();
  useLiveTopics(["overview", "asks"]);
  const { data: overview } = useOverview();
  const { data: cards } = useCards();
  const { data: workers } = useWorkers();
  const composer = useRef<ComposerHandle>(null);
  const asks = overview?.open_asks.filter((a) => a.state === "open") ?? [];
  const running = overview?.running ?? [];
  const pluginCards = (cards?.items ?? []).filter((c) => c.descriptor.kind === "plugin" && cardRows(c));
  const figure = (key: string) => overview?.figures.find((f) => f.key === key)?.value ?? 0;
  return (
    <div className="body" data-sk="home">
      <div className="home">
        <h1>今天要做什么？</h1>
        <NewConversation params={params} composerRef={composer} />
        {workers && !workers.items.some((w) => w.enabled !== false) ? (
          <p className="homenote">
            还没有能写代码的助手。
            <Button size="sm" onClick={() => shell.go("plug")}>
              去连接一个
            </Button>
          </p>
        ) : null}
        <Suggestions
          onPick={(text) => {
            composer.current?.setValue(text);
            requestAnimationFrame(() => composer.current?.focus());
          }}
        />
        {asks.length ? (
          <section aria-label="需要你">
            <h2 className="sect">
              需要你 <span className="n">{asks.length}</span>
            </h2>
            <div className="asks">
              {asks.map((a) => (
                <WaitingAsk key={a.id} ask={a} />
              ))}
            </div>
          </section>
        ) : null}
        {running.length ? (
          <section aria-label="进行中">
            <h2 className="sect">
              进行中 <span className="n">{running.length}</span>
            </h2>
            <div className="runs">
              {running.map(({ session: s, title }) => (
                <RunRow
                  key={s.id}
                  state={s.status}
                  actor={s.actor}
                  // Coding work goes by its own name, as in the list; a chat is named after a person, so its task says more.
                  title={s.kind === "worker" ? s.title : title || s.title}
                  now={s.status === "waiting" ? "等你决定" : shell.pro ? (s.now ?? s.state_text ?? "") : nowText(s.now ?? s.state_text)}
                  onClick={() => shell.openSession(s.id)}
                />
              ))}
            </div>
          </section>
        ) : null}
        {pluginCards.length ? (
          <div className="homecards">
            {pluginCards.map((c) => (
              <PluginCard key={c.descriptor.id} card={c} />
            ))}
          </div>
        ) : null}
        {shell.pro && overview ? (
          <button type="button" className="homestats" onClick={() => shell.go("usage")}>
            <span>今天 {figure("conv")} 个对话</span>
            <span>完成 {figure("done")} 件</span>
            <span>用了 {figure("tokens")} 万 token</span>
          </button>
        ) : null}
      </div>
    </div>
  );
}

const SUGGESTIONS = 3;

/** Things to say that what is connected can do, one of each; gone once there is something typed. */
function Suggestions({ onPick }: { onPick: (text: string) => void }) {
  const shell = useShell();
  const [text] = useDraft(shell.drafts, NEW_TEXT);
  const { data: plugins } = usePlugins();
  const said = useMemo(() => {
    const first = (p: Plugin) => (p.kind === "worker" ? 0 : p.kind === "connection" ? 1 : 2);
    const services = new Set<string>();
    return [...(plugins?.items ?? [])]
      .filter((p) => p.enabled && !p.error && p.examples?.length)
      .sort((a, b) => first(a) - first(b))
      .filter((p) => {
        const service = p.service ?? p.id;
        return !services.has(service) && services.add(service);
      })
      .flatMap((p) => p.examples!.slice(0, 1))
      .slice(0, SUGGESTIONS);
  }, [plugins]);
  if (text.trim() || !said.length) return null;
  return (
    <div className="suggestions">
      {said.map((x) => (
        <button key={x} type="button" className="pill" onClick={() => onPick(x)}>
          {x}
        </button>
      ))}
    </div>
  );
}

function WaitingAsk({ ask }: { ask: Ask }) {
  const shell = useShell();
  const session = useSessionLookup()(ask.session_id);
  const actor = session?.actor ?? ask.chain?.at(-1);
  return (
    <AskCard
      ask={ask}
      mode="card"
      from={
        <>
          {actor ? <Aic actor={actor} size="sm" /> : null}
          <span className="el">{session?.title ?? actor?.name ?? ask.title}</span>
          <span className="sp" />
          <span>{clock(ask.created_at)}</span>
        </>
      }
      onAnswer={shell.answer}
      onDraft={shell.saveAskDraft}
      onOpenSession={shell.openSession}
      onExtra={(a, i) => {
        const x = a.extra_actions?.[i];
        if (x?.open_pane?.session_id) {
          shell.openSession(a.session_id);
          shell.openWorkerPane(x.open_pane.session_id, x.open_pane.tab ?? undefined);
        } else if (x?.open_doc) shell.go(`doc:${x.open_doc.agent_id}:${x.open_doc.file_id}`);
      }}
    />
  );
}

function cardRows(card: Card): ShapeRows | null {
  // The generated union names its members, not their `type` values.
  const shape = card.data as unknown as Shape | null;
  return shape?.type === "rows" && shape.rows.length ? shape : null;
}

/** What a plugin keeps on this page, such as today's news. */
function PluginCard({ card }: { card: Card }) {
  const shell = useShell();
  const shape = cardRows(card);
  if (!shape) return null;
  return (
    <section className="homecard" aria-label={card.descriptor.title}>
      <h2>{card.descriptor.title}</h2>
      <RowsView
        shape={{ ...shape, title: undefined }}
        onHref={(href) => {
          const [kind, id] = href.split(":");
          if (/^https?:\/\//.test(href)) window.open(href, "_blank", "noopener,noreferrer");
          else if ((kind === "session" || kind === "pane") && id) shell.openSession(id);
        }}
      />
    </section>
  );
}
