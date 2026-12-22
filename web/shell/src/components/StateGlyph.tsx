import { Icon } from "../icons";
import { glyphOf, type Glyph, type SessionStatus } from "../api/types";

const STATE_LABELS: Record<SessionStatus | Glyph, string> = {
  idle: "空闲",
  running: "运行中",
  waiting: "等待处理",
  done: "已完成",
  failed: "失败",
  cancelled: "已取消",
  interrupted: "已中断",
  run: "运行中",
  wait: "等待处理",
  err: "失败",
  upd: "有更新",
};

/**
 * State dot/ring/check/square (prototype `st()`, L1386).
 * `upd` is the small filled dot used for available plugin updates.
 */
export function StateGlyph({
  state,
  className,
}: {
  state?: SessionStatus | Glyph | null;
  className?: string;
}) {
  const g = glyphOf(state);
  const label = STATE_LABELS[state ?? "idle"];
  return (
    <span
      className={`st ${g}${className ? ` ${className}` : ""}`}
      role="img"
      aria-label={label}
    >
      {g === "done" ? <Icon name="check" /> : null}
    </span>
  );
}
