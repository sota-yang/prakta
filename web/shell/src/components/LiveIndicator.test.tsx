import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import { LiveProvider } from "../api/LiveProvider";
import { LiveIndicator } from "./LiveIndicator";

class FakeSocket {
  static all: FakeSocket[] = [];
  readyState = 0;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  constructor(readonly url: string) {
    FakeSocket.all.push(this);
  }
  send() {}
  close() {
    this.readyState = 3;
    this.onclose?.();
  }
  open() {
    this.readyState = 1;
    this.onopen?.();
  }
}

beforeEach(() => {
  vi.useFakeTimers();
  FakeSocket.all = [];
  vi.stubGlobal("WebSocket", FakeSocket);
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function mount() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <LiveProvider url="ws://x/api/live">
        <LiveIndicator />
      </LiveProvider>
    </QueryClientProvider>,
  );
}

describe("LiveIndicator", () => {
  test("hidden while connected; shows while the socket reconnects", () => {
    mount();
    expect(screen.queryByRole("status")).toBeNull();
    act(() => FakeSocket.all[0]!.open());
    expect(screen.queryByRole("status")).toBeNull();
    act(() => FakeSocket.all[0]!.close());
    expect(screen.getByRole("status")).toHaveTextContent("连接已断开，正在重连…");
    act(() => vi.advanceTimersByTime(600));
    act(() => FakeSocket.all[1]!.open());
    expect(screen.queryByRole("status")).toBeNull();
  });

  test("a first connect that hangs shows after a few seconds, never at once", () => {
    mount();
    act(() => vi.advanceTimersByTime(1000));
    expect(screen.queryByRole("status")).toBeNull();
    act(() => vi.advanceTimersByTime(2500));
    expect(screen.getByRole("status")).toHaveTextContent("正在连接服务器…");
    act(() => FakeSocket.all[0]!.open());
    expect(screen.queryByRole("status")).toBeNull();
  });
});
