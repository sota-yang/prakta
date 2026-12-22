import { useState } from "react";
import { useLiveTopics } from "../api/LiveProvider";
import { useSessionTrace } from "../api/queries";
import { clock, type SessionEntry, type ThingTrace } from "../api/types";
import { Segmented } from "../components/controls";
import { RawRecords, TraceLanes } from "../components/Trace";
import { Icon } from "../icons";
import { useWorkerActor } from "../app/lookups";
import { useShell } from "../app/shellContext";

/** 过程: a thing's lanes and hand-offs, or the session's raw records. */
export function TraceView({ sessionId }: { sessionId: string }) {
  const shell = useShell();
  const { data } = useSessionTrace(sessionId);
  const worker = useWorkerActor();
  useLiveTopics([data?.thing.id ? `thing:${data.thing.id}` : null, `session:${sessionId}`]);
  const [mode, setMode] = useState<"lanes" | "raw">(shell.params.get("raw") === "1" ? "raw" : "lanes");
  if (!data) return <div className="body" />;
  const hasLanes = data.trace.lanes.length > 0;
  // Lanes name workers by id; show them as the worker they are.
  const trace: ThingTrace = {
    ...data.trace,
    lanes: data.trace.lanes.map((l) => {
      const w = worker(l.actor.id);
      return w && l.actor.kind !== "worker" ? { ...l, actor: w } : l;
    }),
  };
  return (
    <div className="body" data-sk={`trace:${sessionId}`}>
      <div className="tracev">
        <div className="th">
          <Icon name="trace" />
          <h1>{data.thing.title}</h1>
          <span className="dim">{hasLanes ? "从头到尾" : "原始记录"}</span>
          <span className="sp" />
          {hasLanes ? (
            <Segmented
              value={mode}
              onChange={setMode}
              options={[
                { value: "lanes", label: "按角色分栏" },
                { value: "raw", label: "原始记录" },
              ]}
            />
          ) : null}
        </div>
        {hasLanes && mode === "lanes" ? <TraceLanes trace={trace} /> : <RawRecords lines={rawLines(data.raw_entries ?? [])} />}
      </div>
    </div>
  );
}

/** Raw record wording of the prototype (`owner.say`, `channel.in from=…`, `spawn child=…`). */
export function rawLines(entries: SessionEntry[]) {
  const out: Array<{ time: string; event: string; body: string }> = [];
  for (const e of entries) {
    if (e.kind === "divider") continue;
    const t = clock(e.at);
    const q = (s: string | null | undefined) => JSON.stringify(s ?? "");
    if (e.kind === "message") {
      if (e.speaker.kind === "owner") out.push({ time: t, event: "owner.say", body: q(e.text) });
      else if (e.speaker.kind === "person") out.push({ time: t, event: `channel.in from=${e.speaker.name}`, body: q(e.text) });
      else if (e.visible_in_chat) out.push({ time: t, event: "channel.out", body: q(e.text) });
      else out.push({ time: t, event: "say", body: q(e.text) });
    } else if (e.kind === "tool") {
      const steps = e.tools?.length ? e.tools : e.tool ? [e.tool] : [];
      for (const s of steps) {
        out.push({ time: t, event: "tool", body: `${s.name} ${s.arg ?? ""}${s.result ? ` — ${s.result}` : ""}` });
      }
    } else if (e.kind === "handoff") {
      const h = e.handoff ?? {};
      if (h.direction === "spawn") {
        out.push({ time: t, event: `spawn child=${h.child_session_id} engine=${h.child_worker} cwd=${h.cwd}`, body: q(e.text) });
      } else if (h.direction === "child_ended") {
        out.push({ time: t, event: `child.ended child=${h.child_session_id}`, body: q(e.text) });
      } else if (h.direction === "send") {
        out.push({ time: t, event: `send to=${h.to_session_id}`, body: q(e.text) });
      } else {
        out.push({ time: t, event: `inbox from=${h.from_session_id}`, body: q(e.text) });
      }
    } else if (e.kind === "ask") {
      out.push({ time: t, event: "wait owner", body: q(e.ask_id) });
    } else if (e.kind === "note") {
      out.push({ time: t, event: "note", body: q(e.text) });
    }
  }
  return out;
}
