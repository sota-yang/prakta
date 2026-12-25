import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { LiveClient } from "./live";
import type { LiveDataFrame } from "./types";

/** A WebSocket double the test drives by hand. */
class FakeSocket {
  static all: FakeSocket[] = [];
  readyState = 0;
  sent: unknown[] = [];
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  constructor(readonly url: string) {
    FakeSocket.all.push(this);
  }
  send(raw: string) {
    this.sent.push(JSON.parse(raw));
  }
  close() {
    this.readyState = 3;
    this.onclose?.();
  }
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
  push(msg: unknown) {
    this.onmessage?.({ data: JSON.stringify(msg) });
  }
}

function client(onData = vi.fn(), onRefused = vi.fn()) {
  const c = new LiveClient({
    url: "ws://x/api/live",
    onData,
    onRefused,
    pingMs: 1000,
    pongTimeoutMs: 500,
    socketFactory: (u) => new FakeSocket(u) as unknown as WebSocket,
  });
  return { c, onData, onRefused };
}

beforeEach(() => {
  vi.useFakeTimers();
  FakeSocket.all = [];
});
afterEach(() => vi.useRealTimers());

describe("LiveClient", () => {
  test("topics are reference counted: first holder subscribes, last unsubscribes", () => {
    const { c } = client();
    c.start();
    const ws = FakeSocket.all[0]!;
    ws.open();
    const a = c.retain("session:w502");
    const b = c.retain("session:w502");
    a();
    b();
    expect(ws.sent).toEqual([
      { op: "subscribe", topics: ["session:w502"] },
      { op: "unsubscribe", topics: ["session:w502"] },
    ]);
  });

  test("reconnects with backoff and subscribes every held topic again", () => {
    const { c } = client();
    c.retain("tree");
    c.retain("asks");
    c.start();
    FakeSocket.all[0]!.open();
    expect(FakeSocket.all[0]!.sent).toEqual([{ op: "subscribe", topics: ["tree", "asks"] }]);
    FakeSocket.all[0]!.close();
    vi.advanceTimersByTime(600);
    const second = FakeSocket.all[1]!;
    second.open();
    expect(second.sent).toEqual([{ op: "subscribe", topics: ["tree", "asks"] }]);
  });

  test("pings on an interval and drops a socket whose pong never comes", () => {
    const { c } = client();
    c.start();
    const ws = FakeSocket.all[0]!;
    ws.open();
    vi.advanceTimersByTime(1000);
    expect(ws.sent).toContainEqual({ op: "ping" });
    ws.push({ op: "pong" });
    vi.advanceTimersByTime(1000);
    vi.advanceTimersByTime(600);
    expect(ws.readyState).toBe(3);
    vi.advanceTimersByTime(600);
    expect(FakeSocket.all.length).toBe(2);
  });

  test("looked at again, it connects at once, or finds out soon that its socket is dead", () => {
    const { c } = client();
    c.start();
    for (let i = 0; i < 4; i++) {
      FakeSocket.all.at(-1)!.close();
      vi.advanceTimersByTime(20_000);
    }
    FakeSocket.all.at(-1)!.close();
    const before = FakeSocket.all.length;
    c.wake();
    expect(FakeSocket.all).toHaveLength(before + 1);
    vi.advanceTimersByTime(20_000);
    expect(FakeSocket.all).toHaveLength(before + 1);

    const dead = FakeSocket.all.at(-1)!;
    dead.open();
    dead.close = () => {};
    c.wake();
    expect(dead.sent).toContainEqual({ op: "ping" });
    vi.advanceTimersByTime(3_200);
    expect(FakeSocket.all).toHaveLength(before + 2);

    // One that hangs while it connects is given up as well.
    FakeSocket.all.at(-1)!.close = () => {};
    c.wake();
    vi.advanceTimersByTime(3_200);
    expect(FakeSocket.all).toHaveLength(before + 3);

    const alive = FakeSocket.all.at(-1)!;
    alive.open();
    c.wake();
    alive.push({ op: "pong" });
    vi.advanceTimersByTime(900);
    expect(c.status).toBe("open");
    c.stop();
    c.wake();
    expect(FakeSocket.all).toHaveLength(before + 3);
  });

  test("data frames go to onData; terminal frames to their topic listener", () => {
    const { c, onData } = client();
    const term = vi.fn();
    c.onTerminal("terminal:w502", term);
    c.start();
    const ws = FakeSocket.all[0]!;
    ws.open();
    const f: LiveDataFrame = { topic: "asks", op: "snapshot", data: [] };
    ws.push(f);
    ws.push({ op: "output", topic: "terminal:w502", data: "42 passed\r\n" });
    expect(onData).toHaveBeenCalledWith(f);
    expect(term).toHaveBeenCalledWith({ op: "output", topic: "terminal:w502", data: "42 passed\r\n" });
  });

  test("status goes connecting -> open -> closed on a drop -> open on reconnect", () => {
    const { c } = client();
    const seen: string[] = [];
    c.onStatus(() => seen.push(c.status));
    expect(c.status).toBe("connecting");
    c.start();
    FakeSocket.all[0]!.close();
    expect(c.status).toBe("connecting");
    vi.advanceTimersByTime(600);
    FakeSocket.all[1]!.open();
    FakeSocket.all[1]!.close();
    expect(c.status).toBe("closed");
    vi.advanceTimersByTime(1100);
    FakeSocket.all[2]!.open();
    expect(seen).toEqual(["open", "closed", "open"]);
    c.stop();
    expect(c.status).toBe("closed");
  });

  test("a socket refused before opening reports it (the shell then checks auth)", () => {
    const { c, onRefused } = client();
    c.start();
    FakeSocket.all[0]!.close();
    expect(onRefused).toHaveBeenCalledTimes(1);
    c.stop();
  });
});
