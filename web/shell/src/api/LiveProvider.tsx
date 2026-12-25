import { useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { api } from "./client";
import { LiveClient, liveUrl, type LiveStatus } from "./live";
import { applyLiveFrame } from "./liveCache";

const LiveContext = createContext<LiveClient | null>(null);

/** Owns the one `/api/live` socket for the signed-in shell. */
export function LiveProvider({ children, url }: { children: ReactNode; url?: string }) {
  const qc = useQueryClient();
  const [client] = useState(
    () =>
      new LiveClient({
        url: url ?? liveUrl(),
        onData: (frame) => applyLiveFrame(qc, frame),
        // A refused upgrade is indistinguishable from a network drop; ask HTTP,
        // whose 401 middleware flips the shell to the login screen.
        onRefused: () => void api.GET("/api/auth/session"),
      }),
  );
  useEffect(() => {
    client.start();
    const wake = () => document.visibilityState === "visible" && client.wake();
    document.addEventListener("visibilitychange", wake);
    window.addEventListener("online", wake);
    return () => {
      document.removeEventListener("visibilitychange", wake);
      window.removeEventListener("online", wake);
      client.stop();
    };
  }, [client]);
  return <LiveContext.Provider value={client}>{children}</LiveContext.Provider>;
}

export function useLive(): LiveClient | null {
  return useContext(LiveContext);
}

/** Subscribes to live topics while the caller is mounted. */
export function useLiveTopics(topics: ReadonlyArray<string | null | undefined>) {
  const client = useLive();
  const key = topics.filter(Boolean).join("|");
  useEffect(() => {
    if (!client || !key) return;
    const releases = key.split("|").map((t) => client.retain(t));
    return () => releases.forEach((r) => r());
  }, [client, key]);
}

/** The live socket's state; `open` when there is no socket (tests, mock off). */
export function useLiveStatus(): LiveStatus {
  const client = useLive();
  const subscribe = useCallback((cb: () => void) => client?.onStatus(cb) ?? (() => {}), [client]);
  const get = useCallback((): LiveStatus => client?.status ?? "open", [client]);
  return useSyncExternalStore(subscribe, get, get);
}
