import { useEffect, useState } from "react";
import { useLiveStatus } from "../api/LiveProvider";

/** A first connect that takes longer than this (a proxy that drops the
 *  upgrade, say) shows too; a normal page load never flashes it. */
const SLOW_CONNECT_MS = 3000;

/** A small pill while the live socket is down: what shows may be stale. */
export function LiveIndicator() {
  const status = useLiveStatus();
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    if (status !== "connecting") return;
    const t = window.setTimeout(() => setSlow(true), SLOW_CONNECT_MS);
    return () => {
      window.clearTimeout(t);
      setSlow(false);
    };
  }, [status]);
  if (status === "open" || (status === "connecting" && !slow)) return null;
  return (
    <div className="live-off" role="status" title="实时更新已断开，页面内容可能不是最新的">
      <span className="dot" />
      {status === "closed" ? "连接已断开，正在重连…" : "正在连接服务器…"}
    </div>
  );
}
