import { useQueryClient, type Query } from "@tanstack/react-query";
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { ApiError } from "../api/client";
import { useLiveStatus } from "../api/LiveProvider";

/** A first connect that takes longer than this (a proxy that drops the
 *  upgrade, say) shows too; a normal page load never flashes it. */
const SLOW_CONNECT_MS = 3000;

/** On screen, and not read because of the server or the network; a page says itself what it does not find. */
const unread = (q: Query) =>
  q.isActive() && q.state.status === "error" && !(q.state.error instanceof ApiError && q.state.error.status < 500);

/** Says so while what shows may be stale or missing. */
export function ConnectionNotice() {
  const status = useLiveStatus();
  const [slow, setSlow] = useState(false);
  const qc = useQueryClient();
  const cache = qc.getQueryCache();
  const missing = useSyncExternalStore(
    useCallback((cb) => cache.subscribe(cb), [cache]),
    () => cache.getAll().some(unread),
  );
  useEffect(() => {
    if (status !== "connecting") return;
    const t = window.setTimeout(() => setSlow(true), SLOW_CONNECT_MS);
    return () => {
      window.clearTimeout(t);
      setSlow(false);
    };
  }, [status]);
  if (status === "closed" || (status === "connecting" && slow)) {
    return (
      <div id="offline" role="status" title="页面上的内容可能不是最新的">
        <span className="dot err" />
        {status === "closed" ? "连接已断开，正在重连…" : "正在连接服务器…"}
      </div>
    );
  }
  if (!missing) return null;
  return (
    <div id="offline" role="status">
      <span className="dot err" />
      有内容没取到
      <button type="button" className="tx" onClick={() => void qc.refetchQueries({ predicate: unread })}>
        再试一次
      </button>
    </div>
  );
}
