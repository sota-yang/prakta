import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, test, vi } from "vitest";
import type { TerminalFrame } from "../api/live";
import type { LiveClientMessage } from "../api/types";
import { BranchTerminal } from "./TerminalPane";

// xterm needs a real layout engine; a recording stand-in is enough to check
// the wiring between it and the live socket.
const fake = vi.hoisted(() => {
  const terms: FakeTerm[] = [];
  class FakeTerm {
    cols = 80;
    rows = 24;
    written: string[] = [];
    resets = 0;
    disposed = false;
    options: Record<string, unknown>;
    dataHandler: ((d: string) => void) | undefined;
    resizeHandler: ((s: { cols: number; rows: number }) => void) | undefined;
    constructor(options: Record<string, unknown>) {
      this.options = options;
      terms.push(this);
    }
    loadAddon() {}
    open() {}
    focus() {}
    reset() {
      this.resets += 1;
    }
    write(d: string) {
      this.written.push(d);
    }
    onData(h: (d: string) => void) {
      this.dataHandler = h;
      return { dispose: () => (this.dataHandler = undefined) };
    }
    onResize(h: (s: { cols: number; rows: number }) => void) {
      this.resizeHandler = h;
      return { dispose: () => (this.resizeHandler = undefined) };
    }
    dispose() {
      this.disposed = true;
    }
  }
  return { terms, FakeTerm };
});
const terms = fake.terms;
vi.mock("@xterm/xterm", () => ({ Terminal: fake.FakeTerm }));
vi.mock("@xterm/addon-fit", () => ({
  FitAddon: class {
    fit() {}
  },
}));

class FakeLive {
  sent: LiveClientMessage[] = [];
  held = new Map<string, number>();
  log: string[] = [];
  listeners = new Map<string, (f: TerminalFrame) => void>();
  onTerminal(topic: string, l: (f: TerminalFrame) => void) {
    this.log.push(`listen ${topic}`);
    this.listeners.set(topic, l);
    return () => this.listeners.delete(topic);
  }
  retain(topic: string) {
    this.log.push(`retain ${topic}`);
    this.held.set(topic, (this.held.get(topic) ?? 0) + 1);
    return () => {
      this.log.push(`release ${topic}`);
      this.held.set(topic, (this.held.get(topic) ?? 1) - 1);
    };
  }
  send(m: LiveClientMessage) {
    this.sent.push(m);
  }
  frame(f: TerminalFrame) {
    act(() => this.listeners.get(f.topic)?.(f));
  }
}
let live: FakeLive;
vi.mock("../api/LiveProvider", () => ({ useLive: () => live }));

beforeEach(() => {
  terms.length = 0;
  live = new FakeLive();
  globalThis.ResizeObserver ??= class {
    observe() {}
    disconnect() {}
    unobserve() {}
  } as unknown as typeof ResizeObserver;
});

const topic = "terminal:branch:relaydesk/fix-502";

describe("the branch terminal", () => {
  test("listens before it subscribes, then relays output, typing and resizes", () => {
    const view = render(<BranchTerminal topic={topic} />);
    expect(live.log).toEqual([`listen ${topic}`, `retain ${topic}`]);
    expect(screen.getByText("正在打开终端")).toBeInTheDocument();
    const term = terms[0]!;

    live.frame({ op: "open", topic, cols: 120, rows: 30 });
    expect(term.resets).toBe(1);
    expect(live.sent).toEqual([{ op: "resize", topic, cols: 80, rows: 24 }]);
    expect(screen.queryByText("正在打开终端")).toBeNull();

    live.frame({ op: "output", topic, data: "fix-502 $ " });
    expect(term.written).toEqual(["fix-502 $ "]);
    term.dataHandler!("ls\r");
    term.resizeHandler!({ cols: 100, rows: 40 });
    expect(live.sent.slice(1)).toEqual([
      { op: "input", topic, data: "ls\r" },
      { op: "resize", topic, cols: 100, rows: 40 },
    ]);

    // A reconnect replays the scrollback after a new open: the screen starts over.
    live.frame({ op: "open", topic, cols: 100, rows: 40 });
    expect(term.resets).toBe(2);

    view.unmount();
    expect(live.held.get(topic)).toBe(0);
    expect(term.disposed).toBe(true);
  });

  test("an exited shell can be reopened, which subscribes afresh", () => {
    render(<BranchTerminal topic={topic} />);
    live.frame({ op: "open", topic, cols: 120, rows: 30 });
    live.frame({ op: "exit", topic, code: 0 });
    expect(screen.getByText("终端退出了（0）")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "重新打开" }));
    expect(live.log.slice(-3)).toEqual([`release ${topic}`, `listen ${topic}`, `retain ${topic}`]);
    expect(terms[0]!.disposed).toBe(true);
    expect(screen.getByText("正在打开终端")).toBeInTheDocument();
  });

  test("says why when no shell could open", () => {
    render(<BranchTerminal topic={topic} />);
    live.frame({ op: "exit", topic, code: -1, reason: "machine main is not connected" });
    expect(screen.getByText("没能打开终端：machine main is not connected")).toBeInTheDocument();
  });
});
