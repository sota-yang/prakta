import { useQueryClient, type Query } from "@tanstack/react-query";
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { ApiError } from "../api/client";
import { useLiveStatus } from "../api/LiveProvider";
import { useModels } from "../api/queries";
import { go } from "./route";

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
  const models = useModels().data;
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
      <div id="offline" role="status" title="页面内容可能不是最新">
        <span className="dot err" />
        {status === "closed" ? "连接已断开，正在重连…" : "正在连接服务器…"}
      </div>
    );
  }
  if (!missing) {
    // Before the way in is done there cannot be one.
    if (!models?.default_picked || models.models.length) return null;
    return (
      <div id="offline" role="status">
        <span className="dot err" />
        没有可用的模型
        <button type="button" className="tx" onClick={() => go("set/model")}>
          查看设置
        </button>
      </div>
    );
  }
  return (
    <div id="offline" role="status">
      <span className="dot err" />
      部分内容加载失败
      <button type="button" className="tx" onClick={() => void qc.refetchQueries({ predicate: unread })}>
        重试
      </button>
    </div>
  );
}
