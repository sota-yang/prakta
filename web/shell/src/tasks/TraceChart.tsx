import { useState, type CSSProperties, type PointerEvent } from "react";
import type { TraceStep } from "../api/types";
import { tokensText } from "../settings/tokensText";
import { cx } from "../ui/controls";
import { clock } from "../ui/when";

const saidOf = (call: TraceStep, number: number) => {
  const what = call.tokens
    ? `${tokensText(call.tokens.input)} tokens，其中缓存 ${tokensText(call.tokens.cached)}`
    : { running: "进行中", failed: "失败", done: "已停止" }[call.state];
  return `第 ${number} 次，${clock(call.at)}：${what}`;
};

/**
 * One column per model call, as high as what it read. The rows below carry the
 * same numbers and open the same calls, so the keyboard passes it by.
 */
export function TraceChart({ calls, onPick }: { calls: readonly TraceStep[]; onPick: (id: string) => void }) {
  const [at, setAt] = useState<number | null>(null);
  const most = Math.max(1, ...calls.map((c) => c.tokens?.input ?? 0));
  const pointed = at === null ? undefined : calls[at];
  // By place, not by column: with hundreds of calls one is thinner than a pixel.
  const under = ({ clientX, currentTarget }: { clientX: number; currentTarget: Element }) => {
    const { left, width } = currentTarget.getBoundingClientRect();
    return Math.min(calls.length - 1, Math.max(0, Math.floor(((clientX - left) / Math.max(1, width)) * calls.length)));
  };
  const point = (e: PointerEvent<HTMLElement>) => setAt(under(e));
  return (
    <figure className="calls">
      <figcaption>
        <span className="x el">{pointed ? saidOf(pointed, at! + 1) : `每次调用读取的上下文，最多 ${tokensText(most)}`}</span>
        <span className="key fresh">新内容</span>
        <span className="key">缓存</span>
      </figcaption>
      <button
        type="button"
        tabIndex={-1}
        aria-label={`每次调用读取的上下文，最多 ${tokensText(most)} tokens`}
        className={cx(calls.length > 60 && "many", calls.length > 160 && "most")}
        onPointerMove={point}
        onPointerLeave={() => setAt(null)}
        onClick={(e) => onPick(calls[under(e)]!.id)}
      >
        {calls.map((call, i) => {
          const { input = 0, cached = 0 } = call.tokens ?? {};
          return (
            <span key={call.id} className={i === at ? "at" : undefined}>
              {call.tokens ? (
                <>
                  <i className="fresh" style={{ "--share": Math.max(0, input - cached) / most } as CSSProperties} />
                  {cached ? <i style={{ "--share": cached / most } as CSSProperties} /> : null}
                </>
              ) : (
                <i className={call.state === "failed" ? "lost" : "fresh"} />
              )}
            </span>
          );
        })}
      </button>
    </figure>
  );
}
