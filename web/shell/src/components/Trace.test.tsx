import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import type { ThingTrace } from "../api/types";
import { TraceLanes } from "./Trace";

const trace: ThingTrace = {
  thing_id: "t1",
  lanes: [
    { id: "cust", actor: { kind: "person", id: "p", name: "@user1" }, initial: "L", subtitle: "Telegram 群" },
    { id: "cs", actor: { kind: "agent", id: "cs", name: "relaydesk 客服", color: "teal", icon: "headset" } },
    { id: "code", actor: { kind: "worker", id: "cc", name: "Claude Code", icon: "cc" }, subtitle: "relaydesk/fix-502" },
    { id: "me", actor: { kind: "owner", id: "owner", name: "你" } },
  ],
  steps: [
    { at: "2026-12-16T14:02:00+08:00", lane: "cust", kind: "message", text: "502" },
    { at: "2026-12-16T14:03:00+08:00", lane: "cs", kind: "tool", text: "查日志", tools: ["Bash logs"] },
    { lane: "cs", kind: "handoff", handoff_to_lane: "code", handoff_label: "起一个去改" },
    { at: "2026-12-16T14:05:00+08:00", lane: "code", kind: "tool", text: "在写", tools: ["Read x.py"] },
    { lane: "code", kind: "handoff", handoff_to_lane: "me", handoff_label: "待处理" },
    { at: "2026-12-16T14:22:00+08:00", lane: "me", kind: "message", text: "合并？", pending: true },
  ],
};

describe("TraceLanes", () => {
  test("renders one head per lane and places events in lane columns", () => {
    const { container } = render(<TraceLanes trace={trace} />);
    expect(screen.getAllByText("@user1").length).toBeGreaterThan(0);
    expect(screen.getAllByText("relaydesk 客服").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Claude Code").length).toBeGreaterThan(0);
    expect(screen.getAllByText("你").length).toBeGreaterThan(0);
    const evs = container.querySelectorAll(".lane-row .ev");
    expect(evs.length).toBe(4);
    expect(evs[0]?.getAttribute("style")).toContain("grid-column: 2");
    expect(evs[1]?.getAttribute("style")).toContain("grid-column: 3");
  });

  test("handoff spans the columns between lanes", () => {
    const { container } = render(<TraceLanes trace={trace} />);
    const hands = container.querySelectorAll(".hand");
    const col = (el: Element) => (el.getAttribute("style") ?? "").replace(/\s+/g, "");
    // cs(1) -> code(2): grid-column 3/5
    expect(col(hands[0]!)).toContain("grid-column:3/5");
    expect(hands[0]?.textContent).toContain("起一个去改");
    // code(2) -> me(3): grid-column 4/6 and toMe class
    expect(col(hands[1]!)).toContain("grid-column:4/6");
    expect(hands[1]?.className).toContain("toMe");
  });

  test("lane columns use role widths in --cols", () => {
    const { container } = render(<TraceLanes trace={trace} />);
    const lanes = container.querySelector(".lanes") as HTMLElement;
    const cols = lanes.style.getPropertyValue("--cols");
    expect(cols).toContain(".75fr");
    expect(cols).toContain("1.3fr");
    expect(cols).toContain("1fr");
  });

  test("mobile names are present inside events", () => {
    render(<TraceLanes trace={trace} />);
    expect(screen.getAllByText("relaydesk 客服").length).toBeGreaterThanOrEqual(2);
  });
});
