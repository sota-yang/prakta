import { useMemo, useState } from "react";
import { useSessionTrace } from "../api/queries";
import { cjkSpace, type TraceStep } from "../api/types";
import { PaneHead } from "../frame/Page";
import { Icon } from "../icons";
import { Button, cx } from "../ui/controls";
import { Markdown } from "../ui/Markdown";
import { ActorMark } from "../ui/marks";
import { clock } from "../ui/when";

/** Everyone's steps of a task in one row of time, for finding out what happened. */
export function TracePane({ sessionId, back }: { sessionId: string; back: () => void }) {
  const { data, isError } = useSessionTrace(sessionId);
  const [raw, setRaw] = useState(false);
  const lanes = useMemo(() => new Map(data?.trace.lanes.map((l) => [l.id, l.actor])), [data]);
  const nameOf = (lane: string | null | undefined) => lanes.get(lane ?? "")?.name ?? "";
  const told = (s: TraceStep) =>
    s.kind !== "handoff" || !s.handoff_to_lane
      ? (s.text ?? "")
      : lanes.get(s.handoff_to_lane)?.kind === "owner"
        ? "来问你"
        : cjkSpace(`交给${nameOf(s.handoff_to_lane)}：${s.handoff_label ?? s.text ?? ""}`);
  return (
    <>
      <PaneHead title="过程" back={back}>
        {data?.raw_entries?.length ? (
          <Button kind="quiet" on={raw} onClick={() => setRaw(!raw)}>
            原始记录
          </Button>
        ) : null}
      </PaneHead>
      <div className="pb">
        {!data ? (
          isError ? (
            <p className="none">没取到过程，过一会儿再试</p>
          ) : (
            <span className="spin" />
          )
        ) : raw ? (
          <pre className="plain">
            {data.raw_entries?.map((e) => `${clock(e.at)}  ${e.kind}  ${e.speaker.name}  ${e.text ?? ""}`.trimEnd()).join("\n")}
          </pre>
        ) : data.trace.steps.length ? (
          <ol className="trace">
            {data.trace.steps.map((s, i) => {
              const who = lanes.get(s.lane);
              return (
                <li key={i} className={cx(s.kind, s.pending && "pending")}>
                  <time>{s.at ? clock(s.at) : ""}</time>
                  {who ? <ActorMark actor={who} /> : <Icon name="dot" />}
                  <div className="x">
                    <small>{who?.name}</small>
                    {told(s) ? <Markdown text={told(s)} /> : null}
                    {s.tools?.length ? (
                      <ul>
                        {s.tools.map((t, n) => (
                          <li key={n} className="el">
                            {t}
                          </li>
                        ))}
                      </ul>
                    ) : null}
                  </div>
                </li>
              );
            })}
          </ol>
        ) : (
          <p className="none">还没有步骤</p>
        )}
      </div>
    </>
  );
}
