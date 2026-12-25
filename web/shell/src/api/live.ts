import type { LiveClientMessage, LiveDataFrame, LiveServerMessage } from "./types";

export type TerminalFrame = Extract<LiveServerMessage, { op: "open" | "output" | "exit" }>;

/** `connecting` before the first open, `open` while connected, `closed`
 *  while reconnecting after a drop (or once stopped). */
export type LiveStatus = "connecting" | "open" | "closed";

interface LiveOptions {
  url: string;
  onData: (frame: LiveDataFrame) => void;
  /** Called when the socket could not open; the caller checks auth over HTTP. */
  onRefused?: () => void;
  pingMs?: number;
  /** Close and reconnect when a pong takes longer than this. */
  pongTimeoutMs?: number;
  /** The same once the page is looked at again. */
  wakeTimeoutMs?: number;
  maxBackoffMs?: number;
  socketFactory?: (url: string) => WebSocket;
}

/**
 * The single `/api/live` socket. Topics are reference counted: the first
 * holder subscribes, the last one unsubscribes. On reconnect every held topic
 * is subscribed again, and the server answers each with a fresh snapshot.
 */
export class LiveClient {
  private ws: WebSocket | null = null;
  private topics = new Map<string, number>();
  private terminalListeners = new Map<string, Set<(f: TerminalFrame) => void>>();
  private backoff = 500;
  private retryTimer: ReturnType<typeof setTimeout> | undefined;
  private pingTimer: ReturnType<typeof setInterval> | undefined;
  private pongTimer: ReturnType<typeof setTimeout> | undefined;
  private everOpened = false;
  private stopped = true;
  private state: LiveStatus = "connecting";
  private statusListeners = new Set<() => void>();

  constructor(private readonly opts: LiveOptions) {}

  start() {
    if (!this.stopped) return;
    this.stopped = false;
    this.open();
  }

  stop() {
    this.stopped = true;
    clearTimeout(this.retryTimer);
    this.clearPing();
    const ws = this.ws;
    this.ws = null;
    if (ws && ws.readyState <= 1) ws.close();
    this.setStatus("closed");
  }

  /** The page is looked at again. A phone stops it in the background, and its socket may be dead without knowing. */
  wake() {
    if (this.stopped) return;
    this.backoff = 500;
    if (this.ws) {
      this.ping(this.opts.wakeTimeoutMs ?? 2_500);
      return;
    }
    clearTimeout(this.retryTimer);
    this.open();
  }

  get status(): LiveStatus {
    return this.state;
  }

  /** Calls `listener` whenever `status` changes; returns the unsubscribe. */
  onStatus(listener: () => void): () => void {
    this.statusListeners.add(listener);
    return () => {
      this.statusListeners.delete(listener);
    };
  }

  private setStatus(next: LiveStatus) {
    if (next === this.state) return;
    this.state = next;
    this.statusListeners.forEach((l) => l());
  }

  /** Holds a topic until the returned release function is called. */
  retain(topic: string): () => void {
    const n = this.topics.get(topic) ?? 0;
    this.topics.set(topic, n + 1);
    if (n === 0) this.send({ op: "subscribe", topics: [topic] });
    let released = false;
    return () => {
      if (released) return;
      released = true;
      const left = (this.topics.get(topic) ?? 1) - 1;
      if (left <= 0) {
        this.topics.delete(topic);
        this.send({ op: "unsubscribe", topics: [topic] });
      } else {
        this.topics.set(topic, left);
      }
    };
  }

  heldTopics(): string[] {
    return [...this.topics.keys()];
  }

  onTerminal(topic: string, listener: (f: TerminalFrame) => void): () => void {
    let set = this.terminalListeners.get(topic);
    if (!set) {
      set = new Set();
      this.terminalListeners.set(topic, set);
    }
    set.add(listener);
    return () => {
      set.delete(listener);
    };
  }

  send(msg: LiveClientMessage) {
    if (this.ws && this.ws.readyState === 1) this.ws.send(JSON.stringify(msg));
  }

  private open() {
    const make = this.opts.socketFactory ?? ((u: string) => new WebSocket(u));
    let ws: WebSocket;
    try {
      ws = make(this.opts.url);
    } catch {
      this.scheduleRetry();
      return;
    }
    this.ws = ws;
    let opened = false;
    ws.onopen = () => {
      opened = true;
      this.everOpened = true;
      this.backoff = 500;
      const topics = this.heldTopics();
      if (topics.length) this.send({ op: "subscribe", topics });
      this.startPing();
      this.setStatus("open");
    };
    ws.onmessage = (ev) => this.handle(String(ev.data));
    ws.onclose = () => this.dropped(ws, opened);
    ws.onerror = () => {
      /* onclose follows and drives the retry */
    };
  }

  private dropped(ws: WebSocket, opened: boolean) {
    if (this.ws !== ws) return;
    this.ws = null;
    this.clearPing();
    if (!opened) this.opts.onRefused?.();
    if (this.everOpened) this.setStatus("closed");
    this.scheduleRetry();
  }

  private handle(raw: string) {
    let msg: LiveServerMessage;
    try {
      msg = JSON.parse(raw) as LiveServerMessage;
    } catch {
      return;
    }
    if (msg.op === "pong") {
      clearTimeout(this.pongTimer);
      this.pongTimer = undefined;
      return;
    }
    if (msg.op === "open" || msg.op === "output" || msg.op === "exit") {
      this.terminalListeners.get(msg.topic)?.forEach((l) => l(msg as TerminalFrame));
      return;
    }
    this.opts.onData(msg as LiveDataFrame);
  }

  private startPing() {
    this.clearPing();
    const every = this.opts.pingMs ?? 25_000;
    this.pingTimer = setInterval(() => {
      if (this.pongTimer === undefined) this.ping(this.opts.pongTimeoutMs ?? 10_000);
      else this.send({ op: "ping" });
    }, every);
  }

  private ping(waitMs: number) {
    this.send({ op: "ping" });
    clearTimeout(this.pongTimer);
    const ws = this.ws;
    this.pongTimer = setTimeout(() => {
      this.pongTimer = undefined;
      if (!ws) return;
      ws.close();
      // It can take a minute until a dead socket says that it is closed.
      this.dropped(ws, true);
    }, waitMs);
  }

  private clearPing() {
    clearInterval(this.pingTimer);
    clearTimeout(this.pongTimer);
    this.pingTimer = undefined;
    this.pongTimer = undefined;
  }

  private scheduleRetry() {
    if (this.stopped) return;
    clearTimeout(this.retryTimer);
    const wait = this.backoff;
    this.backoff = Math.min(this.backoff * 2, this.opts.maxBackoffMs ?? 10_000);
    this.retryTimer = setTimeout(() => this.open(), wait);
  }
}

export function liveUrl(): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}/api/live`;
}
