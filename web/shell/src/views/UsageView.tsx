import { useState, type CSSProperties, type ReactNode } from "react";
import { useUsage } from "../api/queries";
import { Segmented } from "../components/controls";
import { Aic } from "../components/Avatar";
import { Icon } from "../icons";
import { useShell } from "../app/shellContext";
import { useSessionLookup } from "../app/lookups";

/** 万 tokens of a usage row: `wan` is optional in the contract, `tokens` is not. */
function wan(row: { wan?: number | null; tokens: number }): number {
  return row.wan ?? Math.round(row.tokens / 10_000);
}

/** `#/usage`: token charts by day/agent/model/thing. */
export function UsageView() {
  const shell = useShell();
  const { data: u } = useUsage();
  const [table, setTable] = useState(false);
  const lookup = useSessionLookup();
  if (!u) return <div className="body" data-sk="usage" />;

  const days = u.by_day ?? [];
  const max = Math.max(1, ...days.map((d) => wan(d)));
  const last = days.length - 1;
  const week = u.week_total_tokens
    ? Math.round(u.week_total_tokens / 10000)
    : (u.by_day ?? []).reduce((n, d) => n + wan(d), 0);
  const agents = u.today_by_agent ?? [];
  const models = u.today_by_model ?? [];
  const things = u.today_by_thing ?? [];
  const agentsMax = Math.max(1, ...agents.map((a) => wan(a)));
  const modelMax = Math.max(1, ...models.map((m) => wan(m)));
  const rest = u.today_rest_tokens ? Math.round(u.today_rest_tokens / 10000) : 0;
  const thingMax = Math.max(1, rest, ...things.map((t) => wan(t)));
  const today = days[last] ? wan(days[last]) : 0;

  return (
    <div className="body" data-sk="usage">
      <button type="button" className="backlink" onClick={() => shell.go("set")}>
        <Icon name="back" />
        设置
      </button>
      <div className="page usage">
        <div className="pagehead">
          <h1>用量</h1>
        </div>
        <dl className="totals">
          <div>
            <dt>今天</dt>
            <dd>
              {today} <span>万 token</span>
            </dd>
          </div>
          <div>
            <dt>最近 7 天</dt>
            <dd>
              {week} <span>万 token</span>
            </dd>
          </div>
        </dl>
        <div className="sect">
          <h2>每天</h2>
          <span className="sp" />
          <Segmented
            label="每天的用量"
            value={table ? "1" : ""}
            onChange={(v) => setTable(v === "1")}
            options={[
              { value: "", label: "图" },
              { value: "1", label: "表" },
            ]}
          />
        </div>
        {table ? (
          <div className="rows daytable">
            {[...days].reverse().map((d, i) => (
              <div key={d.date} className="rowline">
                <span className="x">{i === 0 ? "今天" : d.date.slice(5)}</span>
                <span className="v">{wan(d)} 万</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="dcols">
            {days.map((d, i) => (
              <div key={d.date} className={`dcol${i === last ? " now" : ""}`} title={`${d.date} ${wan(d)} 万`} tabIndex={0}>
                <span className="v">{wan(d)} 万</span>
                <i style={{ "--share": wan(d) / max } as CSSProperties} />
                <span className="d">{i === last ? "今天" : d.date.slice(5)}</span>
              </div>
            ))}
          </div>
        )}
        <div className="usagepair">
          <section>
            <h2 className="sect">今天，按助手</h2>
            {agents.map((a) => (
              <UsageBar
                key={a.actor.id}
                name={
                  <>
                    <Aic actor={a.actor} size="sm" />
                    {a.actor.name}
                  </>
                }
                value={wan(a)}
                max={agentsMax}
              />
            ))}
          </section>
          <section>
            <h2 className="sect">今天，按模型</h2>
            {models.map((m) => (
              <UsageBar key={m.model} name={<span className="mono">{m.model}</span>} about={m.used_by_label} value={wan(m)} max={modelMax} />
            ))}
          </section>
        </div>
        <h2 className="sect">今天，按对话</h2>
        {things.map((t) => (
          <UsageBar
            key={t.label}
            name={t.label}
            about={lookup(t.session_id)?.actor.name}
            value={wan(t)}
            max={thingMax}
            onOpen={t.session_id ? () => shell.openSession(t.session_id!) : undefined}
          />
        ))}
        <UsageBar name="其他" value={rest} max={thingMax} />
      </div>
    </div>
  );
}

/** One line of a ranking: its share of the largest as a bar. */
function UsageBar({
  name,
  about,
  value,
  max,
  onOpen,
}: {
  name: ReactNode;
  about?: string | null;
  value: number;
  max: number;
  onOpen?: () => void;
}) {
  const inner = (
    <>
      <span className="nm">
        {name}
        {about ? <span className="dim el">{about}</span> : null}
      </span>
      <span className="v">{value} 万</span>
      <span className="track">
        <i style={{ width: `${value ? Math.max(1.5, (value / max) * 100) : 0}%` }} />
      </span>
    </>
  );
  return onOpen ? (
    <button type="button" className="usagebar" onClick={onOpen}>
      {inner}
    </button>
  ) : (
    <div className="usagebar">{inner}</div>
  );
}
