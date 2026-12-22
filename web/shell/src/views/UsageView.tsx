import { useState } from "react";
import { useUsage } from "../api/queries";
import { MRow } from "../components/Overview";
import { Segmented } from "../components/controls";
import { Aic } from "../components/Avatar";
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
  const thingMax = Math.max(1, ...things.map((t) => wan(t)));
  const todayWan = days[last] ? wan(days[last]) : 0;

  return (
    <div className="body" data-sk="usage">
      <div className="usg">
        <div className="figs two">
          <div className="fig">
            <b>
              {todayWan}
              <i>万</i>
            </b>
            <span>今天的 token</span>
          </div>
          <div className="fig">
            <b>
              {week}
              <i>万</i>
            </b>
            <span>这 7 天</span>
          </div>
        </div>
        <h3>
          每天
          <span className="sp" />
          <Segmented
            value={table ? "1" : ""}
            onChange={(v) => setTable(v === "1")}
            options={[
              { value: "", label: "图" },
              { value: "1", label: "表" },
            ]}
          />
        </h3>
        {table ? (
          <div className="utable">
            {[...days].reverse().map((d, i) => (
              <div key={d.date} className="crow">
                <span className="t">{i === 0 ? "今天" : d.date.slice(5)}</span>
                <span className="r">{wan(d)} 万</span>
              </div>
            ))}
          </div>
        ) : (
          <div className="dcols">
            {days.map((d, i) => (
              <div key={d.date} className={`dcol${i === last ? " now" : ""}`} title={`${d.date} ${wan(d)} 万`} tabIndex={0}>
                <span className="v">{wan(d)} 万</span>
                <i style={{ height: `${(wan(d) / max) * 100}%` }} />
                <span className="d">{i === last ? "今天" : d.date.slice(5)}</span>
              </div>
            ))}
          </div>
        )}
        <div className="ug">
          <section>
            <h3>今天，按使用者</h3>
            {agents.map((a) => (
              <MRow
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
            <h3>今天，按模型</h3>
            {models.map((m) => (
              <MRow key={m.model} name={<span className="mono">{m.model}</span>} sub={m.used_by_label ?? undefined} value={wan(m)} max={modelMax} />
            ))}
          </section>
        </div>
        <h3>今天，按事</h3>
        {things.map((t) => {
          const s = lookup(t.session_id);
          return (
            <MRow
              key={t.label}
              name={t.label}
              sub={s?.actor.name}
              value={wan(t)}
              max={thingMax}
              onClick={t.session_id ? () => shell.openSession(t.session_id!) : undefined}
            />
          );
        })}
        <MRow name="其他" value={u.today_rest_tokens ? Math.round(u.today_rest_tokens / 10000) : 0} max={thingMax} />
      </div>
    </div>
  );
}
