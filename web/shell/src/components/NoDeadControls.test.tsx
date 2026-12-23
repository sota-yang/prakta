import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import type { SessionEntry } from "../api/types";
import { example } from "../mock/examples";
import { ChangeCard } from "./AgentFiles";
import { ResultCard } from "./ResultCard";
import { A2aRow } from "./Timeline";

// A control that cannot act is not drawn as one: no button that does nothing.

const told = example<{ items: SessionEntry[] }>("listSessionEntries", "cs-group")!.items.find(
  (e) => e.handoff?.direction === "send",
)!;

describe("controls without a destination", () => {
  test("a message to an agent with no conversation yet has no chip to open it", () => {
    const onSplit = vi.fn();
    const { container, rerender } = render(<A2aRow entry={told} cb={{ onSplit }} />);
    fireEvent.click(container.querySelector(".chip")!);
    expect(onSplit).toHaveBeenCalledWith("main");

    const unknown = { ...told, handoff: { ...told.handoff, to_session_id: null } };
    rerender(<A2aRow entry={unknown} cb={{ onSplit }} />);
    expect(container.querySelector(".chip")).toBeNull();
    expect(container.textContent).toContain("发给");
  });

  test("a result card whose changes cannot be opened offers no way in", () => {
    const notes = [{ path: "a.py", why: "改了重试" }];
    const { rerender } = render(<ResultCard notes={notes} />);
    expect(screen.queryByRole("button", { name: "看改动" })).toBeNull();
    expect(screen.getByRole("button", { name: /改了重试/ })).toBeDisabled();
    const onOpen = vi.fn();
    rerender(<ResultCard notes={notes} onOpen={onOpen} />);
    fireEvent.click(screen.getByRole("button", { name: /改了重试/ }));
    expect(onOpen).toHaveBeenCalledWith("a.py");
  });

  test("a reviewer change shows 撤销 and 查看过程 only when they can act", () => {
    const { rerender } = render(<ChangeCard title="评审改了" line="不要在周末退款" />);
    expect(screen.queryByRole("button", { name: "撤销" })).toBeNull();
    expect(screen.queryByRole("button", { name: "查看过程" })).toBeNull();
    rerender(<ChangeCard title="评审改了" line="不要在周末退款" onRevert={() => {}} onTrace={() => {}} />);
    expect(screen.getByRole("button", { name: "撤销" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "查看过程" })).toBeInTheDocument();
  });
});
