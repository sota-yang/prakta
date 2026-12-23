import { useState, type CSSProperties, type ReactNode } from "react";
import { useUsage } from "../api/queries";
import type { Usage } from "../api/types";
import { go, path } from "../frame/route";
import { Segmented } from "../ui/controls";
import { ActorMark } from "../ui/marks";
import { Card, Row, Section } from "../ui/rows";
import { tokensText } from "./tokensText";

type Day = Usage["by_day"][number];
const VIEWS = [
  ["chart", "图"],
  ["table", "表"],
] as const;

/** What was used, in tokens: by day, and today by whom and for what. */
export function UsagePart() {
  const usage = useUsage().data;
  const [view, setView] = useState<"chart" | "table">("chart");
  if (!usage) return null;
  const days = usage.by_day;
  const today = days.at(-1)?.tokens ?? 0;
  const week = usage.week_total_tokens ?? days.reduce((sum, d) => sum + d.tokens, 0);
  const rest = usage.today_rest_tokens ?? 0;
  return (
    <>
      <dl className="figs">
        <div>
          <dt>今天</dt>
          <dd>{tokensText(today)}</dd>
        </div>
        <div>
          <dt>最近 7 天</dt>
          <dd>{tokensText(week)}</dd>
        </div>
      </dl>
      <Section title="每天用了多少 token" right={<Segmented label="看图还是看表" options={VIEWS} value={view} onChange={setView} />} />
      {view === "chart" ? (
        <DayColumns days={days} />
      ) : (
        <Card>
          {[...days].reverse().map((d) => (
            <Row key={d.date} title={dayLabel(d, days)}>
              <span className="v num">{d.tokens.toLocaleString("zh-CN")}</span>
            </Row>
          ))}
        </Card>
      )}
      <Ranking
        title="今天，谁用的"
        rows={usage.today_by_agent.map((a) => ({ id: a.actor.id, mark: <ActorMark actor={a.actor} />, name: a.actor.name, tokens: a.tokens }))}
      />
      <Ranking
        title="今天，用的哪个模型"
        rows={usage.today_by_model.map((m) => ({ id: m.model, name: <span className="mono">{m.model}</span>, tokens: m.tokens }))}
      />
      <Ranking
        title="今天，用在哪件事上"
        rows={[
          ...usage.today_by_thing.map((t) => ({
            id: t.label,
            name: t.label,
            tokens: t.tokens,
            open: t.thing_id ? path("t", t.thing_id) : t.session_id ? path("c", t.session_id) : undefined,
          })),
          ...(rest ? [{ id: "rest", name: "其他", tokens: rest }] : []),
        ]}
      />
    </>
  );
}

const dayLabel = (d: Day, days: Day[]) => (d === days.at(-1) ? "今天" : `${Number(d.date.slice(5, 7))} 月 ${Number(d.date.slice(8))} 日`);
/** `12/18`: seven of them stand side by side on a phone. */
const dayMark = (d: Day, days: Day[]) => (d === days.at(-1) ? "今天" : `${Number(d.date.slice(5, 7))}/${Number(d.date.slice(8))}`);

/** One hue: there is one thing to compare. Only the highest day and today carry their number; the others say it when pointed at. */
function DayColumns({ days }: { days: Day[] }) {
  const max = Math.max(1, ...days.map((d) => d.tokens));
  const top = days.findIndex((d) => d.tokens === max);
  return (
    <div className="days" role="list" aria-label="每天用了多少 token">
      {days.map((d, i) => (
        <div key={d.date} role="listitem" tabIndex={0} aria-label={`${dayLabel(d, days)}，${tokensText(d.tokens)}`}>
          <span className={i === top || i === days.length - 1 ? "n" : "n tip"}>{tokensText(d.tokens)}</span>
          <i style={{ "--share": d.tokens / max } as CSSProperties} />
          <span className="d">{dayMark(d, days)}</span>
        </div>
      ))}
    </div>
  );
}

const SHOWN = 8;

function Ranking({ title, rows }: { title: string; rows: Array<{ id: string; mark?: ReactNode; name: ReactNode; tokens: number; open?: string }> }) {
  const [all, setAll] = useState(false);
  const max = Math.max(1, ...rows.map((r) => r.tokens));
  const shown = all ? rows : rows.slice(0, SHOWN);
  return (
    <>
      <Section title={title} />
      <Card empty="今天还没用">
        {shown.map((r) => {
          const inner = (
            <>
              {r.mark}
              <span className="x el">{r.name}</span>
              <span className="meter" aria-hidden="true">
                <i style={{ width: `${(r.tokens / max) * 100}%` }} />
              </span>
              <span className="v num">{tokensText(r.tokens)}</span>
            </>
          );
          return r.open ? (
            <button key={r.id} type="button" className="line use" onClick={() => go(r.open!)}>
              {inner}
            </button>
          ) : (
            <div key={r.id} className="row use">
              {inner}
            </div>
          );
        })}
        {rows.length > shown.length ? (
          <button type="button" className="line mut" onClick={() => setAll(true)}>
            还有 {rows.length - shown.length} 个
          </button>
        ) : null}
      </Card>
    </>
  );
}
