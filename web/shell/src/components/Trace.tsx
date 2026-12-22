import type { CSSProperties } from "react";
import { clock, type ThingTrace, type TraceLane, type TraceStep } from "../api/types";
import { Aic, Pav } from "./Avatar";
import { Markdown } from "./Markdown";

/**
 * Lane layout (`.lanes`): 52px time column + per-lane columns sized by role
 * (owner .75fr, agent/worker 1.3fr, person 1fr). Hand-offs span columns with
 * an arrow; on mobile the heads/guides hide and hand-offs become inline text.
 */
export function TraceLanes({ trace }: { trace: ThingTrace }) {
  const idx = new Map(trace.lanes.map((l, i) => [l.id, i]));
  const cols = trace.lanes
    .map((l) => `minmax(0,${l.actor.kind === "owner" ? ".75fr" : l.actor.kind === "person" ? "1fr" : "1.3fr"})`)
    .join(" ");

  return (
    <div className="lanes" style={{ "--cols": cols } as CSSProperties}>
      <div className="lane-guides">
        <i />
        {trace.lanes.map((l) => (
          <i key={l.id} />
        ))}
      </div>
      <div className="lane-heads">
        <div />
        {trace.lanes.map((l) => (
          <LaneHead key={l.id} lane={l} />
        ))}
      </div>
      {trace.steps.map((e, i) =>
        e.kind === "handoff" && e.handoff_to_lane ? (
          <HandOff key={`h${i}`} step={e} lanes={trace.lanes} index={idx} />
        ) : (
          <LaneEvent key={`e${i}`} step={e} lanes={trace.lanes} index={idx} />
        ),
      )}
    </div>
  );
}

function LaneHead({ lane }: { lane: TraceLane }) {
  return (
    <div className="lane-head">
      {lane.actor.kind === "agent" || lane.actor.kind === "worker" ? (
        <Aic actor={lane.actor} />
      ) : lane.actor.kind === "owner" ? (
        <span className="aic me">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7} aria-hidden="true">
            <circle cx="12" cy="8.5" r="3.5" />
            <path d="M5 20c.8-3.6 3.6-5.5 7-5.5s6.2 1.9 7 5.5" />
          </svg>
        </span>
      ) : (
        <Pav name={lane.initial ?? lane.actor.name} />
      )}
      <div style={{ minWidth: 0 }}>
        <div className="nm">{lane.actor.name}</div>
        <div className="sb">{lane.subtitle ?? ""}</div>
      </div>
    </div>
  );
}

function LaneEvent({
  step: e,
  lanes,
  index,
}: {
  step: TraceStep;
  lanes: TraceLane[];
  index: Map<string, number>;
}) {
  const li = index.get(e.lane) ?? 0;
  const lane = lanes[li];
  const cls = e.pending ? "pending" : e.owner ? "mine" : e.kind === "message" ? "said" : "";
  return (
    <div className="lane-row">
      <div className="lane-time">{clock(e.at)}</div>
      <div className={`ev ${cls}`} style={{ gridColumn: li + 2 }}>
        <div className="who-m">{lane?.actor.name}</div>
        {e.text ? <Markdown text={e.text} /> : null}
        {e.tools && e.tools.length ? (
          <div className="tools">
            {e.tools.map((t, i) => (
              <div key={i} className="tool">
                {t}
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}

function HandOff({
  step: e,
  lanes,
  index,
}: {
  step: TraceStep;
  lanes: TraceLane[];
  index: Map<string, number>;
}) {
  const a = index.get(e.lane) ?? 0;
  const b = index.get(e.handoff_to_lane ?? "") ?? 0;
  const toOwner = lanes[b]?.actor.kind === "owner";
  const s = Math.min(a, b);
  const en = Math.max(a, b);
  const inset = `${(50 / (en - s + 1)).toFixed(3)}%`;
  const nameOf = (i: number) => lanes[i]?.actor.name ?? "";
  return (
    <div className="lane-row">
      <div className="lane-time" />
      <div className={`hand ${b > a ? "r" : "l"} ${toOwner ? "toMe" : ""}`} style={{ gridColumn: `${s + 2}/${en + 3}` }}>
        <div style={{ position: "absolute", top: 0, bottom: 0, left: inset, right: inset }}>
          <span className="ln" />
          <span className="hd" />
        </div>
        <span className="lb" style={{ left: inset, right: inset }}>
          {e.handoff_label ?? e.text}
          <span className="lb-names">
            ：{nameOf(a)} 交给 {nameOf(b)}
          </span>
        </span>
      </div>
    </div>
  );
}

/** Raw records view (`.raw pre`); lines are preformatted text from the mapper. */
export function RawRecords({ lines }: { lines: Array<{ time: string; event: string; body: string }> }) {
  return (
    <div className="raw">
      <pre>
        {lines.map((l, i) => (
          <span key={i}>
            {l.time.padEnd(6)} <b>{l.event}</b>    {l.body}
            {"\n"}
          </span>
        ))}
      </pre>
    </div>
  );
}
